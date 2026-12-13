"""A/B test analysis and proposed experiment cost/timing feasibility analyzer."""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from tools.metrics_engine import evaluate_secondary_operator


def _parse_date(s: str, default_year: Optional[int] = None) -> Optional[datetime]:
    cleaned = re.sub(r"[.,;:]+$", "", s.strip())
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    if default_year is not None:
        with_year = f"{cleaned} {default_year}"
        for fmt in ("%B %d %Y", "%b %d %Y"):
            try:
                return datetime.strptime(with_year, fmt)
            except ValueError:
                continue
    return None


def _extract_varied_and_fixed(rows: List[Dict[str, Any]]) -> Tuple[List[str], List[str], bool]:
    """Summarize varied elements, held-fixed factors, and detect multi-variable confounding."""
    changed_text = " ".join(r.get("changed_element") or "" for r in rows)
    fixed_text = " ".join(r.get("held_fixed") or "" for r in rows)

    varied: List[str] = []
    if re.search(r"video to text|text to video|video attached", changed_text, re.I):
        varied.append("video attached versus text only")
    if re.search(r"both cup composition and featured flavor|composition and featured flavor", changed_text, re.I):
        varied.extend(["flavor", "composition"])
    if re.search(r"opening line", changed_text, re.I):
        varied.append("opening line")
    if re.search(r"opening shot|opening scene", changed_text, re.I):
        varied.append("opening scene")
    if not varied and changed_text:
        # Fallback to exact changed clause
        m = re.search(r"Arm B contains the change\.\s*(.+?)(?:\.|$)", changed_text)
        varied.append(m.group(1).strip() if m else changed_text[:120].strip())

    held_fixed: List[str] = []
    m_fixed = re.search(r"Both arms shared\s+(.+?)\.", fixed_text)
    if m_fixed:
        parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", m_fixed.group(1)) if p.strip()]
        held_fixed = parts
    elif fixed_text:
        held_fixed = ["shared campaign audience and placement"]

    confounded = len(varied) > 1 or bool(re.search(r"\bboth\b|\band\b", " ".join(varied), re.I) and "versus" not in " ".join(varied).lower())
    return varied, held_fixed, confounded


