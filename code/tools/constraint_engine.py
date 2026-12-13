"""Constraint engine checking eligibility, spend caps, capacity, and guardrails."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple


def compute_effective_cap(
    scope: Dict[str, Any],
    active_limit: Optional[Dict[str, Any]],
    request_budget_usd: float,
) -> Tuple[float, List[str]]:
    """Compute maximum permitted USD spend for a (scope, ad) pair and explain blockers."""
    reasons: List[str] = []

    if scope.get("eligible") != 1:
        reasons.append(f"{scope['scope_id']} is not eligible (eligible={scope.get('eligible')}).")
        return 0.0, reasons

    cap = float(request_budget_usd)

    scope_cap = scope.get("max_spend_usd")
    if scope_cap is not None:
        scope_cap_f = float(scope_cap)
        if scope_cap_f <= 0.0:
            reasons.append(f"{scope['scope_id']} has zero spend cap.")
            return 0.0, reasons
        cap = min(cap, scope_cap_f)

    if active_limit is not None:
        rem_cap = active_limit.get("remaining_capacity")
        if rem_cap is not None and int(rem_cap) <= 0:
            reasons.append(
                f"{active_limit['limit_id']} has zero remaining capacity ({active_limit.get('reason', '')})."
            )
            return 0.0, reasons

        ad_cap = active_limit.get("max_spend_usd")
        if ad_cap is not None:
            ad_cap_f = float(ad_cap)
            if ad_cap_f <= 0.0:
                reasons.append(
                    f"{active_limit['limit_id']} caps spend at $0 ({active_limit.get('reason', '')})."
                )
                return 0.0, reasons
            cap = min(cap, ad_cap_f)

    return cap, reasons


def check_candidate_allocatable(
    metric_entry: Dict[str, Any],
    request_budget_usd: float,
) -> Dict[str, Any]:
    """Validate whether a candidate (ad, scope) satisfies all hard constraints."""
    scope = metric_entry["scope_meta"]
    active_limit = metric_entry.get("active_limit")
    primary = metric_entry["primary"]
    secondary = metric_entry["secondary"]

    cap_usd, block_reasons = compute_effective_cap(scope, active_limit, request_budget_usd)

    if request_budget_usd <= 0.0:
        block_reasons.append("Request budget is $0.")

    if primary["status"] not in ("confirmed", "projected") or primary["value"] is None:
        block_reasons.append(f"Primary metric is {primary['status']}, not confirmed.")

    if secondary["status"] != "confirmed" or secondary["meets_limit"] is not True:
        block_reasons.append(
            f"Secondary guardrail {secondary['name']} is {secondary['status']} (meets_limit={secondary['meets_limit']})."
        )

    if metric_entry.get("extra_guardrails_passed") is False:
        block_reasons.extend(metric_entry.get("extra_guardrail_notes") or ["Failed separate safety check."])

    if metric_entry.get("full_budget_alternative"):
        val = primary.get("value")
        if val is None or float(val) <= 0.0:
            block_reasons.append("Full-budget alternative does not yield positive net value.")

    is_valid = len(block_reasons) == 0 and cap_usd > 0.0
    return {
        "allocatable": is_valid,
        "effective_cap_usd": cap_usd if is_valid else 0.0,
        "block_reasons": block_reasons,
    }
