# 12 · Project Presentation and Interview Q&A

---

## A. 5-Minute Project Explanation Script

> "Good morning/afternoon! My project solves the HackerRank Orchestrate December 2026 challenge, **'Are the Campaigns Working?'**.
>
> The goal is to act as an automated budget advisor across 30 brand campaigns and 500 historical requests. Each request gives a remaining USD budget, a cutoff date `as_of`, an optimization objective (`cost_per_outcome`, `net_value`, or `max_confirmed_outcomes`), and a safety guardrail like keeping product returns `<= 10%` or delivery success `>= 92%`.
>
> Instead of sending raw data to an LLM and risking math mistakes or future-data leakage, I built a **modular deterministic tool-orchestrated pipeline** in Python 3 using zero external dependencies.
>
> At runtime, `main.py` loads `marketing_requests.csv` and passes each request to `CampaignAdvisorAgent`. First, `DatasetStore` and `BriefRetriever` load the client brief and query 8 read-only SQLite tables. Next, `evidence_engine.py` acts as a strict time-lock on `as_of`, excluding future deliveries, future limits, and marking unsettled reports as `pending`. Then `metrics_engine.py` calculates primary and secondary rates, `constraint_engine.py` gates out ineligible scopes and cap violations, and `budget_allocator.py` allocates dollars greedily by marginal efficiency while leaving unsupported spend unallocated. Finally, `ab_test_analyzer.py` and `creative_analyzer.py` evaluate completed A/B comparisons, flag confounded multi-variable tests, inspect video segment CTA lift, and verify proposed test budgets and deadlines.
>
> Every row passes `verify_case_output()` before `csv_writer.py` writes UTF-8 LF `output.csv`. On HackerRank's 37 official worked samples, my agent matches `37/37` allocations and metrics, passes `7/7` automated tests, and scores `500/500 PASS` on our independent evaluator in `evaluation/main.py`."

---

## B. 10-Minute Technical Presentation Structure

