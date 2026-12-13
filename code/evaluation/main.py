"""Independent whole-agent evaluator generating evaluation/evaluation.md and evaluation/usage_report.md."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config.settings import (
    DEFAULT_OUTPUT_CSV,
    EVALUATION_MD,
    MARKETING_REQUESTS_CSV,
    OUTPUT_COLUMNS,
    SCORED_TRACES_JSONL,
    USAGE_REPORT_MD,
)
from tools.ab_test_analyzer import extract_test_specs_from_text
from tools.brief_retriever import BriefRetriever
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


def _check_csv_file_format(output_csv: Path) -> List[str]:
    """Verify UTF-8 encoding, LF line endings, and exact 8-column header."""
    issues: List[str] = []
    raw = output_csv.read_bytes()
    if b"\r\n" in raw:
        issues.append("output.csv contains CRLF (\\r\\n) line endings instead of LF.")
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        issues.append(f"output.csv is not valid UTF-8: {exc}")
    with open(output_csv, "r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header != OUTPUT_COLUMNS:
            issues.append(f"Header mismatch: got {header}, expected {OUTPUT_COLUMNS}")
    return issues


def evaluate_case(
    request: Dict[str, str],
    row: Dict[str, str],
    trace: Optional[Dict[str, Any]],
    store: DatasetStore,
    brief_retriever: BriefRetriever,
) -> Dict[str, Any]:
    """Independently evaluate Evidence, Reasoning, and Decision for one case."""
    case_id = request["case_id"]
    campaign_id = request["campaign_id"]
    as_of = request["as_of"]
    budget_usd = float(request["budget_usd"])

    evidence_issues: List[str] = []
    reasoning_issues: List[str] = []
    decision_issues: List[str] = []

    # --- 1. Evidence checks ---
    brief = brief_retriever.get_brief(campaign_id)
    if brief is None:
        evidence_issues.append(f"Missing campaign brief for {campaign_id}.")

    scopes = store.get_scopes_for_case(case_id)
    scopes_by_id = {s["scope_id"]: s for s in scopes}
    scope_ids = [s["scope_id"] for s in scopes]

    raw_deliveries = store.get_deliveries_for_scopes(scope_ids)
    deliveries = filter_deliveries_by_as_of(raw_deliveries, as_of)
    del_ids = [d["delivery_id"] for d in deliveries]

    raw_ab = store.get_ab_tests_for_deliveries(del_ids)
    ab_grouped = filter_ab_tests_by_as_of(raw_ab, as_of)
    ab_del_ids = {r["delivery_id"] for grp in ab_grouped.values() for r in grp}
    extra_dels = filter_deliveries_by_as_of(
        store.get_deliveries_by_ids(sorted(ab_del_ids - set(del_ids))), as_of
    )
    all_deliveries = deliveries + extra_dels
    all_del_ids = [d["delivery_id"] for d in all_deliveries]

    raw_limits = store.get_ad_limits(scope_ids)
    active_limits = select_active_ad_limits(raw_limits, as_of)
    raw_outcomes = store.get_outcome_reports(all_del_ids)
    latest_outcomes = select_latest_outcome_reports(raw_outcomes, as_of, request["success_event"])
    raw_sec = store.get_secondary_reports(all_del_ids)
    latest_sec = select_latest_secondary_reports(raw_sec, as_of)
    vsm = filter_video_segments_by_as_of(store.get_video_segment_metrics(del_ids), as_of)

    ad_ids = sorted({d["ad_id"] for d in all_deliveries if d.get("ad_id")})
    ads_by_id = store.get_ads_by_ids(ad_ids)
    peer_ads = store.get_peer_ads_for_campaign(campaign_id)

    valid_source_ids = {case_id}
    if brief:
        valid_source_ids.add(brief["source_id"])
    valid_source_ids.update(scope_ids)
    valid_source_ids.update(all_del_ids)
    valid_source_ids.update(r["report_id"] for r in latest_outcomes.values())
    valid_source_ids.update(r["report_id"] for r in latest_sec.values())
    valid_source_ids.update(l["limit_id"] for l in active_limits.values())
    valid_source_ids.update(ab_grouped.keys())
    valid_source_ids.update(v["segment_report_id"] for v in vsm)
    valid_source_ids.update(ads_by_id.keys())
    valid_source_ids.update(p["ad_id"] for p in peer_ads)

    # Parse JSON cells
    parsed: Dict[str, Any] = {}
    for col in (
        "allocations_json",
        "decision_metrics_json",
        "creative_recommendations_json",
        "comparisons_json",
        "evidence_refs_json",
    ):
        cell = row.get(col, "")
        if "\n" in cell or "\r" in cell:
            decision_issues.append(f"{col} is not single-line JSON.")
        try:
            obj = json.loads(cell)
            if not isinstance(obj, list):
                decision_issues.append(f"{col} is not a JSON array.")
                obj = []
            parsed[col] = obj
        except json.JSONDecodeError as exc:
            decision_issues.append(f"{col} invalid JSON: {exc}")
            parsed[col] = []

    if not parsed["evidence_refs_json"]:
        evidence_issues.append("evidence_refs_json is empty.")
    for ref in parsed["evidence_refs_json"]:
        src = ref.get("source_id")
        if not src or src not in valid_source_ids:
            evidence_issues.append(f"Invalid or post-cutoff source_id cited: {src}")

    if trace is not None:
        step_names = [s.get("step") for s in trace.get("steps", [])]
        if "retrieve_brief" not in step_names or "temporal_filter" not in step_names:
            evidence_issues.append("Agent trace missing brief retrieval or temporal filtering step.")

    # --- 2. Independent metric recomputation & Reasoning checks ---
    grouped_dels: Dict[tuple[str, str], List[Dict[str, Any]]] = {}
    for d in deliveries:
        sc = scopes_by_id.get(d["scope_id"])
        if not sc or sc.get("eligible") != 1:
            continue
        if ads_by_id.get(d["ad_id"], {}).get("ad_source") == "peer":
            continue
        grouped_dels.setdefault((d["scope_id"], d["ad_id"]), []).append(d)

    expected_metrics: Dict[tuple[str, str], Dict[str, Any]] = {}
    for (sid, aid), dlist in grouped_dels.items():
        expected_metrics[(aid, sid)] = compute_ad_scope_metrics(
            request=request,
            scope=scopes_by_id[sid],
            ad_id=aid,
            deliveries=dlist,
            latest_outcomes=latest_outcomes,
            latest_secondary=latest_sec,
            active_limit=active_limits.get((sid, aid)),
        )

    reported_metrics: Dict[tuple[str, str], Dict[str, Any]] = {}
    for dm in parsed["decision_metrics_json"]:
        aid = dm.get("ad_variant_id")
        sid = (dm.get("scope") or {}).get("scope_id")
        reported_metrics[(aid, sid)] = dm
        exp = expected_metrics.get((aid, sid))
        if not exp:
            reasoning_issues.append(f"Reported decision_metrics for unexpected pair {(aid, sid)}.")
            continue
        if dm.get("primary") != exp["primary"]:
            reasoning_issues.append(f"Primary metric mismatch for {(aid, sid)}: {dm.get('primary')} != {exp['primary']}.")
        if dm.get("secondary") != exp["secondary"]:
            reasoning_issues.append(f"Secondary metric mismatch for {(aid, sid)}: {dm.get('secondary')} != {exp['secondary']}.")

    # Check A/B comparisons & proposed test feasibility
    specs = extract_test_specs_from_text(request["question"], list(active_limits.values()), as_of)
    unalloc = float(row["unallocated_budget_usd"])
    for cp in parsed["comparisons_json"]:
        if cp.get("status") == "analyzed":
            cid_ab = cp.get("comparison_id")
            if cid_ab not in ab_grouped:
                reasoning_issues.append(f"Analyzed comparison {cid_ab} not available at cutoff {as_of}.")
        elif cp.get("status") == "proposed":
            if cp.get("comparison_id") is not None:
                reasoning_issues.append("Proposed comparison must have comparison_id=null.")
            if specs["estimated_cost_usd"] is not None:
                if cp.get("estimated_cost_usd") is None:
                    reasoning_issues.append("Missing estimated_cost_usd on priced test proposal.")
                elif abs(float(cp["estimated_cost_usd"]) - specs["estimated_cost_usd"]) > 1e-4:
                    reasoning_issues.append(
                        f"Proposed test cost mismatch: {cp.get('estimated_cost_usd')} != {specs['estimated_cost_usd']}."
                    )
                if cp.get("fits_budget") != (unalloc >= specs["estimated_cost_usd"] - 1e-9):
                    reasoning_issues.append("Proposed test fits_budget does not match unallocated balance.")
            if specs["fits_deadline"] is not None and cp.get("fits_deadline") != specs["fits_deadline"]:
                reasoning_issues.append(
                    f"Proposed test fits_deadline mismatch: {cp.get('fits_deadline')} != {specs['fits_deadline']}."
                )

    for cr in parsed["creative_recommendations_json"]:
        src = cr.get("source_id")
        if src and src not in valid_source_ids:
            reasoning_issues.append(f"Creative recommendation cites unknown source_id {src}.")

    # --- 3. Decision checks ---
    total_alloc = 0.0
    scope_totals: Dict[str, float] = {}
    for alloc in parsed["allocations_json"]:
        aid = alloc.get("ad_variant_id")
        sid = (alloc.get("scope") or {}).get("scope_id")
        amt = float(alloc.get("allocation_usd") or 0.0)
        if amt <= 0:
            decision_issues.append(f"Non-positive allocation {amt} for {(aid, sid)}.")
        total_alloc += amt
        scope_totals[sid] = scope_totals.get(sid, 0.0) + amt

        sc = scopes_by_id.get(sid)
        if not sc or sc.get("eligible") != 1:
            decision_issues.append(f"Allocated to ineligible scope {sid}.")

        lim = active_limits.get((sid, aid))
        if lim is not None:
            if lim.get("max_spend_usd") is not None and amt > float(lim["max_spend_usd"]) + 1e-6:
                decision_issues.append(f"Allocation {amt} exceeds active ad_limit {lim['max_spend_usd']} for {(aid, sid)}.")
            if lim.get("remaining_capacity") is not None and int(lim["remaining_capacity"]) <= 0:
                decision_issues.append(f"Allocated despite zero remaining_capacity for {(aid, sid)}.")

        exp = expected_metrics.get((aid, sid))
        if not exp:
            decision_issues.append(f"Allocated without valid historical cohort for {(aid, sid)}.")
        else:
            if exp["primary"]["status"] not in ("confirmed", "projected"):
                decision_issues.append(f"Allocated on unsettled primary status {exp['primary']['status']} for {(aid, sid)}.")
            if exp["secondary"]["status"] != "confirmed" or exp["secondary"]["meets_limit"] is not True:
                decision_issues.append(f"Allocated despite secondary guardrail failure/pending for {(aid, sid)}.")
            if exp.get("extra_guardrails_passed") is False:
                decision_issues.append(f"Allocated despite separate safety check failure for {(aid, sid)}.")

    for sid, stot in scope_totals.items():
        sc = scopes_by_id.get(sid)
        if sc and sc.get("max_spend_usd") is not None and stot > float(sc["max_spend_usd"]) + 1e-6:
            decision_issues.append(f"Scope spend {stot} exceeds max_spend_usd {sc['max_spend_usd']} for {sid}.")

    if total_alloc > budget_usd + 1e-6:
        decision_issues.append(f"Total allocated {total_alloc} exceeds budget {budget_usd}.")
    if abs((total_alloc + unalloc) - budget_usd) > 1e-4:
        decision_issues.append(f"Budget reconciliation mismatch: {total_alloc} + {unalloc} != {budget_usd}.")
    if not (row.get("rationale") or "").strip():
        decision_issues.append("Empty rationale.")

    all_issues = evidence_issues + reasoning_issues + decision_issues
    verdict = "PASS" if not all_issues else "FAIL"
    reason = (
        "All evidence cutoff, metric calculation, A/B, and constraint checks passed."
        if verdict == "PASS"
        else "; ".join(all_issues)
    )
    step_summary = (
        ", ".join(f"{s['step']}" for s in trace.get("steps", []))
        if trace
        else "no trace recorded"
    )
    return {
        "case_id": case_id,
        "verdict": verdict,
        "evidence_ok": len(evidence_issues) == 0,
        "reasoning_ok": len(reasoning_issues) == 0,
        "decision_ok": len(decision_issues) == 0,
        "reason": reason,
        "steps": step_summary,
    }


def write_evaluation_md(
    path: Path,
    csv_issues: List[str],
    results: List[Dict[str, Any]],
) -> None:
    """Write evaluation/evaluation.md with aggregate summary and one verdict per scored case."""
    total = len(results)
    passed = sum(1 for r in results if r["verdict"] == "PASS")
    failed = total - passed
    ev_pass = sum(1 for r in results if r["evidence_ok"])
    re_pass = sum(1 for r in results if r["reasoning_ok"])
    de_pass = sum(1 for r in results if r["decision_ok"])

    lines = [
        "# Evaluation Report",
        "",
        "## Summary",
        "",
        f"- **Scored cases evaluated**: {total}",
        f"- **Overall PASS**: {passed} / {total}",
        f"- **Overall FAIL**: {failed}",
        f"- **Evidence checks passed**: {ev_pass} / {total}",
        f"- **Reasoning checks passed**: {re_pass} / {total}",
        f"- **Decision checks passed**: {de_pass} / {total}",
        f"- **Output CSV file format checks**: {'PASS' if not csv_issues else '; '.join(csv_issues)}",
        "",
        "## Per-Case Verdicts",
        "",
        "| case_id | Verdict | Evidence | Reasoning | Decision | Reason | Steps Reviewed |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        reason_clean = r["reason"].replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {r['case_id']} | {r['verdict']} | "
            f"{'PASS' if r['evidence_ok'] else 'FAIL'} | "
            f"{'PASS' if r['reasoning_ok'] else 'FAIL'} | "
            f"{'PASS' if r['decision_ok'] else 'FAIL'} | "
            f"{reason_clean} | {r['steps']} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def write_usage_report_md(
    path: Path,
    requests_count: int,
    usage_summary: Optional[Dict[str, Any]] = None,
) -> None:
    """Write evaluation/usage_report.md reflecting actual observed calls, tokens, and costs."""
    summary = usage_summary or {
        "total_requests": requests_count,
        "total_calls": 0,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "total_tokens": 0,
        "avg_tokens_per_request": 0.0,
        "estimated_total_cost_usd": 0.0,
        "estimated_cost_per_request_usd": 0.0,
        "by_model": [],
    }
    by_model = summary.get("by_model") or []
    lines = [
        "# Token Usage and Cost Report",
        "",
        "## Full-Dataset Run Totals",
        "",
        f"- **Requests processed**: {summary['total_requests']}",
        f"- **Execution mode**: {'LLM-assisted + deterministic engines' if by_model else 'Deterministic pipeline (no external LLM API calls made)'}",
        f"- **Total model calls**: {summary['total_calls']}",
        f"- **Total input tokens**: {summary['total_input_tokens']}",
        f"- **Total output tokens**: {summary['total_output_tokens']}",
        f"- **Total tokens**: {summary['total_tokens']}",
        f"- **Average tokens per request**: {summary['avg_tokens_per_request']}",
        f"- **Estimated total cost (USD)**: ${summary['estimated_total_cost_usd']:.6f}",
        f"- **Estimated cost per request (USD)**: ${summary['estimated_cost_per_request_usd']:.6f}",
        "",
        "## Per-Model Breakdown",
        "",
    ]
    if by_model:
        lines.extend(
            [
                "| Provider | Model | Model Calls | Input Tokens | Output Tokens | Total Tokens | Estimated Cost (USD) |",
                "| --- | --- | --- | --- | --- | --- | --- |",
            ]
        )
        for m in by_model:
            lines.append(
                f"| {m['provider']} | {m['model']} | {m['calls']} | {m['input_tokens']} | "
                f"{m['output_tokens']} | {m['total_tokens']} | ${m['estimated_cost_usd']:.6f} |"
            )
    else:
        lines.append(
            "No external model providers or paid LLM APIs were invoked during the final full-dataset run (`0` calls, `0` input tokens, `0` output tokens, `$0.00` cost)."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def run_evaluation(
    input_csv: Path = MARKETING_REQUESTS_CSV,
    output_csv: Path = DEFAULT_OUTPUT_CSV,
    traces_jsonl: Path = SCORED_TRACES_JSONL,
    evaluation_md: Path = EVALUATION_MD,
    usage_report_md: Path = USAGE_REPORT_MD,
    usage_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Run independent verification over output_csv and write evaluation reports."""
    store = DatasetStore()
    brief_retriever = BriefRetriever()
    try:
        requests = store.load_requests(input_csv)
        csv_issues = _check_csv_file_format(output_csv)
        with open(output_csv, "r", encoding="utf-8", newline="") as handle:
            out_rows = list(csv.DictReader(handle))

        out_by_id = {r["case_id"]: r for r in out_rows}
        if len(out_rows) != len(requests):
            csv_issues.append(f"Row count mismatch: {len(out_rows)} != {len(requests)}")

        traces_by_id: Dict[str, Dict[str, Any]] = {}
        if traces_jsonl.exists():
            with open(traces_jsonl, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        tr = json.loads(line)
                        traces_by_id[tr["case_id"]] = tr

        results: List[Dict[str, Any]] = []
        for req in requests:
            cid = req["case_id"]
            row = out_by_id.get(cid)
            if row is None:
                results.append(
                    {
                        "case_id": cid,
                        "verdict": "FAIL",
                        "evidence_ok": False,
                        "reasoning_ok": False,
                        "decision_ok": False,
                        "reason": "Missing case_id row in output.csv.",
                        "steps": "missing",
                    }
                )
                continue
            results.append(
                evaluate_case(
                    request=req,
                    row=row,
                    trace=traces_by_id.get(cid),
                    store=store,
                    brief_retriever=brief_retriever,
                )
            )

        write_evaluation_md(evaluation_md, csv_issues, results)
        write_usage_report_md(usage_report_md, len(requests), usage_summary=usage_summary)

        passed = sum(1 for r in results if r["verdict"] == "PASS")
        return {
            "total_evaluated": len(results),
            "passed": passed,
            "failed": len(results) - passed,
            "csv_format_issues": csv_issues,
            "evaluation_md": str(evaluation_md),
            "usage_report_md": str(usage_report_md),
        }
    finally:
        store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate generated output.csv against dataset rules.")
    parser.add_argument("--input", type=Path, default=MARKETING_REQUESTS_CSV)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--traces", type=Path, default=SCORED_TRACES_JSONL)
    parser.add_argument("--eval-md", type=Path, default=EVALUATION_MD)
    parser.add_argument("--usage-md", type=Path, default=USAGE_REPORT_MD)
    args = parser.parse_args()

    res = run_evaluation(
        input_csv=args.input,
        output_csv=args.output,
        traces_jsonl=args.traces,
        evaluation_md=args.eval_md,
        usage_report_md=args.usage_md,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
