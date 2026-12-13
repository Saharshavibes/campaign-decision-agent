# 06 · Algorithms and Decision Logic

This file explains every core algorithm implemented in `code/tools/` with plain-English logic, exact math formulas, pseudocode, file references, and key conceptual distinctions.

---

## 1. Temporal Evidence Retrieval (`evidence_engine.py`)
- **Plain English:** For each `(delivery_id, event/metric)` or `(scope_id, ad_id)`, keep only rows published (and effective, for `ad_limits`) on or before `as_of`, then pick the newest snapshot using date + numeric ID tie-breaking.
- **Pseudocode:**
```text
best = {}
for row in rows:
    if row.reported_on > as_of: continue
    if is_ad_limit and row.effective_on > as_of: continue
    key = identity(row)
    if key not in best or rank(row) > rank(best[key]):
        best[key] = row
```
- **Reference:** `select_latest_outcome_reports()`, `select_latest_secondary_reports()`, `select_active_ad_limits()` in `code/tools/evidence_engine.py`.

---

## 2. Campaign Metric Calculation (`metrics_engine.py`)

### Primary Metrics
1. **`cost_per_outcome`:**
   $$\text{CPO} = \text{round}\left(\frac{\sum \text{spend\_usd}}{\sum \text{confirmed\_outcomes}},\ 2\right)$$
   *(If `sum(outcomes) == 0`, status becomes `"unavailable"` rather than dividing by zero.)*
2. **`max_confirmed_outcomes`:**
   $$\text{Primary value} = \sum \text{confirmed\_outcomes}$$
3. **`net_value` (standard):**
   $$\text{Net value} = \text{round}\big(\text{outcomes} \times (\text{contrib} - \text{incentive\_cost}) - \text{spend},\ 2\big)$$
   where `contrib` comes from `outcome_value_usd`, else `parse_ad_contributions_from_text(question)`, else `parse_single_contribution_from_reason(active_limit.reason)`.
4. **`net_value` (`full_budget_alternative == True`, e.g., `case_59`):**
   $$\text{reservation\_price} = \min(\text{budget\_usd},\ \text{scope.max\_spend\_usd},\ \text{ad\_limit.max\_spend\_usd})$$
   $$\text{projected\_outcomes} = \left\lfloor \text{reservation\_price} \times \frac{\text{outcomes}}{\text{spend}} \right\rfloor$$
   $$\text{Projected net value} = \text{round}\big(\text{projected\_outcomes} \times (\text{contrib} - \text{incentive\_cost}) - \text{reservation\_price},\ 2\big)$$
   Status is set to `"projected"`.

### Secondary Guardrail Rate
$$\text{Secondary (\%)} = \text{round}\left(\frac{\sum \text{numerator}}{\sum \text{denominator}} \times 100,\ 2\right)$$
Checked by `evaluate_secondary_operator()`:
- If `operator == "<="`: `value_pct <= limit_pct + 1e-9`
- If `operator == ">="`: `value_pct >= limit_pct - 1e-9`

---

## 3. Eligibility & Constraint Validation (`constraint_engine.py`)
- **Plain English:** Compute the strictest cap and enforce every hard rule before ranking.
- **Formula:**
  $$\text{effective\_cap} = \min(\text{request\_budget\_usd},\ \text{scope.max\_spend\_usd},\ \text{active\_limit.max\_spend\_usd})$$
- **Hard reject gates (`check_candidate_allocatable()`):**
  - `scope.eligible != 1`
  - `scope.max_spend_usd <= 0` or `active_limit.max_spend_usd <= 0` or `remaining_capacity <= 0`
  - `request_budget_usd <= 0`
  - `primary.status not in ("confirmed", "projected")` or `primary.value is None`
  - `secondary.status != "confirmed"` or `secondary.meets_limit is not True`
  - `extra_guardrails_passed is False` (dual safety rules like zero live-mode misroutes)
  - `full_budget_alternative and primary.value <= 0`

---

## 4. Greedy Efficiency Budget Allocation & Unallocated Budget (`budget_allocator.py`)
- **Plain English:** Sort every valid candidate `(ad, scope)` by how much objective value each **new dollar** buys, then allocate as much as possible to the top candidate before moving to the next.
- **Ranking keys (`_sort_key()`):**
  - `cost_per_outcome`: `(primary_value, -safety_margin, -outcomes, scope_id, ad_id)` (lowest cost first).
  - `net_value` (standard): `(-net_value_per_dollar, -primary_value, -safety_margin, scope_id, ad_id)` where `net_value_per_dollar = net_value / spend_usd`.
  - `net_value` (`full_budget_alternative`): `(-primary_value, -safety_margin, scope_id, ad_id)`.
  - `max_confirmed_outcomes`: `(-(outcomes / spend_usd), -outcomes, -safety_margin, scope_id, ad_id)`.
