# 09 · Evaluation and Testing

---

## 1. How `code/evaluation/main.py` Works

`evaluation/main.py` acts as an independent whole-agent auditor running **after** `output.csv` is generated.

For each of the `500` rows in `dataset/marketing_requests.csv`:
1. **`_check_csv_file_format(output_csv)`:** Reads raw bytes to verify zero `CRLF` (`\r\n`) endings, valid UTF-8 encoding, and exact header equality against `OUTPUT_COLUMNS`.
2. **`evaluate_case()`:** Re-queries `DatasetStore` and `BriefRetriever` independently from `dataset/` at `as_of` and inspects three pillars:
   - **Evidence checks (`500/500 PASS`):** Brief exists; every `*_json` cell parses as a single-line JSON array; `evidence_refs_json` is non-empty and every `source_id` belongs to the `as_of`-filtered `valid_source_ids` set; trace includes `retrieve_brief` and `temporal_filter`.
   - **Reasoning checks (`500/500 PASS`):** Recomputes `compute_ad_scope_metrics()` for all eligible `(ad, scope)` pairs and confirms `decision_metrics_json` `primary` and `secondary` match exactly; verifies analyzed A/B IDs existed by `as_of`; verifies proposed test `estimated_cost_usd`, `fits_budget`, and `fits_deadline` against `extract_test_specs_from_text()`; checks creative `source_id` validity.
   - **Decision checks (`500/500 PASS`):** Verifies every allocation is `> 0`, targets `eligible == 1`, respects `case_scopes.max_spend_usd`, active `ad_limits.max_spend_usd`, `remaining_capacity`, confirmed/projected primary status, confirmed passing secondary guardrail, separate safety checks, `total_alloc <= budget_usd`, exact `total_alloc + unallocated == budget_usd`, and non-empty `rationale`.
3. **Output reports:** Writes `code/evaluation/evaluation.md` (aggregate summary + `500` per-case verdict rows) and `code/evaluation/usage_report.md` (`0` model calls, `0` tokens, `$0.00` cost).

---

## 2. What `500/500 PASS` and `37/37` Sample Alignment Mean

- **`500 / 500 PASS` in `evaluation.md`:** Proves **internal consistency and strict rule compliance**—zero future-date leaks, zero budget overflows, zero invalid citations, zero schema/JSON/LF errors, and exact agreement between the evaluator's independent metric recomputation and `output.csv`.
- **`37 / 37` in `test_sample_benchmark_exact_alignment`:** Proves **100% exact allocation and unallocated-budget match** against HackerRank's `37` official worked reference solutions in `dataset/sample_output.csv` (and earlier checks verified `37/37` metric and creative/comparison structural presence).

---

## 3. Automated Unit & Integration Tests (`code/tests/test_pipeline.py`)

Running `python -m unittest discover -s code/tests -v` executes **7 tests** (`0.300s`):
1. `test_temporal_report_selection_respects_as_of` — verifies newer snapshots after `as_of` are ignored and snapshots `<= as_of` are selected.
2. `test_unsettled_status_and_active_ad_limits` — verifies `pending` vs `unavailable` vs `confirmed` status and `effective_on > as_of` filtering.
3. `test_secondary_operators_and_exact_boundary` — verifies `<=`, `>=`, exact equality (`10.0 <= 10.0`, `92.0 >= 92.0`), and `None` when pending.
4. `test_budget_allocator_caps_and_overflow_prevention` — verifies `ad_limit` cap (`$30`), scope cap (`$70`), multi-ad spillover (`$40`), and unallocated balance (`$30`).
5. `test_confounded_ab_detection_and_deadline_math` — verifies multi-variable A/B confounding flag, two-arm cost (`$46`), and `fits_deadline = False`.
6. `test_sample_benchmark_exact_alignment` — runs the full agent on all `37` sample requests and asserts `0` validation errors plus exact allocation and unallocated-budget match against `sample_output.csv`.
7. `test_root_output_csv_contract` — verifies `output.csv` exists at root, LF-only, UTF-8, exact `8` columns, `500` rows in exact `case_id` order, and valid single-line JSON arrays.

---

## 4. What Tests Do NOT Cover & Internal vs. Official Scoring

- **Not covered by local tests:** Semantic prose accuracy of `rationale` and `creative_recommendations_json`, visual pixel correctness on `.jpg`/`.mp4` assets, and unseen phrasing rules like indivisible `max_confirmed_outcomes` blocks (`case_54`) because `evaluation/main.py` shares the same `metrics_engine` and `ab_test_analyzer` formulas as the agent!
- **Internal validation vs. HackerRank scoring:** HackerRank does **not** release an answer key for the `500` scored rows in `marketing_requests.csv`. Local tests confirm `100%` constraint, schema, and `37`-sample alignment, whereas the official leaderboard score comes from HackerRank's private hidden ground truth and rubric.
