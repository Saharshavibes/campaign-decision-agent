"""Deterministic output verifier checking constraints, math, and schema compliance."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Set

from config.settings import OUTPUT_COLUMNS


def verify_case_output(
    request: Dict[str, str],
    record: Dict[str, Any],
    scopes_by_id: Dict[str, Dict[str, Any]],
    metric_entries: List[Dict[str, Any]],
    active_limits_by_key: Dict[tuple[str, str], Dict[str, Any]],
    known_source_ids: Set[str],
) -> List[str]:
    """Return a list of validation errors for a generated case output (empty if valid)."""
    errors: List[str] = []
    cid = request["case_id"]
    budget = float(request["budget_usd"])

    if record.get("case_id") != cid:
        errors.append(f"case_id mismatch: {record.get('case_id')} != {cid}")

    for col in OUTPUT_COLUMNS:
        if col not in record:
            errors.append(f"Missing column {col}")

    json_cols = [
        "allocations_json",
        "decision_metrics_json",
        "creative_recommendations_json",
        "comparisons_json",
        "evidence_refs_json",
    ]
    parsed: Dict[str, List[Dict[str, Any]]] = {}
    for col in json_cols:
        val = record.get(col)
        if not isinstance(val, str) or "\n" in val or "\r" in val:
            errors.append(f"{col} must be a single-line JSON string")
            continue
        try:
            obj = json.loads(val)
        except json.JSONDecodeError as exc:
            errors.append(f"{col} invalid JSON: {exc}")
            continue
        if not isinstance(obj, list):
            errors.append(f"{col} must be a JSON array")
            continue
        parsed[col] = obj

    if len(errors) > 0:
        return errors

    allocs = parsed["allocations_json"]
    metrics_by_pair = {
        (m["ad_variant_id"], m["scope"]["scope_id"]): m for m in metric_entries
    }

    total_alloc = 0.0
    scope_totals: Dict[str, float] = {}
    for a in allocs:
        ad_id = a.get("ad_variant_id")
        sid = (a.get("scope") or {}).get("scope_id")
        amt = float(a.get("allocation_usd") or 0.0)
        if amt <= 0.0:
            errors.append(f"Non-positive allocation {amt} for {(ad_id, sid)}")
        total_alloc += amt
        scope_totals[sid] = scope_totals.get(sid, 0.0) + amt

        sc = scopes_by_id.get(sid)
        if not sc or sc.get("eligible") != 1:
            errors.append(f"Allocated to ineligible or unknown scope {sid}")

        lim = active_limits_by_key.get((sid, ad_id))
        if lim is not None:
            if lim.get("max_spend_usd") is not None and amt > float(lim["max_spend_usd"]) + 1e-6:
                errors.append(f"Allocation {amt} exceeds ad_limit {lim['max_spend_usd']} for {(ad_id, sid)}")
            if lim.get("remaining_capacity") is not None and int(lim["remaining_capacity"]) <= 0:
                errors.append(f"Allocated to zero-capacity ad_limit for {(ad_id, sid)}")

        m = metrics_by_pair.get((ad_id, sid))
        if not m:
            errors.append(f"Allocated without historical delivery metrics for {(ad_id, sid)}")
        else:
            if m["primary"]["status"] not in ("confirmed", "projected"):
                errors.append(f"Allocated on non-confirmed primary status {m['primary']['status']} for {(ad_id, sid)}")
            if m["secondary"]["status"] != "confirmed" or m["secondary"]["meets_limit"] is not True:
                errors.append(f"Allocated despite secondary limit failure/pending for {(ad_id, sid)}")

    for sid, stot in scope_totals.items():
        sc = scopes_by_id.get(sid)
        if sc and sc.get("max_spend_usd") is not None:
            if stot > float(sc["max_spend_usd"]) + 1e-6:
                errors.append(f"Scope total {stot} exceeds scope max_spend_usd {sc['max_spend_usd']} for {sid}")

    if total_alloc > budget + 1e-6:
        errors.append(f"Total allocated {total_alloc} exceeds budget {budget}")

    unalloc = float(record["unallocated_budget_usd"])
    if abs((total_alloc + unalloc) - budget) > 1e-4:
        errors.append(f"Budget reconciliation mismatch: {total_alloc} + {unalloc} != {budget}")

    # Verify evidence_refs source_ids exist in retrieved case context
    for ref in parsed["evidence_refs_json"]:
        src = ref.get("source_id")
        if not src or src not in known_source_ids:
            errors.append(f"Unverified evidence source_id: {src}")

    if not str(record.get("rationale", "")).strip():
        errors.append("Rationale cannot be empty")

    return errors