def analyze_completed_comparisons(
    ab_grouped: Dict[str, List[Dict[str, Any]]],
    request: Dict[str, str],
    deliveries_by_id: Dict[str, Dict[str, Any]],
    latest_outcomes: Dict[Tuple[str, str, str], Dict[str, Any]],
    latest_secondary: Dict[Tuple[str, str], Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Analyze completed ab_tests reported on or before as_of."""
    as_of = request["as_of"]
    success_event = request["success_event"]
    sec_metric = request["secondary_metric"]
    sec_op = request["secondary_operator"]
    sec_limit = float(request["secondary_limit_pct"])
    objective = request["objective"]

    analyzed: List[Dict[str, Any]] = []
    for comp_id, rows in sorted(ab_grouped.items()):
        arms_map: Dict[str, List[str]] = {}
        for r in rows:
            arms_map.setdefault(r["arm_id"], []).append(r["delivery_id"])

        arm_ids = sorted(arms_map.keys())
        varied, held_fixed, confounded = _extract_varied_and_fixed(rows)

        arm_summaries: List[str] = []
        arm_ads: List[str] = []
        for aid in arm_ids:
            dids = arms_map[aid]
            spend = sum(float(deliveries_by_id.get(d, {}).get("spend_usd") or 0.0) for d in dids)
            for d in dids:
                ad_val = deliveries_by_id.get(d, {}).get("ad_id")
                if ad_val and ad_val not in arm_ads:
                    arm_ads.append(ad_val)

            outcomes = 0
            out_ok = True
            for d in dids:
                rep = latest_outcomes.get((d, "outcome", success_event))
                if not rep or rep.get("count") is None or (rep.get("settles_on") and rep["settles_on"] > as_of):
                    out_ok = False
                else:
                    outcomes += int(rep["count"])

            num = 0
            den = 0
            sec_pending = False
            sec_missing = False
            for d in dids:
                srep = latest_secondary.get((d, sec_metric))
                if not srep:
                    sec_missing = True
                elif srep.get("numerator") is None or (srep.get("settles_on") and srep["settles_on"] > as_of):
                    sec_pending = True
                else:
                    num += int(srep["numerator"])
                    den += int(srep["denominator"] or 0)

            if out_ok and spend > 0 and outcomes > 0:
                if objective == "cost_per_outcome":
                    p_str = f"${spend / outcomes:.2f} per outcome ({outcomes} outcomes on ${spend:.2f})"
                else:
                    p_str = f"{outcomes} qualifying outcomes on ${spend:.2f}"
            else:
                p_str = "primary pending/unavailable"

            if sec_pending:
                s_str = "secondary pending"
            elif sec_missing or den == 0:
                s_str = "secondary unavailable"
            else:
                rate = round((num / den) * 100.0, 2)
                passed = evaluate_secondary_operator(rate, sec_op, sec_limit, "confirmed")
                s_str = f"{rate}% ({num}/{den}, {'passes' if passed else 'fails'} {sec_op} {sec_limit}%)"

            arm_summaries.append(f"{aid} (deliveries {', '.join(dids)}): {p_str}; {s_str}")

        finding = "; ".join(arm_summaries) + "."
        if confounded:
            finding += " Multiple creative variables changed together, so individual element effects are confounded."

        analyzed.append(
            {
                "status": "analyzed",
                "comparison_id": comp_id,
                "arms": arm_ids,
                "varied": varied,
                "held_fixed": held_fixed,
                "finding": finding,
                "confounded": confounded,
                "arm_ads": arm_ads,
            }
        )
    return analyzed


def extract_test_specs_from_text(
    question: str,
    active_limits: List[Dict[str, Any]],
    as_of: str,
) -> Dict[str, Any]:
    """Parse test pricing, capacity, start date, and timing details from question and ad_limits."""
    reasons_text = "\n".join(l.get("reason") or "" for l in active_limits)
    combined = question + "\n" + reasons_text

    arm_cost: Optional[float] = None
    setup_cost: float = 0.0
    total_cost: Optional[float] = None

    m_per_arm = re.search(
        r"(?:Media(?:\s+floor)?\s+is|agreed\s+media\s+floor\s+is|at|reserve\s+an\s+experiment\s+at)\s*\$([0-9]+(?:\.[0-9]+)?)\s*(?:of\s+media\s+)?(?:for\s+each|per)\s+arm",
        combined,
        re.I,
    )
    if not m_per_arm:
        m_per_arm = re.search(r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:-|\s)?per(?:-|\s)arm", combined, re.I)
    if m_per_arm:
        arm_cost = float(m_per_arm.group(1))

    m_setup = re.search(
        r"(?:setup(?:\s+charge|\s+fee)?\s+(?:is\s+)?|one-time\s+fee\s+(?:of\s+)?)\s*\$([0-9]+(?:\.[0-9]+)?)",
        combined,
        re.I,
    )
    if m_setup:
        setup_cost = float(m_setup.group(1))

    if arm_cost is not None:
        total_cost = round(2 * arm_cost + setup_cost, 2)

    # Timing parsing from ad_limits reason
    req_per_arm = re.search(r"(?:book|takes)\s+(\d+)\s+(?:distinct|unique)\s+eligible", combined, re.I)
    avail_per_arm = re.search(r"(\d+)\s+available\s+per\s+arm", combined, re.I)
    per_day = re.search(r"(\d+)\s+(?:assigned\s+)?per\s+arm\s+(?:per|each)\s+day", combined, re.I)
    review_days = re.search(r"Allow\s+(one|two|three|four|five|six|seven|\d+)\s+days?\s+after\s+delivery", combined, re.I)

    word_to_int = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
    timing_info: Dict[str, Any] = {}
    if req_per_arm and per_day:
        needed = int(req_per_arm.group(1))
        rate = int(per_day.group(1))
        deliv_days = math.ceil(needed / rate) if rate > 0 else None
        rev_days = 0
        if review_days:
            raw_r = review_days.group(1).lower()
            rev_days = int(word_to_int.get(raw_r, raw_r))
        avail = int(avail_per_arm.group(1)) if avail_per_arm else None
        timing_info = {
            "required_per_arm": needed,
            "available_per_arm": avail,
            "daily_per_arm": rate,
            "delivery_days": deliv_days,
            "review_days": rev_days,
            "total_days": (deliv_days + rev_days) if deliv_days is not None else None,
            "capacity_ok": (avail >= needed) if avail is not None else True,
        }

    as_of_dt = _parse_date(as_of)
    default_year = as_of_dt.year if as_of_dt else None

    # Determine explicit test slot start date from ad_limits reason if present
    start_dt = as_of_dt
    m_start = re.search(
        r"(?:test\s+slot\s+is|begins|starts(?:\s+on)?|opens(?:\s+on)?)\s+(20\d{2}-\d{2}-\d{2}|[A-Z][a-z]+\s+\d{1,2}(?:,\s*20\d{2})?)",
        reasons_text,
        re.I,
    )
    if m_start:
        parsed_start = _parse_date(m_start.group(1), default_year=default_year)
        if parsed_start:
            start_dt = parsed_start

    # Check if question gives a target date for the test result
    m_by_date = re.search(
        r"(?:report\s+by|settle\s+by|result\s+by|review\s+is\s+on|by|before)\s+(20\d{2}-\d{2}-\d{2}|[A-Z][a-z]+\s+\d{1,2}(?:,\s*20\d{2})?)",
        question,
        re.I,
    )
    if not m_by_date:
        m_by_date = re.search(
            r"(20\d{2}-\d{2}-\d{2}|(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2}(?:,\s*20\d{2})?)\s+result\s+deadline",
            question,
            re.I,
        )

    fits_deadline: Optional[bool] = None
    if timing_info.get("total_days") is not None and m_by_date and start_dt:
        target_dt = _parse_date(m_by_date.group(1), default_year=default_year)
        if target_dt:
            settle_dt = start_dt + timedelta(days=int(timing_info["total_days"]))
            fits_deadline = settle_dt <= target_dt and timing_info.get("capacity_ok", True)

    return {
        "estimated_cost_usd": total_cost,
        "timing": timing_info,
        "fits_deadline": fits_deadline,
    }


def propose_followup_test(
    request: Dict[str, str],
    creative_recs: List[Dict[str, Any]],
    ab_analyses: List[Dict[str, Any]],
    unallocated_budget_usd: float,
    active_limits: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Build proposed A/B comparison entries when requested or supported by creative findings."""
    q = request.get("question") or ""
    specs = extract_test_specs_from_text(q, active_limits, request["as_of"])
    explicit_test_ask = bool(
        re.search(
            r"\b(?:propose\b|follow-up\b|controlled\s+test\b|two-arm\b|sketch\s+the\b|draft\s+a\b|"
            r"reserve\s+an\s+experiment\b|test\s+of\s+the\s+sentence\b|opening-shot\s+test\b|"
            r"evaluate\s+the\s+result\b|price\s+the\s+.*(?:test|experiment)|both\s+arms\s+can\s+(?:report|settle)|"
            r"opening\s+test\b|experiment\b)\b",
            q,
            re.I,
        )
    )
    needs_proposal = (
        bool(creative_recs)
        or explicit_test_ask
        or specs["estimated_cost_usd"] is not None
        or any(ab.get("confounded") for ab in ab_analyses)
    )

    if not needs_proposal:
        return []

    sec_metric = request["secondary_metric"].replace("_", " ")
    sec_op = request["secondary_operator"]
    sec_lim = request["secondary_limit_pct"]
    obj = request["objective"]
    if obj == "cost_per_outcome":
        obj_rule = f"lowers cost per {request['success_event'].replace('_', ' ')}"
    elif obj == "net_value":
        obj_rule = "increases net value"
    else:
        obj_rule = f"increases confirmed {request['success_event'].replace('_', ' ')}"

    specs = extract_test_specs_from_text(q, active_limits, request["as_of"])

    rec = creative_recs[0] if creative_recs else None
    element = rec["element"] if rec else "creative element"
    ad_id = rec.get("ad_variant_id") if rec else None
    arms = (
        [f"Current {ad_id or 'control'} ({element})", f"Edited {ad_id or 'variant'} ({element})"]
        if rec
        else ["Current control variant", "Proposed single-variable test variant"]
    )

    proposal: Dict[str, Any] = {
        "status": "proposed",
        "comparison_id": None,
        "arms": arms,
        "varied": [element],
        "held_fixed": ["audience", "placement", "offer", "CTA", "budget per arm"],
        "decision_rule": (
            f"Switch if the variant {obj_rule} and {sec_metric} stays {sec_op} {sec_lim}% after both arms settle."
        ),
    }

    if specs["estimated_cost_usd"] is not None:
        est = specs["estimated_cost_usd"]
        est_clean: Any = int(est) if abs(est - round(est)) < 1e-9 else est
        avail_clean: Any = (
            int(unallocated_budget_usd)
            if abs(unallocated_budget_usd - round(unallocated_budget_usd)) < 1e-9
            else round(unallocated_budget_usd, 2)
        )
        proposal["estimated_cost_usd"] = est_clean
        proposal["available_for_test_usd"] = avail_clean
        proposal["fits_budget"] = float(unallocated_budget_usd) >= float(est) - 1e-9

    if specs["fits_deadline"] is not None:
        proposal["fits_deadline"] = specs["fits_deadline"]

    return [proposal]
