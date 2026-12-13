# 02 · Project Planning and Design

> **Traceability note:** Where historical planning steps are documented in [AGENTS.md](../AGENTS.md), [SUBMISSION.md](../SUBMISSION.md), and [log.txt](../log.txt), they are cited directly. Internal rationale not explicitly written in `log.txt` is clearly marked as **implementation-based reconstruction**.

---

## 1. Breaking the Problem into Smaller Tasks

From [log.txt](../log.txt) and the structure inside `code/`, the challenge was split into **six clear stages**:

1. **Repository & schema discovery:** Inspect all `8` SQLite databases, `30` briefs, `88` media files, and `37` worked sample plans before writing code.
2. **Data & temporal foundation:** Build read-only parameterized SQL access (`database.py`, `brief_retriever.py`) and strict `as_of` date cutoff rules (`evidence_engine.py`).
3. **Math & rule enforcement:** Separate metric formulas (`metrics_engine.py`), eligibility/spend caps (`constraint_engine.py`), and budget optimization (`budget_allocator.py`).
4. **Creative & A/B analysis:** Inspect copy, peer ads, video segment CTA lift (`creative_analyzer.py`), and completed/proposed experiments (`ab_test_analyzer.py`).
5. **Orchestration, verification & export:** Wire everything per-case (`campaign_agent.py`), run pre-write sanity checks (`verifier.py`), and output UTF-8 LF CSV (`csv_writer.py`).
6. **Independent auditing & testing:** Build an independent grading script (`evaluation/main.py`) and unit/integration tests (`tests/test_pipeline.py`) benchmarked against `sample_output.csv`.

---

## 2. Translating Requirements into Software Components

| Requirement in `problem_statement.md` | Software Component Created |
| --- | --- |
| Read `campaign_briefs/*.md` and `8` SQLite tables safely | `tools/brief_retriever.py`, `tools/database.py` |
| Enforce `as_of` cutoff (`reported_on`, `effective_on`, `settles_on`) | `tools/evidence_engine.py` |
| Support `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, `<=`/`>=` | `tools/metrics_engine.py` |
| Enforce `eligible`, scope caps, ad limits, capacity | `tools/constraint_engine.py` |
| Allocate budget and leave unsupported funds open | `tools/budget_allocator.py` |
| Analyze creative copy, timestamps, peer ads, media files | `tools/creative_analyzer.py` |
| Analyze A/B arms, confounding, test cost & deadline feasibility | `tools/ab_test_analyzer.py` |
| Validate constraints, schema, and `source_id` citations | `tools/verifier.py` |
| Export UTF-8 LF `output.csv` with compact JSON arrays | `tools/csv_writer.py` |
| Orchestrate per-case flow, traces, and token tracking | `agent/campaign_agent.py`, `main.py` |
| Grade all 500 cases and write `evaluation.md` + `usage_report.md` | `evaluation/main.py` |

---

## 3. Why a Modular Architecture Was Selected

*(Implementation-based reconstruction supported by `code/README.md` and `code/tests/test_pipeline.py`)*

1. **Testability:** Writing small, pure Python functions (like `evaluate_secondary_operator` or `select_active_ad_limits`) lets `tests/test_pipeline.py` unit-test boundary conditions in milliseconds without spinning up all `500` cases.
2. **Error isolation:** When a bug appeared during development (for example, Python 3.15 throwing a `ValueError` on month-day `strptime` strings, or dual secondary safety checks in `case_429`), only one focused module (`ab_test_analyzer.py` or `metrics_engine.py`) needed editing.
3. **Evaluator reuse:** `evaluation/main.py` can directly import `DatasetStore`, `evidence_engine`, and `metrics_engine` to independently verify `output.csv` against the raw SQLite databases.

---

## 4. Prioritizing Constraints, Evidence, and Budget Allocation

The core design principle visible across `constraint_engine.py` and `budget_allocator.py` is **Constraints Before Optimization**:
- **Priority 1 (Temporal truth):** Exclude any record with `reported_on > as_of` or `effective_on > as_of`, and mark `settles_on > as_of` as `"pending"`.
- **Priority 2 (Hard eligibility & safety gates):** Reject `eligible != 1`, `max_spend_usd <= 0`, `remaining_capacity <= 0`, unsettled primary/secondary metrics, failed secondary guardrails (`<=` or `>=`), and separate safety checks (`live_mode_misrouting_rate`).
- **Priority 3 (Greedy marginal efficiency allocation):** Only after candidates pass Priorities 1 and 2 are they sorted by efficiency (`_sort_key`) and funded up to `min(remaining_budget, scope_remaining_cap, ad_cap)`.

---

## 5. Key Design Decisions, Assumptions, and Trade-Offs

| Decision | Trade-Off Made | Why It Was Chosen |
| --- | --- | --- |
| **Pure Python standard library (`0` third-party deps)** | No `pandas`, `Pillow`, `opencv`, or external LLM SDK required | Guarantees `code.zip` runs in any clean Python 3.10+ environment without `pip install` failures |
| **Deterministic pipeline with `0` live LLM calls** | No pixel-level image/video vision or LLM-written custom prose per sub-question | Eliminates hallucinated math, works offline with no API key, achieves `$0.00` token cost and `100%` reproducibility |
| **Persistent SQLite read-only connections in `DatasetStore`** | Keeps 8 file handles open for the batch run | Processes all `500` cases in under a second instead of opening/closing `4,000` connections |
| **One-step pre-write `verify_case_output()`** | Slightly more code per case | Prevents silent schema, budget-overflow, or fake-citation bugs from ever reaching `output.csv` |
| **Regex-based parsing for embedded `question` / `ad_limits` rules** | Fragile if unseen phrasings differ sharply from the `500`-case patterns | Extracted exact per-ad `net_value` contributions (`52/52` resolved) and two-arm test cost/deadlines deterministically |

### Development Issues Found and Fixed (from `log.txt`)
1. **Python 3.15 `strptime` error:** Parsing `"January 31"` with `%B %d` raised a `ValueError` in Python 3.15 because no year was attached. Fixed in `ab_test_analyzer.py` (`_parse_date()`) by appending `default_year` from `as_of`.
2. **False-positive creative/test triggers:** Words like `"stress-test"` (`case_08`) or `"test-mode"` (`case_429`) initially triggered `creative_analyzer.py` and `ab_test_analyzer.py`. Fixed using strict word-boundary regexes (`_question_requests_creative_or_test()` and `explicit_test_ask`).
3. **Separate dual safety checks:** Requests like `case_429` required checking both `first_attempt_assigned_test_link_share` and `live_mode_misrouting_rate == 0`. Fixed in `campaign_agent.py` (passing `secondary_metric=None` to `select_latest_secondary_reports()`), `metrics_engine.py`, and `constraint_engine.py`.
4. **Extracted ZIP path resolution:** Running `main.py` from an extracted `code.zip` outside `code/` failed to find `dataset/`. Fixed in `settings.py` (`REPO_ROOT` fallback to `Path.cwd()`) and `--dataset-dir` in `main.py`.
