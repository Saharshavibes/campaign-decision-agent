# 04 · Module-by-Module Explanation

Every single Python file, configuration module, prompt file, and test file inside [code](file:///c:/Users/Saharsha/hackerrank-orchestrate-december26/code) is documented below directly from disk.

---

## 1. `code/config/settings.py`
1. **Why it exists:** Centralizes all directory paths, SQLite filenames, and the exact `8`-column output contract in one place so no file hardcodes paths.
2. **Responsibility:** Resolves `DATASET_DIR` (working both inside `code/` and when `code.zip` is extracted into another folder) and defines `OUTPUT_COLUMNS`.
3. **Inputs / Outputs:** Reads filesystem paths (`Path(__file__)`, `Path.cwd()`); exports module-level constants (`SQLITE_FILES`, `OUTPUT_COLUMNS`, `EVALUATION_MD`, etc.).
4. **Called by:** `main.py`, `database.py`, `brief_retriever.py`, `verifier.py`, `csv_writer.py`, `evaluation/main.py`, `tests/test_pipeline.py`.
5. **Actual code example:**
```python
CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent if (CODE_DIR.parent / "dataset").exists() else Path.cwd()
DATASET_DIR = REPO_ROOT / "dataset"
```
*Line-by-line:* Line 5 finds `code/`. Line 6 checks if `dataset/` sits beside `code/`; if not (such as inside an extracted `code.zip` directory), it falls back to the current working directory. Line 7 builds `DATASET_DIR`.

---

## 2. `code/main.py`
1. **Why it exists:** Provides the single command-line entry point (`python code/main.py` or `python main.py`) required by `README.md` and `SUBMISSION.md`.
2. **Responsibility:** Initializes `DatasetStore`, `BriefRetriever`, and `CampaignAdvisorAgent`, loops over all `500` requests, writes `output.csv` and `scored_agent_traces.jsonl`, and prints a JSON run summary.
3. **Inputs / Outputs:** Reads CLI args (`--input`, `--output`, `--traces`, `--dataset-dir`, `--limit`); outputs `output.csv`, `scored_agent_traces.jsonl`, and stdout JSON summary.
4. **Important functions:** `run_pipeline()`, `main()`.
5. **Calls:** `DatasetStore`, `BriefRetriever`, `CampaignAdvisorAgent.process_request()`, `write_output_csv()`.
6. **Actual code example (lines 48–55):**
```python
for req in requests:
    res = agent.process_request(req)
    records.append(res["record"])
    traces.append(res["trace"])
    if res["validation_errors"]:
        total_errors += 1

write_output_csv(records, output_csv)
```
*Line-by-line:* Loops through every request dict, executes the agent, stores the CSV row and trace dict, counts any validation errors, and writes all `500` rows atomically at the end.

---

## 3. `code/agent/campaign_agent.py`
1. **Why it exists:** Acts as the central orchestrator tying retrieval, temporal filtering, math, allocation, creative/A/B analysis, evidence citations, rationale text, and validation into one per-case workflow.
2. **Responsibility:** Coordinates all tools for a single request (`process_request()`), builds `evidence_refs_json` (`_build_evidence_refs()`), builds `rationale` (`_build_rationale()`), and tracks model token/cost metrics (`UsageTracker`).
3. **Inputs / Outputs:** Takes one request `dict` from `marketing_requests.csv`; returns `{"record": output_record, "trace": trace, "validation_errors": validation_errors}`.
4. **Important classes/methods:** `UsageTracker` (`record()`, `summary()`), `CampaignAdvisorAgent` (`__init__()`, `process_request()`, `_build_evidence_refs()`, `_build_rationale()`).
5. **Called by:** `main.py`, `tests/test_pipeline.py`.
6. **Calls:** `BriefRetriever`, `DatasetStore`, `evidence_engine`, `metrics_engine`, `budget_allocator`, `ab_test_analyzer`, `creative_analyzer`, `verifier`, `csv_writer.compact_json`.
7. **Actual code example (lines 160–169):**
```python
grouped_deliveries: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
for d in deliveries:
    sc = scopes_by_id.get(d["scope_id"])
    if not sc or sc.get("eligible") != 1:
        continue
    ad_meta = ads_by_id.get(d["ad_id"], {})
    if ad_meta.get("ad_source") == "peer":
        continue
    grouped_deliveries.setdefault((d["scope_id"], d["ad_id"]), []).append(d)
```
*Line-by-line:* Loops over `as_of`-filtered deliveries, skips any delivery whose scope is missing or `eligible != 1`, skips `peer` (competitor) ads so they can never be funded, and groups remaining deliveries by `(scope_id, ad_id)`.

---

## 4. `code/tools/database.py`
1. **Why it exists:** Isolates all SQLite and CSV reading behind safe, parameterized, read-only methods.
2. **Responsibility:** Opens each `.sqlite` file in `?mode=ro` URI mode, caches `ads.sqlite`, joins scopes/deliveries/limits/reports/A/B tests/video segments, and resolves multi-line `media_path` entries.
3. **Inputs / Outputs:** Takes IDs (`case_id`, `scope_ids`, `delivery_ids`, `ad_ids`, `campaign_id`); returns `List[Dict[str, Any]]`, `Dict`, or resolved `Path` objects.
4. **Important class/methods:** `DatasetStore` (`load_requests()`, `get_scopes_for_case()`, `get_deliveries_for_scopes()`, `get_deliveries_by_ids()`, `get_ads_by_ids()`, `get_peer_ads_for_campaign()`, `get_ad_limits()`, `get_outcome_reports()`, `get_secondary_reports()`, `get_ab_tests_for_deliveries()`, `get_video_segment_metrics()`, `resolve_media_paths()`).
5. **Called by:** `main.py`, `campaign_agent.py`, `evaluation/main.py`, `tests/test_pipeline.py`.
6. **Actual code example (lines 48–56):**
```python
uri = f"file:{path.resolve().as_posix()}?mode=ro"
conn = sqlite3.connect(uri, uri=True)
conn.row_factory = sqlite3.Row
self._conns[db_name] = conn
...
cur = self._conn(db_name).execute(sql, params)
return [dict(row) for row in cur.fetchall()]
```
*Line-by-line:* Opens SQLite strictly read-only (`mode=ro`), maps rows by column name (`sqlite3.Row`), caches the open connection, runs parameterized SQL, and returns plain Python dictionaries.

---

## 5. `code/tools/brief_retriever.py`
1. **Why it exists:** Reads the `30` Markdown client briefs (`dataset/campaign_briefs/*.md`) once and indexes them by `campaign_id`.
2. **Responsibility:** Parses title, `campaign_id`, primary metric description, qualifying outcome, total budget, testing allowance, and deadline text using regex.
3. **Inputs / Outputs:** `get_brief(campaign_id)` returns a `dict` (or `None`).
4. **Important class/methods:** `BriefRetriever` (`_load_all()`, `_parse_brief()`, `get_brief()`).
5. **Called by:** `main.py`, `campaign_agent.py`, `evaluation/main.py`, `tests/test_pipeline.py`.
6. **Actual code example (lines 34–38):**
```python
title_match = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
cid_match = re.search(r"\*\*Campaign ID\*\*\s+`([^`]+)`", text)
primary_match = re.search(r"\*\*Primary metric\*\*\s+(.+)", text)
```

---

## 6. `code/tools/evidence_engine.py`
1. **Why it exists:** Prevents "time-travel" (future leakage) by filtering every historical table against `as_of`.
2. **Responsibility:** Picks the newest report `<= as_of` when multiple snapshots exist, checks `effective_on <= as_of` and `reported_on <= as_of` on `ad_limits`, and classifies report maturity (`confirmed`, `pending`, `unavailable`).
3. **Inputs / Outputs:** Raw SQLite row lists + `as_of` string → filtered dicts/lists or status string.
4. **Important functions:** `_is_on_or_before()`, `select_latest_outcome_reports()`, `select_latest_secondary_reports()`, `select_active_ad_limits()`, `filter_deliveries_by_as_of()`, `filter_ab_tests_by_as_of()`, `filter_video_segments_by_as_of()`, `determine_report_status()`.
5. **Called by:** `campaign_agent.py`, `metrics_engine.py`, `evaluation/main.py`, `tests/test_pipeline.py`.
6. **Actual code example (lines 130–144):**
```python
def determine_report_status(value_present, settles_on, as_of, ...):
    if settles_on and str(settles_on).strip() > as_of:
        return "pending"
    if not value_present:
        if settles_on:
            return "pending"
        return "unavailable"
    return "confirmed"
```
*Line-by-line:* If `settles_on` is after `as_of`, it is `"pending"`. If the value is missing (`None`) with a settle date, it is `"pending"`; without a settle date, `"unavailable"`. Otherwise it is `"confirmed"`.

---

## 7. `code/tools/metrics_engine.py`
1. **Why it exists:** Turns raw delivery spend, outcome counts, secondary numerators/denominators, and contribution terms into decision-ready primary and secondary metric objects.
2. **Responsibility:** Aggregates multiple deliveries per `(ad_id, scope_id)`, computes `cost_per_outcome`, `max_confirmed_outcomes`, and `net_value` (including full-budget reservation projections), evaluates `<=`/`>=` guardrails, and checks separate `"Require zero live-mode misroutes"` rules.
3. **Inputs / Outputs:** Request, scope, `ad_id`, deliveries, latest reports, active limit → one enriched metric entry `dict`.
4. **Important functions:** `parse_ad_contributions_from_text()`, `parse_single_contribution_from_reason()`, `is_full_budget_alternative_request()`, `evaluate_secondary_operator()`, `compute_ad_scope_metrics()`.
5. **Called by:** `campaign_agent.py`, `ab_test_analyzer.py`, `evaluation/main.py`, `tests/test_pipeline.py`.
6. **Actual code example (lines 53–67):**
```python
def evaluate_secondary_operator(value_pct, operator, limit_pct, status):
    if status != "confirmed" or value_pct is None:
        return None
    eps = 1e-9
    if operator == "<=":
        return value_pct <= limit_pct + eps
    if operator == ">=":
        return value_pct >= limit_pct - eps
    raise ValueError(f"Unsupported secondary operator: {operator}")
```
*Line-by-line:* Returns `None` (`null`) if unsettled; otherwise compares `value_pct` to `limit_pct` using `1e-9` floating-point tolerance so exact equality passes for both `<=` and `>=`.

---

## 8. `code/tools/constraint_engine.py`
1. **Why it exists:** Enforces every hard rule before budget allocation so no ineligible, over-cap, or unsafe placement gets funded.
2. **Responsibility:** Computes `effective_cap_usd` and collects human-readable `block_reasons` for rejected candidates.
3. **Inputs / Outputs:** One `metric_entry` + `request_budget_usd` → `{"allocatable": bool, "effective_cap_usd": float, "block_reasons": List[str]}`.
4. **Important functions:** `compute_effective_cap()`, `check_candidate_allocatable()`.
5. **Called by:** `budget_allocator.py`.
6. **Actual code example (lines 20–48):** Computes `cap = min(request_budget_usd, scope_cap, ad_cap)` and immediately returns `0.0` with a reason if `eligible != 1`, `scope_cap <= 0`, `remaining_capacity <= 0`, or `ad_cap <= 0`.

---

## 9. `code/tools/budget_allocator.py`
1. **Why it exists:** Decides which passing `(ad_id, scope_id)` placements receive funding and how many USD each gets.
2. **Responsibility:** Filters candidates via `check_candidate_allocatable()`, ranks winners via `_sort_key()`, allocates greedily within `scope_remaining_cap`, handles full-budget single-pick alternatives, and computes `unallocated_budget_usd`.
3. **Important functions:** `clean_usd()`, `_safety_margin_score()`, `_sort_key()`, `allocate_budget()`.
4. **Called by:** `campaign_agent.py`, `tests/test_pipeline.py`.
5. **Actual code example (lines 106–128):** Picks `alloc = min(remaining_budget, sc_rem, ad_cap)` in efficiency order, deducts from both `remaining_budget` and `scope_remaining_cap[sid]`, and breaks early if `is_full_budget_alt` is `True`.

---

## 10. `code/tools/creative_analyzer.py`
1. **Why it exists:** Inspects ad copy, peer creatives, `video_segment_metrics`, and local `.jpg`/`.mp4` asset headers to propose evidence-backed creative improvements.
2. **Responsibility:** Formats segment timestamps (`00:03–00:04`), reads JPEG dimensions from SOF binary markers and MP4 `ftyp` headers, ranks video segments by CTA clicks per 100 starts, and triggers creative recommendations only when asked or when an A/B test is confounded.
3. **Important functions:** `format_ms_range()`, `inspect_jpeg_dimensions()`, `inspect_mp4_header()`, `inspect_media_metadata()`, `analyze_video_segments()`, `_question_requests_creative_or_test()`, `detect_creative_opportunities()`.
4. **Called by:** `campaign_agent.py`.
5. **Actual code example (lines 96–101):** `cta_rate = round((cta / pstart) * 100.0, 2) if pstart > 0 else 0.0` compares CTA click intensity across video timestamp segments.

---

## 11. `code/tools/ab_test_analyzer.py`
1. **Why it exists:** Summarizes completed `ab_tests`, detects confounded multi-variable experiments, and builds feasible follow-up A/B test proposals.
2. **Responsibility:** Joins each A/B arm's deliveries to `as_of` outcomes/secondary counts, flags confounding (`len(varied) > 1`), parses two-arm media + setup fees (`estimated_cost_usd`) and delivery + review days (`fits_deadline`), and computes `fits_budget` against `unallocated_budget_usd`.
3. **Important functions:** `_parse_date()`, `_extract_varied_and_fixed()`, `analyze_completed_comparisons()`, `extract_test_specs_from_text()`, `propose_followup_test()`.
4. **Called by:** `campaign_agent.py`, `evaluation/main.py`, `tests/test_pipeline.py`.

---

## 12. `code/tools/verifier.py`
1. **Why it exists:** Acts as an internal safety net catching bugs before any row is written to `output.csv`.
2. **Responsibility:** Re-verifies JSON parsing, single-line formatting, eligibility, scope caps, ad caps, primary/secondary statuses, budget reconciliation (`sum(alloc) + unallocated == budget`), non-empty rationale, and that every cited `source_id` exists in `known_source_ids`.
3. **Important function:** `verify_case_output()`.
4. **Called by:** `campaign_agent.py`.

---

## 13. `code/tools/csv_writer.py`
1. **Why it exists:** Enforces strict UTF-8, single-line JSON, and Unix LF (`\n`) formatting on Windows.
2. **Important functions:** `compact_json()` (`json.dumps(..., ensure_ascii=False, separators=(",", ":"))`) and `write_output_csv()` (`csv.DictWriter(..., lineterminator="\n")`).
3. **Called by:** `main.py`, `campaign_agent.py`.

---

## 14. `code/evaluation/main.py` & `code/tests/test_pipeline.py`
- **`evaluation/main.py`:** Re-reads `dataset/` independently for all `500` rows in `output.csv`, verifies **Evidence**, **Reasoning**, **Decision**, and CSV file formatting (`_check_csv_file_format()`), and generates `evaluation/evaluation.md` and `evaluation/usage_report.md`.
- **`tests/test_pipeline.py`:** Runs `7` automated tests (`5` unit tests on temporal filtering, unsettled status, `<=`/`>=` boundaries, allocator spillover, confounded A/B + deadline math; plus `2` integration tests checking `37/37` sample benchmark alignment and the `500`-row `output.csv` contract).

---

## 15. Supporting Files (`system_prompt.md`, `requirements.txt`, `README.md`, `__init__.py`)
- **`code/agent/prompts/system_prompt.md`:** A 6-rule system prompt template prepared for optional multimodal/LLM mode (not called by the deterministic pipeline).
- **`code/requirements.txt`:** Documents that zero third-party packages are needed for the core pipeline (with `google-genai` and `pillow` commented as optional).
- **`code/README.md`:** Setup instructions, exact commands (`python code/main.py` / `python3 main.py`), comparison/evaluator explanation, and `$0.00` determinism note.
- **`code/config/__init__.py`, `code/tools/__init__.py`, `code/agent/__init__.py`:** Minimal package marker files allowing clean module imports.