- **Pseudocode (`allocate_budget()`):**
```text
if budget_usd <= 0: return [], budget_usd
eligible = [c for c in metric_entries if check_candidate_allocatable(c, budget_usd).allocatable]
sort(eligible, key=_sort_key)
remaining = budget_usd
for cand in eligible:
    if remaining <= 0: break
    alloc = round(min(remaining, scope_remaining_cap[cand.scope_id], cand._ad_cap_usd), 2)
    if alloc > 0:
        allocations.append((cand.ad_id, cand.scope_id, alloc))
        remaining -= alloc
        scope_remaining_cap[cand.scope_id] -= alloc
        if is_full_budget_alt: break
unallocated_budget_usd = round(max(0.0, budget_usd - sum(allocations)), 2)
```
- **Worked example:** In `case_12` (`budget = $125`, `outcome_value = $26`), `ad_53` earned `$329` net on `$61` spend in Midwest (`$5.39/$`) vs `$343` net on `$73` spend in Northeast (`$4.70/$`). The allocator picks Midwest first (`$75` cap) and gives the remaining `$50` to Northeast (`$0` unallocated).

---

## 5. A/B Test Evaluation & Confounding (`ab_test_analyzer.py`)
- **Completed tests (`analyze_completed_comparisons()`):** Aggregates each arm's deliveries (`spend`, `outcomes`, `secondary numerator/denominator`) and checks `changed_element` via `_extract_varied_and_fixed()`. If `len(varied) > 1` (or `"both"`/`"and"` multiple features), sets `confounded = True`.
- **Proposed test cost & deadline (`extract_test_specs_from_text()`, `propose_followup_test()`):**
  $$\text{estimated\_cost\_usd} = 2 \times \text{arm\_cost} + \text{setup\_cost}$$
  $$\text{fits\_budget} = (\text{unallocated\_budget\_usd} \ge \text{estimated\_cost\_usd})$$
  $$\text{delivery\_days} = \left\lceil \frac{\text{required\_per\_arm}}{\text{daily\_per\_arm}} \right\rceil,\quad \text{settle\_date} = \text{start\_date} + (\text{delivery\_days} + \text{review\_days})$$
  $$\text{fits\_deadline} = (\text{settle\_date} \le \text{target\_date}) \land (\text{available\_per\_arm} \ge \text{required\_per\_arm})$$

---

## 6. Creative Recommendations (`creative_analyzer.py`)
- **Video segment CTA rate:**
  $$\text{CTA per 100 starts} = \text{round}\left(\frac{\text{cta\_clicks}}{\text{playbacks\_at\_start}} \times 100,\ 2\right)$$
  `analyze_video_segments()` compares the opening segment (`segs[0]`) against later segments (`segs[1:]`). When the request asks for an opening/video edit (`_question_requests_creative_or_test`), `detect_creative_opportunities()` proposes the highest-lift later segment (preferring allocated ads).
- **Other triggers:** Confounded A/B comparisons generate a single-variable isolation edit; explicit copy/peer test requests cite `ad_copy` lines or `peer` creative copy (`ad_source == "peer"`).

---

## 7. Key Conceptual Distinctions

| Concept A | vs. | Concept B | How Your Code Separates Them |
| --- | --- | --- | --- |
| **Deterministic rules** | vs. | **AI reasoning** | Currently 100% deterministic formulas/regexes in `tools/`; no external LLM call runs. |
| **Optimization** | vs. | **Constraint checking** | `constraint_engine.py` eliminates invalid candidates *before* `budget_allocator.py` optimizes efficiency. |
| **Historical evidence** | vs. | **Current/future evidence** | `evidence_engine.py` locks knowledge strictly to `<= as_of`; newer revisions are ignored. |
| **Confirmed outcomes** | vs. | **Pending / projected / unavailable** | Only `"confirmed"` (or explicit `"projected"` full-budget alternatives) can win spend; `"pending"`/`"unavailable"` are blocked. |
| **Primary objective** | vs. | **Secondary guardrail** | Objective picks the *best* winner; guardrail acts as a pass/fail gate (`<=` or `>=`). |
