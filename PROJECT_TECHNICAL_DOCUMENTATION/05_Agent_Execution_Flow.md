# 05 · Agent Execution Flow

This document traces the **exact execution lifecycle** of your program from the moment you run `python code/main.py` until `output.csv` is written to disk.

---

## Stage-by-Stage Execution Lifecycle

| Stage | Input | Processing Logic | Actual Function / Method | Output Produced | Next Receiver |
| --- | --- | --- | --- | --- | --- |
| **1. CLI Startup** | CLI args (`--input`, `--output`, `--traces`, `--dataset-dir`, `--limit`) | Parse arguments, resolve `DATASET_DIR` | `main()` in `code/main.py` | Arguments passed to `run_pipeline()` | `run_pipeline()` |
| **2. Initialization** | `dataset_dir` | Create `DatasetStore`, `BriefRetriever`, `CampaignAdvisorAgent` | `run_pipeline()` in `code/main.py` | Initialized tool/agent instances | `DatasetStore.load_requests()` |
| **3. Load Input CSV** | `dataset/marketing_requests.csv` | Open UTF-8 CSV via `csv.DictReader` preserving row order | `DatasetStore.load_requests()` | List of `500` request `dict`s | `for req in requests:` loop |
| **4. Parse Case IDs** | Single `req` dict | Read `case_id`, `campaign_id`, `as_of`, `budget_usd` | `CampaignAdvisorAgent.process_request()` | Scalar identifiers & cutoff string | `BriefRetriever` & `DatasetStore` |
| **5. Brief Retrieval** | `campaign_id` | Return cached parsed `.md` brief from `dataset/campaign_briefs/` | `BriefRetriever.get_brief()` | `brief` dict (`title`, `source_id`, etc.) | `_build_evidence_refs()` |
| **6. Scope Query** | `case_id` | `SELECT * FROM case_scopes WHERE case_id = ?` | `DatasetStore.get_scopes_for_case()` | Candidate `scopes` + `scopes_by_id` | `get_deliveries_for_scopes()` |
| **7. Delivery Query & Cutoff** | `scope_ids`, `as_of` | Fetch `delivery_report` rows, keep `delivery_date <= as_of` | `filter_deliveries_by_as_of()` | `deliveries` + `scope_delivery_ids` | A/B, ads, limits, reports |
| **8. Cross-Scope A/B Fetch** | `scope_delivery_ids`, `as_of` | Fetch `ab_tests` touching case deliveries, keep `reported_on <= as_of`, fetch any cross-scope arm deliveries | `get_ab_tests_for_deliveries()`, `filter_ab_tests_by_as_of()` | `ab_grouped`, `all_deliveries`, `deliveries_by_id` | `get_ads_by_ids()`, reports |
| **9. Ads, Limits & Reports** | `all_delivery_ids`, `scope_ids`, `as_of` | Fetch ads + peer ads; keep active `ad_limits` (`effective_on <= as_of` & `reported_on <= as_of`), latest `outcome_reports`, latest `secondary_reports`, `video_segment_metrics` | `select_active_ad_limits()`, `select_latest_outcome_reports()`, `select_latest_secondary_reports()`, `filter_video_segments_by_as_of()` | Filtered dictionaries keyed by `(scope_id, ad_id)` or `delivery_id` | Eligible grouping loop |
| **10. Eligible Grouping** | `deliveries`, `scopes_by_id`, `ads_by_id` | Keep only deliveries where `scope["eligible"] == 1` and `ad_source != "peer"`; group by `(scope_id, ad_id)` | Loop inside `process_request()` (lines 160–169) | `grouped_deliveries` | `compute_ad_scope_metrics()` |
| **11. Metrics Calculation** | `(sid, aid)` deliveries, reports, active limit | Aggregate spend, outcomes, secondary numerator/denominator, check `settles_on <= as_of`, evaluate objective & `<=`/`>=` | `compute_ad_scope_metrics()` in `metrics_engine.py` | `metric_entries` list | `allocate_budget()` |
| **12. Constraints & Allocation** | `request`, `metric_entries` | Gate candidates via `check_candidate_allocatable()`, rank via `_sort_key()`, assign `min(rem, scope_cap, ad_cap)` | `allocate_budget()` in `budget_allocator.py` | `allocations`, `unallocated_budget_usd`, `diagnostics` | Creative/A/B + Rationale |
| **13. Completed A/B Analysis** | `ab_grouped`, `deliveries_by_id`, reports | Summarize arms, primary/secondary rates, detect multi-variable confounding | `analyze_completed_comparisons()` in `ab_test_analyzer.py` | `analyzed_abs` | `creative_analyzer` & `comparisons_out` |
| **14. Creative Inspection** | `ads_by_id`, `peer_ads`, `video_segments`, `analyzed_abs`, `allocations` | Check JPEG/MP4 file headers, video CTA lift, confounded tests, or explicit prompt test asks | `detect_creative_opportunities()` in `creative_analyzer.py` | `creative_recs`, `media_inspected` | `propose_followup_test()` |
| **15. Proposed A/B Design** | `request`, `creative_recs`, `analyzed_abs`, `unallocated`, `active_limits` | Build single-variable follow-up proposal + test cost (`fits_budget`) & timing (`fits_deadline`) | `propose_followup_test()` in `ab_test_analyzer.py` | `proposed_abs` | `comparisons_out` |
| **16. Citations & Rationale** | All retrieved records & decisions | Build deduplicated `evidence_refs_json` + `known_ids`; summarize plan in plain text | `_build_evidence_refs()`, `_build_rationale()` | `evidence_refs`, `known_ids`, `rationale` | `output_record` |
| **17. Inline Verification** | `output_record`, `scopes_by_id`, `metric_entries`, `active_limits_by_key`, `known_ids` | Check JSON arrays, single-line strings, caps, eligibility, guardrails, budget sum, valid `source_id`s | `verify_case_output()` in `verifier.py` | `validation_errors` list (`[]` when valid) | `run_pipeline()` |
| **18. Export CSV & Traces** | All `500` `records` and `traces` | Write UTF-8 LF `output.csv` and JSONL traces (`scored_agent_traces.jsonl`) | `write_output_csv()` in `csv_writer.py` | `output.csv` + `scored_agent_traces.jsonl` | End of `main.py` |

---

## Key Anti-Leakage Mechanism (Stage 8 & 9)

Why can future data **never** leak into a decision?
Because `CampaignAdvisorAgent.process_request()` passes `as_of` into **six separate temporal filter functions** before any metric or constraint is computed:
1. `filter_deliveries_by_as_of(..., as_of)` → blocks future deliveries.
2. `filter_ab_tests_by_as_of(..., as_of)` → blocks future comparisons.
3. `select_active_ad_limits(..., as_of)` → blocks future or not-yet-effective limits (`effective_on > as_of` or `reported_on > as_of`).
4. `select_latest_outcome_reports(..., as_of)` → blocks future outcome snapshots (`reported_on > as_of`).
5. `select_latest_secondary_reports(..., as_of)` → blocks future secondary snapshots (`reported_on > as_of`).
6. `filter_video_segments_by_as_of(..., as_of)` → blocks future video metrics.

Even if a snapshot was published on `as_of` (`reported_on <= as_of`), `determine_report_status()` checks `settles_on > as_of`: if the measurement window has not finished settling yet, the metric is marked `"pending"` and blocked from receiving budget.
