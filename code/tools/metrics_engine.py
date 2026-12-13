"""Deterministic metrics calculation engine for primary objectives and secondary guardrails."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from tools.evidence_engine import determine_report_status


def _round2(val: float) -> float:
    return round(float(val), 2)


def parse_ad_contributions_from_text(text: str) -> Dict[str, float]:
    """Extract per-ad signed contribution amounts stated in question or ad_limit text."""
    results: Dict[str, float] = {}
    if not text:
        return results
    # Pattern like "$22 per qualifying unit for ad_09 and $25 for ad_11"
    for m in re.finditer(r"\$([0-9]+(?:\.[0-9]+)?)\s+(?:per\s+[a-z\s]+\s+)?for\s+(ad_\d+)", text, re.I):
        results[m.group(2)] = float(m.group(1))
    # Pattern like "for ad_09 ... $22"
    for m in re.finditer(r"(ad_\d+)\s*(?:is|at|:)?\s*\$([0-9]+(?:\.[0-9]+)?)", text, re.I):
        results.setdefault(m.group(1), float(m.group(2)))
    return results


def parse_single_contribution_from_reason(reason: Optional[str]) -> Optional[float]:
    """Extract signed contribution per qualifying order from an ad_limit reason string."""
    if not reason:
        return None
    m = re.search(
        r"Contribution\s+(?:is\s+)?\$([0-9]+(?:\.[0-9]+)?)\s+per\s+qualifying",
        reason,
        re.I,
    )
    if m:
        return float(m.group(1))
    return None


def is_full_budget_alternative_request(question: str) -> bool:
    """Detect whether the request specifies full-budget mutually exclusive reservation alternatives."""
    q = (question or "").lower()
    return (
        "full-budget alternatives" in q
        or "use at most one and leave the budget unallocated if neither offers positive net value" in q
    )


def evaluate_secondary_operator(
    value_pct: Optional[float],
    operator: str,
    limit_pct: float,
    status: str,
) -> Optional[bool]:
    """Evaluate <= or >= guardrail with exact boundary equality."""
    if status != "confirmed" or value_pct is None:
        return None
    eps = 1e-9
    if operator == "<=":
        return value_pct <= limit_pct + eps
    if operator == ">=":
        return value_pct >= limit_pct - eps
    raise ValueError(f"Unsupported secondary operator: {operator}")


def compute_ad_scope_metrics(
    request: Dict[str, str],
    scope: Dict[str, Any],
    ad_id: str,
    deliveries: List[Dict[str, Any]],
    latest_outcomes: Dict[Tuple[str, str, str], Dict[str, Any]],
    latest_secondary: Dict[Tuple[str, str], Dict[str, Any]],
    active_limit: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute primary and secondary metrics for one (ad_id, scope_id) pair at as_of."""
    as_of = request["as_of"]
    objective = request["objective"]
    success_event = request["success_event"]
    secondary_metric = request["secondary_metric"]
    secondary_operator = request["secondary_operator"]
    secondary_limit = float(request["secondary_limit_pct"])
    budget_usd = float(request["budget_usd"])
    question = request.get("question", "")

    total_spend = sum(float(d.get("spend_usd") or 0.0) for d in deliveries)

    # Aggregate qualifying outcomes across deliveries in this (ad_id, scope_id)
    outcome_reports_used: List[Dict[str, Any]] = []
    outcome_statuses: List[str] = []
    total_outcomes = 0
    has_any_outcome_row = False

    for d in deliveries:
        rep = latest_outcomes.get((d["delivery_id"], "outcome", success_event))
        if rep is None:
            outcome_statuses.append("unavailable")
            continue
        has_any_outcome_row = True
        outcome_reports_used.append(rep)
        cnt = rep.get("count")
        st = determine_report_status(
            value_present=(cnt is not None),
            settles_on=rep.get("settles_on"),
            as_of=as_of,
        )
        outcome_statuses.append(st)
        if st == "confirmed" and cnt is not None:
            total_outcomes += int(cnt)

    if not deliveries or not has_any_outcome_row:
        primary_status = "unavailable"
    elif "pending" in outcome_statuses:
        primary_status = "pending"
    elif "unavailable" in outcome_statuses:
        primary_status = "unavailable"
    else:
        primary_status = "confirmed"

    # Secondary metric aggregation
    sec_reports_used: List[Dict[str, Any]] = []
    sec_statuses: List[str] = []
    total_num = 0
    total_den = 0

    for d in deliveries:
        srep = latest_secondary.get((d["delivery_id"], secondary_metric))
        if srep is None:
            sec_statuses.append("unavailable")
            continue
        sec_reports_used.append(srep)
        num = srep.get("numerator")
        den = srep.get("denominator")
        st = determine_report_status(
            value_present=(num is not None and den is not None and int(den) > 0),
            settles_on=srep.get("settles_on"),
            as_of=as_of,
            window_days=srep.get("window_days"),
            delivery_date=d.get("delivery_date"),
        )
        sec_statuses.append(st)
        if st == "confirmed":
            total_num += int(num)
            total_den += int(den)

    if not sec_reports_used:
        sec_status = "unavailable"
        sec_value: Optional[float] = None
    elif "pending" in sec_statuses:
        sec_status = "pending"
        sec_value = None
    elif "unavailable" in sec_statuses or total_den <= 0:
        sec_status = "unavailable"
        sec_value = None
    else:
        sec_status = "confirmed"
        sec_value = _round2((total_num / total_den) * 100.0)

    meets_limit = evaluate_secondary_operator(
        sec_value, secondary_operator, secondary_limit, sec_status
    )

    # Check any separate safety requirement stated in question (e.g. "Require zero live-mode misroutes")
    extra_guardrails_passed = True
    extra_guardrail_notes: List[str] = []
    if "require zero live-mode misroutes" in question.lower():
        for d in deliveries:
            lrep = latest_secondary.get((d["delivery_id"], "live_mode_misrouting_rate"))
            if not lrep or lrep.get("numerator") is None or (lrep.get("settles_on") and str(lrep["settles_on"]) > as_of):
                extra_guardrails_passed = False
                extra_guardrail_notes.append("Separate live_mode_misrouting_rate review is not settled.")
            elif int(lrep["numerator"]) > 0:
                extra_guardrails_passed = False
                extra_guardrail_notes.append(
                    f"Separate live_mode_misrouting_rate failed zero-misroute rule ({lrep['numerator']}/{lrep.get('denominator')})."
                )

    # Primary objective calculation
    primary_value: Optional[float] = None
    primary_unit = "USD"
    net_value_per_dollar: Optional[float] = None
    projected_outcomes: Optional[int] = None
    reservation_price: Optional[float] = None
    contribution_per_outcome: Optional[float] = None
    incentive_cost = float(request["incentive_cost_usd"]) if request.get("incentive_cost_usd") else 0.0
    full_budget_alt = is_full_budget_alternative_request(question)

    if objective == "cost_per_outcome":
        primary_unit = "USD"
        if primary_status == "confirmed":
            if total_outcomes > 0:
                primary_value = _round2(total_spend / total_outcomes)
            else:
                primary_value = None
                primary_status = "unavailable"
    elif objective == "max_confirmed_outcomes":
        primary_unit = "count"
        if primary_status == "confirmed":
            primary_value = total_outcomes
    elif objective == "net_value":
        primary_unit = "USD"
        # Determine per-outcome value/contribution
        if request.get("outcome_value_usd"):
            contribution_per_outcome = float(request["outcome_value_usd"])
        else:
            q_contribs = parse_ad_contributions_from_text(question)
            if ad_id in q_contribs:
                contribution_per_outcome = q_contribs[ad_id]
            elif active_limit:
                contribution_per_outcome = parse_single_contribution_from_reason(
                    active_limit.get("reason")
                )

        if primary_status == "confirmed" and contribution_per_outcome is not None:
            effective_unit_contrib = contribution_per_outcome - incentive_cost
            if full_budget_alt:
                # Full-budget reservation projection formula specified by request
                cap_candidates = [budget_usd]
                if scope.get("max_spend_usd") is not None:
                    cap_candidates.append(float(scope["max_spend_usd"]))
                if active_limit and active_limit.get("max_spend_usd") is not None:
                    cap_candidates.append(float(active_limit["max_spend_usd"]))
                reservation_price = min(cap_candidates)
                if total_spend > 0 and reservation_price > 0:
                    projected_outcomes = math.floor(
                        reservation_price * (total_outcomes / total_spend)
                    )
                    primary_value = _round2(
                        projected_outcomes * effective_unit_contrib - reservation_price
                    )
                    primary_status = "projected"
                    net_value_per_dollar = primary_value / reservation_price
                else:
                    primary_status = "unavailable"
            else:
                primary_value = _round2(
                    total_outcomes * effective_unit_contrib - total_spend
                )
                if total_spend > 0:
                    net_value_per_dollar = (
                        total_outcomes * effective_unit_contrib - total_spend
                    ) / total_spend
        elif primary_status == "confirmed":
            primary_status = "unavailable"
    else:
        raise ValueError(f"Unsupported objective: {objective}")

    return {
        "ad_variant_id": ad_id,
        "scope": {"scope_id": scope["scope_id"]},
        "scope_meta": scope,
        "deliveries": deliveries,
        "spend_usd": _round2(total_spend),
        "qualifying_outcomes": total_outcomes if primary_status in ("confirmed", "projected") else None,
        "primary": {
            "name": objective,
            "unit": primary_unit,
            "value": primary_value,
            "status": primary_status,
        },
        "secondary": {
            "name": secondary_metric,
            "unit": "percent",
            "value": sec_value,
            "status": sec_status,
            "limit": secondary_limit,
            "operator": secondary_operator,
            "meets_limit": meets_limit,
        },
        "secondary_counts": (total_num, total_den) if sec_status == "confirmed" else None,
        "outcome_reports": outcome_reports_used,
        "secondary_reports": sec_reports_used,
        "active_limit": active_limit,
        "net_value_per_dollar": net_value_per_dollar,
        "projected_outcomes": projected_outcomes,
        "reservation_price": reservation_price,
        "contribution_per_outcome": contribution_per_outcome,
        "incentive_cost_usd": incentive_cost,
        "full_budget_alternative": full_budget_alt,
        "extra_guardrails_passed": extra_guardrails_passed,
        "extra_guardrail_notes": extra_guardrail_notes,
    }