1. **Slide 1 — Problem & Real-World Traps (1.5 min):** Explain the 30 campaigns, 500 requests, and why naive click optimization fails (returns, `as_of` cutoff leaks, layered caps, confounded A/B tests).
2. **Slide 2 — System Architecture (2 min):** Show the Mermaid diagram of `main.py` → `CampaignAdvisorAgent` → `10` specialized tool modules → `verifier.py` → `csv_writer.py` → `evaluation/main.py`.
3. **Slide 3 — Data Engineering & `as_of` Cutoff (2 min):** Show the 8-SQLite ER diagram and explain `reported_on`, `effective_on`, and `settles_on` filtering.
4. **Slide 4 — Metrics, Constraints & Allocation Algorithms (2 min):** Walk through `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, `<=`/`>=` guardrails, and greedy marginal efficiency allocation.
5. **Slide 5 — Real Case Walkthrough (`case_71` or `case_59`) (1.5 min):** Show exact database rows turning into `output.csv`.
6. **Slide 6 — Verification, Results & Honest Roadmap (1 min):** Share `37/37` sample match, `500/500 PASS`, `$0.00` token cost, and how a cached multimodal vision layer can be added safely.

---

## C. 3–5 Minute Live Demonstration Script

1. **Show clean repo & dataset (`30 sec`):** Show `code/`, `dataset/` (8 SQLite files, 30 briefs, 88 media files), and `git diff -- dataset/` confirming zero data modification.
2. **Run the full 500-case pipeline (`45 sec`):** Run `python code/main.py` and point out `requests_processed: 500`, `cases_with_validation_errors: 0`.
3. **Run the independent evaluator (`45 sec`):** Run `python code/evaluation/main.py` and show `passed: 500, failed: 0, csv_format_issues: []`, then open `code/evaluation/evaluation.md` and `usage_report.md`.
4. **Run the automated test suite (`45 sec`):** Run `python -m unittest discover -s code/tests -v` showing `7/7 OK` (`37/37` sample alignment + `500`-row LF CSV check).
5. **Inspect one row in `output.csv` (`45 sec`):** Display `case_71` and explain `allocations_json`, `unallocated_budget_usd`, `comparisons_json`, and `evidence_refs_json`.

---

## D. 40+ Technical Questions and Answers

### Problem Understanding
1. **What business problem does this project solve?** It helps a marketing agency decide how to split each client's remaining campaign budget across ads and markets based on settled outcomes, quality guardrails, and cutoff dates.
2. **Why can't we just fund the ad with the lowest cost per order?** Because it might violate a secondary limit (like high returns or uninstalls), be in an ineligible scope, or hit an operations spend cap.
3. **What are the three optimization objectives?** `cost_per_outcome` (minimize), `net_value` (maximize profit), and `max_confirmed_outcomes` (maximize count).
4. **What is `unallocated_budget_usd`?** Leftover rollout budget (`budget_usd - sum(allocations)`). Proposed test costs are never subtracted from it.
5. **What is a `peer` ad?** A competitor/similar brand ad (`ad_source == 'peer'`) used only as creative inspiration, never funded or treated as the client's own confirmed performance.

### Architecture & Agent Design
6. **What architecture style does your project use?** A modular monolith running a deterministic tool-orchestrated pipeline in Python 3.
7. **Why separate `campaign_agent.py` from `tools/`?** So orchestration stays separate from SQL, date filtering, math, and formatting, making every rule independently testable.
8. **What happens in `code/main.py`?** `run_pipeline()` initializes `DatasetStore`, `BriefRetriever`, and `CampaignAdvisorAgent`, loops over all `500` requests, writes `output.csv`, and writes `scored_agent_traces.jsonl`.
9. **What is inside `scored_agent_traces.jsonl`?** One JSON line per case recording the exact tools/steps executed (`retrieve_brief`, `retrieve_scopes`, `temporal_filter`, `allocate_budget`, `creative_and_ab`, `verify_output`) and timing.
10. **What is `system_prompt.md` used for?** It is a prompt template prepared for optional multimodal/LLM mode; it is not executed in the current deterministic run.

### Data Flow & Databases
11. **How are the 8 SQLite files joined?** `case_id` → `case_scopes` (`scope_id`) → `delivery_report` (`delivery_id`, `ad_id`) → `ads`, `ad_limits`, `outcome_reports`, `secondary_reports`, `ab_tests`, and `video_segment_metrics`.
12. **How do you prevent SQL injection or accidental dataset edits?** `DatasetStore` opens all SQLite files with `?mode=ro` read-only URIs and uses `?` parameterized queries exclusively.
13. **What if a `(scope_id, ad_id)` has multiple deliveries?** `process_request()` groups all deliveries for `(scope_id, ad_id)` and `compute_ad_scope_metrics()` sums their spend, outcomes, and secondary numerators/denominators.
14. **Why does `process_request()` fetch `extra_deliveries` for `ab_tests`?** Because an A/B comparison can link a delivery from another scope outside the case's eligible scopes; fetching those ensures both test arms are summarized accurately.
15. **How does `BriefRetriever` work?** It parses all `30` `.md` files in `dataset/campaign_briefs/` once, caches them in memory keyed by `campaign_id`, and returns them on lookup.

### Evidence & Temporal Filtering
16. **What does `as_of` mean?** It is the exact historical date cutoff for a request; no event or report published after `as_of` can be used.
17. **What happens when an ad has two `outcome_reports` snapshots before `as_of`?** `select_latest_outcome_reports()` picks the newer snapshot by `(reported_on, numeric_report_id)`.
18. **What is the difference between `reported_on` and `settles_on`?** `reported_on` is when a row was published; `settles_on` is when the measurement window finishes settling. If `settles_on > as_of`, status is `"pending"`.
19. **How do you filter `ad_limits` by date?** `select_active_ad_limits()` requires **both** `reported_on <= as_of` and `effective_on <= as_of`.
20. **How do you prevent fabricated citations?** `_build_evidence_refs()` collects `known_ids` from real retrieved records, and `verify_case_output()` fails if any cited `source_id` is missing from `known_ids`.

### Metrics, Constraints & Optimization
21. **How is `cost_per_outcome` computed?** `round(total_spend / total_outcomes, 2)`; if `total_outcomes == 0`, status is set to `"unavailable"`.
22. **Where does per-outcome value come from in `net_value` cases?** First `outcome_value_usd`, else per-ad amounts parsed from `question`, else signed contribution parsed from active `ad_limits.reason`.
23. **How do full-budget alternative `net_value` requests work?** `compute_ad_scope_metrics()` computes `floor(reservation_price * outcomes / spend)` projected outcomes, subtracts `incentive_cost_usd` per outcome, subtracts `reservation_price`, and allocates at most one winner if `> 0`.
24. **How are `<=` and `>=` secondary limits evaluated?** `evaluate_secondary_operator()` computes `round((num / den) * 100, 2)` and checks `<= limit + 1e-9` or `>= limit - 1e-9`, so exact boundary equality passes.
25. **How did you handle dual safety checks in requests like `case_429`?** `metrics_engine.py` explicitly checks `live_mode_misrouting_rate` (`numerator == 0`) when the question requires zero live-mode misroutes.
26. **What makes a placement ineligible?** `scope.eligible != 1`, `scope.max_spend_usd <= 0`, active `ad_limit.max_spend_usd <= 0`, or `ad_limit.remaining_capacity <= 0`.
27. **What algorithm allocates budget?** Greedy marginal-efficiency allocation (`allocate_budget()`): rank passing candidates by efficiency for the objective and assign `min(remaining_budget, scope_remaining_cap, ad_cap)`.
28. **Why rank `net_value` by `net_value / spend_usd` instead of total `net_value`?** Because each new dollar should buy the highest marginal return (`case_12` demonstrates `$5.39/$` beating `$4.70/$`).
29. **What happens if a winning ad hits its `ad_limit` below the `scope` cap?** `scope_remaining_cap[sid]` retains the leftover room so the next-best passing ad in that scope can use it.
30. **Why did `case_429` and `case_470` allocate `$0`?** In `case_429`, both ads failed the `>= 94%` floor; in `case_470`, both full-budget options had negative projected net value (`-$35.25` and `-$44.00`).

### Creative & A/B Analysis
31. **How do you detect confounded A/B tests?** `_extract_varied_and_fixed()` checks if more than one creative element changed in `ab_tests.changed_element` (or `"both"`/`"and"` changes).
32. **How do you score video segments?** `analyze_video_segments()` calculates `(cta_clicks / playbacks_at_start) * 100` for each timestamp range and identifies stronger later segments to test as openers.
33. **How do you check whether a proposed test fits the deadline?** `extract_test_specs_from_text()` parses the start date, `ceil(required / daily_rate)` delivery days, plus review days, and compares `settle_date <= target_date`.
34. **What Python 3.15 issue did you hit during date parsing?** `datetime.strptime("January 31", "%B %d")` raises `ValueError` in Python 3.15 without a year; fixed by appending the year from `as_of`.
35. **How do you inspect the 88 media files?** `creative_analyzer.py` verifies file existence, JPEG width/height via binary SOF markers, and MP4 `ftyp` headers—it does not inspect pixels without a vision key.

### Testing, Output & Limitations
36. **How do you enforce LF line endings on Windows?** `csv_writer.py` opens files with `newline=""` and sets `lineterminator="\n"` in `csv.DictWriter`.
37. **How is JSON kept compact and single-line?** `compact_json()` uses `json.dumps(value, ensure_ascii=False, separators=(",", ":"))`.
38. **What does `verifier.py` catch?** Invalid JSON, multiline cells, ineligible scopes, cap overflows, unsettled allocations, budget mismatch, empty rationale, and unknown `source_id` citations.
39. **How is `evaluation/main.py` structured?** It re-queries `dataset/` per `case_id` across `500` rows, checks Evidence, Reasoning, Decision, and CSV format, and writes `evaluation.md` and `usage_report.md`.
40. **What is a known limitation in the current code?** It lacks pixel-level vision without an API key, and `budget_allocator.py` splits partial blocks on `max_confirmed_outcomes` quotes like `case_54`.

---

## E. Simple Answer When a Judge Asks: "How Exactly Does Your Agent Work?"

> *"For each request, my agent reads the campaign brief and queries 8 read-only SQLite databases, locks all data strictly to the `as_of` cutoff date, filters out ineligible scopes and failing safety guardrails, ranks passing ads by efficiency for the requested objective, allocates dollars within layered spend caps while leaving unsupported funds unallocated, evaluates A/B tests and video segments, verifies every rule and citation with `verifier.py`, and writes a validated 500-row UTF-8 LF `output.csv`."*

---

## F. Difficult Questions Judges May Ask (Honest, Defensible Answers)

1. **"Is this really an AI agent or a rule-based pipeline?"**
   - *Honest answer:* Right now at runtime it is a **deterministic tool-orchestrated pipeline** (`0` external LLM calls, `$0.00` token cost), structured around an orchestrator (`CampaignAdvisorAgent`) and specialized tools (`tools/`). I chose deterministic execution so financial calculations, `as_of` cutoffs, and constraints are `100%` reproducible and hallucination-free.
2. **"What makes your system intelligent?"**
   - *Answer:* It handles temporal snapshot resolution, multi-table relational joins, `<=` and `>=` boundary logic, dual safety checks, confounded A/B test detection, test budget/deadline math, and dynamic marginal-efficiency allocation across layered caps—matching `37/37` worked sample plans.
3. **"How do you prevent incorrect budget allocations?"**
   - *Answer:* Two independent gates: `constraint_engine.py` blocks invalid options before optimization, and `verify_case_output()` double-checks every sum, cap, eligibility flag, and guardrail status before any row reaches `output.csv`.
4. **"How do you prevent future data leakage?"**
   - *Answer:* Every temporal table (`deliveries`, `outcome_reports`, `secondary_reports`, `ad_limits`, `ab_tests`, `video_segment_metrics`) is filtered by `<= as_of`, `ad_limits` checks both `effective_on` and `reported_on`, and `settles_on > as_of` forces `"pending"`.
5. **"How do you know recommendations are evidence-based?"**
   - *Answer:* `_build_evidence_refs()` populates `evidence_refs_json` solely from retrieved SQLite IDs (`known_ids`), and `verifier.py` + `evaluation/main.py` reject any unknown or post-cutoff `source_id`.
6. **"Why didn't you use an LLM?"**
   - *Answer:* No external API key was configured in the runtime environment, and for tabular math, date cutoffs, and cap constraints, deterministic Python avoids token cost (`$0.00`) and arithmetic hallucinations. `system_prompt.md` and `UsageTracker` are already in place to plug in a vision/LLM synthesis layer safely.
7. **"How would you improve the solution for production?"**
   - *Answer:* Add a one-time cached multimodal vision pass over the `88` media files, handle indivisible block constraints in `max_confirmed_outcomes` (`case_54`), use a constrained LLM strictly for prose synthesis in `rationale` while keeping `verifier.py` as the deterministic guardrail, and decouple `evaluation/main.py` completely from `tools/` formulas.
