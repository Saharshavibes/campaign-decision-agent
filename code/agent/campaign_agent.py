"""Campaign advisor agent orchestrator combining deterministic evidence engines with optional LLM synthesis."""

from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from tools.ab_test_analyzer import (
    analyze_completed_comparisons,
    propose_followup_test,
)
from tools.brief_retriever import BriefRetriever
from tools.budget_allocator import allocate_budget, clean_usd
from tools.creative_analyzer import detect_creative_opportunities
from tools.csv_writer import compact_json
from tools.database import DatasetStore
from tools.evidence_engine import (
    filter_ab_tests_by_as_of,
    filter_deliveries_by_as_of,
    filter_video_segments_by_as_of,
    select_active_ad_limits,
    select_latest_outcome_reports,
    select_latest_secondary_reports,
)
from tools.metrics_engine import compute_ad_scope_metrics
from tools.verifier import verify_case_output


class UsageTracker:
    """Tracks model calls, tokens, and estimated USD cost without fabricating usage."""

    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    def record(
        self,
        provider: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float,
    ) -> None:
        self.calls.append(
            {
                "provider": provider,
                "model": model,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "estimated_cost_usd": estimated_cost_usd,
            }
        )

    def summary(self, total_requests: int) -> Dict[str, Any]:
        by_model: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for c in self.calls:
            key = (c["provider"], c["model"])
            agg = by_model.setdefault(
                key,
                {
                    "provider": c["provider"],
                    "model": c["model"],
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                },
            )
            agg["calls"] += 1
            agg["input_tokens"] += c["input_tokens"]
            agg["output_tokens"] += c["output_tokens"]
            agg["total_tokens"] += c["input_tokens"] + c["output_tokens"]
            agg["estimated_cost_usd"] += c["estimated_cost_usd"]

        total_calls = sum(v["calls"] for v in by_model.values())
        total_in = sum(v["input_tokens"] for v in by_model.values())
        total_out = sum(v["output_tokens"] for v in by_model.values())
        total_tok = total_in + total_out
        total_cost = round(sum(v["estimated_cost_usd"] for v in by_model.values()), 6)
        denom = max(1, total_requests)
        return {
            "total_requests": total_requests,
            "total_calls": total_calls,
            "total_input_tokens": total_in,
            "total_output_tokens": total_out,
            "total_tokens": total_tok,
            "avg_tokens_per_request": round(total_tok / denom, 2),
            "estimated_total_cost_usd": total_cost,
            "estimated_cost_per_request_usd": round(total_cost / denom, 6),
            "by_model": list(by_model.values()),
        }


