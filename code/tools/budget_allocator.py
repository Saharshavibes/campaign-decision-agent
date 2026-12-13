"""Deterministic budget allocation engine respecting caps, constraints, and objectives."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from tools.constraint_engine import check_candidate_allocatable


def clean_usd(value: float) -> Any:
    """Return int if value is an exact whole dollar amount, else rounded to 2 decimals."""
    rounded = round(float(value), 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return int(round(rounded))
    return rounded


def _safety_margin_score(entry: Dict[str, Any]) -> float:
    """Larger positive value means safer distance from the secondary guardrail."""
    sec = entry["secondary"]
    val = sec.get("value")
    if val is None:
        return -1e9
    limit = float(sec["limit"])
    if sec["operator"] == "<=":
        return limit - float(val)
    return float(val) - limit


def _sort_key(entry: Dict[str, Any], objective: str) -> Tuple[Any, ...]:
    """Return deterministic efficiency ranking key (lower tuple sorts first)."""
    primary_val = entry["primary"]["value"]
    outcomes = entry.get("qualifying_outcomes") or 0
    spend = entry.get("spend_usd") or 0.0
    margin = _safety_margin_score(entry)
    scope_id = entry["scope"]["scope_id"]
    ad_id = entry["ad_variant_id"]

    if objective == "cost_per_outcome":
        # Lower cost per outcome is better
        return (float(primary_val), -margin, -outcomes, scope_id, ad_id)
    if objective == "net_value":
        if entry.get("full_budget_alternative"):
            # Mutually exclusive full-budget alternatives: higher projected net value wins
            return (-float(primary_val), -margin, scope_id, ad_id)
        # Standard net_value: maximize contribution per marginal dollar spent
        nv_per_dollar = entry.get("net_value_per_dollar")
        if nv_per_dollar is None:
            nv_per_dollar = (float(primary_val) / spend) if spend > 0 else float(primary_val)
        return (-float(nv_per_dollar), -float(primary_val), -margin, scope_id, ad_id)
    if objective == "max_confirmed_outcomes":
        # Outcomes per historical dollar maximizes confirmed outcomes per new dollar allocated
        eff = (outcomes / spend) if spend > 0 else float(outcomes)
        return (-eff, -outcomes, -margin, scope_id, ad_id)
    return (0, scope_id, ad_id)


def allocate_budget(
    request: Dict[str, str],
    metric_entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Allocate request budget greedily across eligible, constraint-passing (ad, scope) pairs."""
    budget_usd = float(request["budget_usd"])
    objective = request["objective"]

    if budget_usd <= 0.0:
        return {
            "allocations": [],
            "unallocated_budget_usd": clean_usd(max(0.0, budget_usd)),
            "allocated_total_usd": 0.0,
            "diagnostics": [{"reason": "Request budget is zero."}],
        }

    # Evaluate eligibility & caps for every candidate
    eligible_candidates: List[Dict[str, Any]] = []
    diagnostics: List[Dict[str, Any]] = []
    scope_remaining_cap: Dict[str, float] = {}

    for entry in metric_entries:
        scope = entry["scope_meta"]
        sid = scope["scope_id"]
        if sid not in scope_remaining_cap:
            sc_cap = scope.get("max_spend_usd")
            scope_remaining_cap[sid] = float(sc_cap) if sc_cap is not None else budget_usd

        check = check_candidate_allocatable(entry, budget_usd)
        if check["allocatable"]:
            enriched = dict(entry)
            enriched["_ad_cap_usd"] = check["effective_cap_usd"]
            eligible_candidates.append(enriched)
        else:
            diagnostics.append(
                {
                    "ad_variant_id": entry["ad_variant_id"],
                    "scope_id": sid,
                    "reasons": check["block_reasons"],
                }
            )

    eligible_candidates.sort(key=lambda e: _sort_key(e, objective))

    remaining_budget = budget_usd
    allocations: List[Dict[str, Any]] = []
    is_full_budget_alt = any(e.get("full_budget_alternative") for e in eligible_candidates)

    for cand in eligible_candidates:
        if remaining_budget <= 1e-9:
            break
        sid = cand["scope"]["scope_id"]
        sc_rem = scope_remaining_cap.get(sid, 0.0)
        ad_cap = float(cand["_ad_cap_usd"])
        alloc = min(remaining_budget, sc_rem, ad_cap)
        if cand.get("full_budget_alternative") and cand.get("reservation_price") is not None:
            alloc = min(alloc, float(cand["reservation_price"]))
        alloc = round(alloc, 2)
        if alloc <= 0.0:
            continue

        allocations.append(
            {
                "ad_variant_id": cand["ad_variant_id"],
                "scope": {"scope_id": sid},
                "allocation_usd": clean_usd(alloc),
            }
        )
        remaining_budget = round(remaining_budget - alloc, 2)
        scope_remaining_cap[sid] = round(sc_rem - alloc, 2)

        if is_full_budget_alt:
            # Mutually exclusive full-budget alternatives allow at most one booking
            break

    allocated_total = round(sum(float(a["allocation_usd"]) for a in allocations), 2)
    unallocated = round(max(0.0, budget_usd - allocated_total), 2)

    return {
        "allocations": allocations,
        "unallocated_budget_usd": clean_usd(unallocated),
        "allocated_total_usd": allocated_total,
        "diagnostics": diagnostics,
    }