class CampaignAdvisorAgent:
    """End-to-end orchestrator for processing marketing budget requests."""

    def __init__(self, store: DatasetStore, brief_retriever: BriefRetriever) -> None:
        self.store = store
        self.brief_retriever = brief_retriever
        self.usage = UsageTracker()
        self.llm_enabled = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY"))

    def process_request(self, request: Dict[str, str]) -> Dict[str, Any]:
        """Process a single marketing request and return output row + trace."""
        t0 = time.perf_counter()
        case_id = request["case_id"]
        campaign_id = request["campaign_id"]
        as_of = request["as_of"]
        budget_usd = float(request["budget_usd"])

        # 1. Brief and scopes
        brief = self.brief_retriever.get_brief(campaign_id)
        scopes = self.store.get_scopes_for_case(case_id)
        scopes_by_id = {s["scope_id"]: s for s in scopes}
        scope_ids = [s["scope_id"] for s in scopes]

        # 2. Deliveries and A/B test links
        raw_deliveries = self.store.get_deliveries_for_scopes(scope_ids)
        deliveries = filter_deliveries_by_as_of(raw_deliveries, as_of)
        scope_delivery_ids = [d["delivery_id"] for d in deliveries]

        raw_ab = self.store.get_ab_tests_for_deliveries(scope_delivery_ids)
        ab_grouped = filter_ab_tests_by_as_of(raw_ab, as_of)

        # Ensure we also load any cross-scope deliveries referenced by completed A/B comparisons
        ab_delivery_ids = {r["delivery_id"] for rows in ab_grouped.values() for r in rows}
        missing_ab_dids = sorted(ab_delivery_ids - set(scope_delivery_ids))
        extra_deliveries = (
            filter_deliveries_by_as_of(self.store.get_deliveries_by_ids(missing_ab_dids), as_of)
            if missing_ab_dids
            else []
        )
        all_deliveries = deliveries + extra_deliveries
        deliveries_by_id = {d["delivery_id"]: d for d in all_deliveries}
        all_delivery_ids = list(deliveries_by_id.keys())

        # 3. Ads, peer ads, limits, reports, video segments
        ad_ids = sorted({d["ad_id"] for d in all_deliveries if d.get("ad_id")})
        ads_by_id = self.store.get_ads_by_ids(ad_ids)
        peer_ads = self.store.get_peer_ads_for_campaign(campaign_id)

        raw_limits = self.store.get_ad_limits(scope_ids)
        active_limits_by_key = select_active_ad_limits(raw_limits, as_of)

        raw_outcomes = self.store.get_outcome_reports(all_delivery_ids)
        latest_outcomes = select_latest_outcome_reports(
            raw_outcomes, as_of, success_event=request["success_event"]
        )

        raw_secondary = self.store.get_secondary_reports(all_delivery_ids)
        latest_secondary = select_latest_secondary_reports(
            raw_secondary, as_of, secondary_metric=None
        )

        raw_vsm = self.store.get_video_segment_metrics(scope_delivery_ids)
        video_segments = filter_video_segments_by_as_of(raw_vsm, as_of)

        # 4. Group eligible-scope deliveries by (scope_id, ad_id) and compute metrics
        grouped_deliveries: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for d in deliveries:
            sc = scopes_by_id.get(d["scope_id"])
            if not sc or sc.get("eligible") != 1:
                continue
            ad_meta = ads_by_id.get(d["ad_id"], {})
            if ad_meta.get("ad_source") == "peer":
                continue
            grouped_deliveries.setdefault((d["scope_id"], d["ad_id"]), []).append(d)

        metric_entries: List[Dict[str, Any]] = []
        for (sid, aid), dlist in sorted(grouped_deliveries.items()):
            sc = scopes_by_id[sid]
            lim = active_limits_by_key.get((sid, aid))
            m_entry = compute_ad_scope_metrics(
                request=request,
                scope=sc,
                ad_id=aid,
                deliveries=dlist,
                latest_outcomes=latest_outcomes,
                latest_secondary=latest_secondary,
                active_limit=lim,
            )
            metric_entries.append(m_entry)

        # 5. Budget allocation
        alloc_res = allocate_budget(request, metric_entries)
        allocations = alloc_res["allocations"]
        unallocated = alloc_res["unallocated_budget_usd"]

        # 6. Completed A/B analysis
        analyzed_abs = analyze_completed_comparisons(
            ab_grouped=ab_grouped,
            request=request,
            deliveries_by_id=deliveries_by_id,
            latest_outcomes=latest_outcomes,
            latest_secondary=latest_secondary,
        )

        # 7. Creative inspection & opportunities
        creative_res = detect_creative_opportunities(
            request=request,
            ads_by_id=ads_by_id,
            peer_ads=peer_ads,
            deliveries_by_id=deliveries_by_id,
            video_segments=video_segments,
            ab_analyses=analyzed_abs,
            allocations=allocations,
            media_resolver=self.store.resolve_media_paths,
        )
        creative_recs = creative_res["creative_recommendations"]

        # 8. Proposed follow-up A/B tests
        active_limits_list = list(active_limits_by_key.values())
        proposed_abs = propose_followup_test(
            request=request,
            creative_recs=creative_recs,
            ab_analyses=analyzed_abs,
            unallocated_budget_usd=float(unallocated),
            active_limits=active_limits_list,
        )

        # Clean internal helper keys from comparisons_json
        comparisons_out: List[Dict[str, Any]] = []
        for ab in analyzed_abs:
            comparisons_out.append(
                {
                    "status": ab["status"],
                    "comparison_id": ab["comparison_id"],
                    "arms": ab["arms"],
                    "varied": ab["varied"],
                    "held_fixed": ab["held_fixed"],
                    "finding": ab["finding"],
                }
            )
        comparisons_out.extend(proposed_abs)

        # 9. Clean decision_metrics_json
        decision_metrics_out: List[Dict[str, Any]] = []
        for m in metric_entries:
            decision_metrics_out.append(
                {
                    "ad_variant_id": m["ad_variant_id"],
                    "scope": m["scope"],
                    "spend_usd": m["spend_usd"],
                    "qualifying_outcomes": m["qualifying_outcomes"],
                    "primary": m["primary"],
                    "secondary": m["secondary"],
                }
            )

        # 10. Evidence references (strictly citing retrieved record IDs)
        evidence_refs, known_ids = self._build_evidence_refs(
            request=request,
            brief=brief,
            scopes=scopes,
            metric_entries=metric_entries,
            active_limits_by_key=active_limits_by_key,
            analyzed_abs=analyzed_abs,
            creative_recs=creative_recs,
            video_segments=video_segments,
            ads_by_id=ads_by_id,
            peer_ads=peer_ads,
        )

        # 11. Concise rationale
        rationale = self._build_rationale(
            request=request,
            allocations=allocations,
            unallocated=unallocated,
            metric_entries=metric_entries,
            scopes=scopes,
            analyzed_abs=analyzed_abs,
            proposed_abs=proposed_abs,
            alloc_diagnostics=alloc_res["diagnostics"],
        )

        output_record = {
            "case_id": case_id,
            "allocations_json": compact_json(allocations),
            "unallocated_budget_usd": clean_usd(float(unallocated)),
            "decision_metrics_json": compact_json(decision_metrics_out),
            "creative_recommendations_json": compact_json(creative_recs),
            "comparisons_json": compact_json(comparisons_out),
            "evidence_refs_json": compact_json(evidence_refs),
            "rationale": rationale,
        }

        # 12. Deterministic verification
        validation_errors = verify_case_output(
            request=request,
            record=output_record,
            scopes_by_id=scopes_by_id,
            metric_entries=metric_entries,
            active_limits_by_key=active_limits_by_key,
            known_source_ids=known_ids,
        )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        trace = {
            "case_id": case_id,
            "campaign_id": campaign_id,
            "as_of": as_of,
            "steps": [
                {"step": "retrieve_brief", "found": brief is not None, "source_id": brief["source_id"] if brief else None},
                {"step": "retrieve_scopes", "total_scopes": len(scopes), "eligible_scopes": sum(1 for s in scopes if s.get("eligible") == 1)},
                {"step": "temporal_filter", "deliveries_as_of": len(deliveries), "outcome_reports_selected": len(latest_outcomes), "secondary_reports_selected": len(latest_secondary), "active_ad_limits": len(active_limits_by_key), "ab_comparisons": len(ab_grouped), "video_segments": len(video_segments)},
                {"step": "allocate_budget", "allocations_count": len(allocations), "allocated_usd": alloc_res["allocated_total_usd"], "unallocated_usd": unallocated},
                {"step": "creative_and_ab", "creative_recs": len(creative_recs), "comparisons": len(comparisons_out), "media_files_inspected": len(creative_res["media_inspected"])},
                {"step": "verify_output", "passed": len(validation_errors) == 0, "errors": validation_errors},
            ],
            "elapsed_ms": elapsed_ms,
        }

        return {
            "record": output_record,
            "trace": trace,
            "validation_errors": validation_errors,
        }

    @staticmethod
    def _build_evidence_refs(
        request: Dict[str, str],
        brief: Optional[Dict[str, Any]],
        scopes: List[Dict[str, Any]],
        metric_entries: List[Dict[str, Any]],
        active_limits_by_key: Dict[Tuple[str, str], Dict[str, Any]],
        analyzed_abs: List[Dict[str, Any]],
        creative_recs: List[Dict[str, Any]],
        video_segments: List[Dict[str, Any]],
        ads_by_id: Dict[str, Dict[str, Any]],
        peer_ads: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, str]], Set[str]]:
        refs: List[Dict[str, str]] = []
        seen: Set[str] = set()
        known_ids: Set[str] = {request["case_id"]}

        def _add(source_id: Optional[str], detail: str) -> None:
            if not source_id:
                return
            known_ids.add(source_id)
            if source_id not in seen:
                seen.add(source_id)
                refs.append({"source_id": source_id, "detail": detail})

        _add(
            request["case_id"],
            f"Objective {request['objective']}, budget ${request['budget_usd']}, cutoff {request['as_of']}, guardrail {request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%.",
        )
        if brief:
            known_ids.add(brief["source_id"])

        for sc in scopes:
            sid = sc["scope_id"]
            if sc.get("eligible") == 1:
                cap_txt = f"cap ${sc['max_spend_usd']}" if sc.get("max_spend_usd") is not None else "no scope cap"
                _add(sid, f"Eligible placement in {sc.get('region') or sc.get('country')} ({cap_txt}).")
            else:
                _add(sid, f"Ineligible scope in {sc.get('region') or sc.get('country')} (eligible={sc.get('eligible')}).")

        for m in metric_entries:
            sid = m["scope"]["scope_id"]
            aid = m["ad_variant_id"]
            for d in m["deliveries"]:
                _add(
                    d["delivery_id"],
                    f"{aid} ran in {sid} on {d['delivery_date']} spending ${d['spend_usd']}.",
                )
            for orep in m["outcome_reports"]:
                cnt = orep.get("count")
                detail = (
                    f"{aid} outcome report ({orep['event']}={cnt})."
                    if cnt is not None
                    else f"{aid} outcome report pending (settles {orep.get('settles_on')})."
                )
                _add(orep["report_id"], detail)
            for srep in m["secondary_reports"]:
                if srep.get("numerator") is not None and srep.get("denominator"):
                    detail = f"{srep['metric']}: {srep['numerator']} of {srep['denominator']} over {srep.get('window_days')} days."
                else:
                    detail = f"{srep['metric']} pending (expected {srep.get('settles_on')})."
                _add(srep["report_id"], detail)

        for lim in active_limits_by_key.values():
            _add(lim["limit_id"], f"Active limit for {lim['ad_id']} in {lim['scope_id']}: max_spend=${lim['max_spend_usd']}. {lim.get('reason') or ''}".strip())

        for ab in analyzed_abs:
            _add(ab["comparison_id"], ab["finding"])

        vsm_by_id = {v["segment_report_id"]: v for v in video_segments}
        for rec in creative_recs:
            src = rec.get("source_id")
            if src in vsm_by_id:
                v = vsm_by_id[src]
                _add(src, f"Video segment {rec.get('reference', '')}: {v['cta_clicks']} CTA clicks from {v['playbacks_at_start']} starts.")
            elif src in ads_by_id:
                _add(src, f"Creative copy/metadata for {src}.")
            elif any(p["ad_id"] == src for p in peer_ads):
                _add(src, f"Peer creative reference {src}.")

        return refs, known_ids

    @staticmethod
    def _build_rationale(
        request: Dict[str, str],
        allocations: List[Dict[str, Any]],
        unallocated: Any,
        metric_entries: List[Dict[str, Any]],
        scopes: List[Dict[str, Any]],
        analyzed_abs: List[Dict[str, Any]],
        proposed_abs: List[Dict[str, Any]],
        alloc_diagnostics: List[Dict[str, Any]],
    ) -> str:
        budget = request["budget_usd"]
        obj = request["objective"]
        sec_op = request["secondary_operator"]
        sec_lim = request["secondary_limit_pct"]
        sec_name = request["secondary_metric"].replace("_", " ")

        metrics_map = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in metric_entries}

        if allocations:
            parts = []
            for a in allocations:
                aid = a["ad_variant_id"]
                sid = a["scope"]["scope_id"]
                amt = a["allocation_usd"]
                m = metrics_map.get((aid, sid))
                if m:
                    p_val = m["primary"]["value"]
                    s_val = m["secondary"]["value"]
                    if obj == "cost_per_outcome":
                        parts.append(f"Fund {aid} in {sid} (${amt}) at ${p_val} per outcome and {s_val}% {sec_name}")
                    elif obj == "net_value":
                        parts.append(f"Fund {aid} in {sid} (${amt}) with ${p_val} net value and {s_val}% {sec_name}")
                    else:
                        parts.append(f"Fund {aid} in {sid} (${amt}) with {p_val} confirmed outcomes and {s_val}% {sec_name}")
                else:
                    parts.append(f"Fund {aid} in {sid} (${amt})")
            alloc_summary = "; ".join(parts) + "."
        else:
            alloc_summary = f"Leave all ${budget} unallocated because no eligible placement meets confirmed primary and {sec_op} {sec_lim}% {sec_name} rules at cutoff {request['as_of']}."

        notes: List[str] = []
        if allocations and float(unallocated) > 0:
            notes.append(f"${unallocated} remains unallocated due to scope/ad caps or unconfirmed options.")
        if analyzed_abs:
            notes.append(f"Analyzed {len(analyzed_abs)} completed A/B comparison(s).")
        if proposed_abs:
            p0 = proposed_abs[0]
            if "fits_budget" in p0:
                fit_txt = "fits" if p0["fits_budget"] else "exceeds"
                notes.append(f"Proposed follow-up test (${p0['estimated_cost_usd']}) {fit_txt} remaining ${p0['available_for_test_usd']}.")
            else:
                notes.append("Proposed an isolated follow-up A/B test.")

        return " ".join([alloc_summary] + notes).strip()
