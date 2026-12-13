# Are the Campaigns Working? — Solution README

Modular Python 3 solution for the HackerRank Orchestrate December 2026 challenge.

## Setup

No third-party dependencies are required for the core pipeline (Python 3.10+ standard library only). Optionally install packages in `requirements.txt` if enabling external multimodal LLM calls.

## Reproduce `output.csv`

Run from the repository root (`hackerrank-orchestrate-december26/`):

```bash
python3 code/main.py
```

On Windows PowerShell:

```powershell
python code/main.py
```

When running directly from the extracted `code.zip` directory (placed alongside `dataset/` in the parent directory):

```bash
python3 main.py
```

This reads `dataset/marketing_requests.csv`, queries the SQLite databases and campaign briefs under `dataset/`, validates every decision, writes `output.csv` at the repository root, and writes per-case execution traces to `code/evaluation/scored_agent_traces.jsonl`.

## Run the Evaluator & Automated Tests

```powershell
python code/evaluation/main.py
python -m unittest discover -s code/tests -v
```

- `code/evaluation/main.py` generates `code/evaluation/evaluation.md` (500 per-case verdicts) and `code/evaluation/usage_report.md` (model call, token, and cost report).

## Architecture Overview

- `tools/database.py`: Read-only parameterized SQLite & CSV loader (`DatasetStore`).
- `tools/brief_retriever.py`: Cached parser for the 30 Markdown briefs in `dataset/campaign_briefs/`.
- `tools/evidence_engine.py`: Enforces each request's `as_of` reporting cutoff across outcome reports, secondary reports, `ad_limits` (`effective_on <= as_of` and `reported_on <= as_of`), deliveries, `ab_tests`, and `video_segment_metrics`.
- `tools/metrics_engine.py`: Computes `cost_per_outcome`, `net_value` (including question-embedded and `ad_limits`-embedded contribution terms and full-budget reservation projections), `max_confirmed_outcomes`, and `<=`/`>=` secondary guardrails (plus separate zero-misroute checks when specified).
- `tools/constraint_engine.py` & `tools/budget_allocator.py`: Enforces eligibility, scope caps, ad caps, remaining capacity, and secondary limits before allocating greedily by marginal objective efficiency.
- `tools/creative_analyzer.py` & `tools/ab_test_analyzer.py`: Inspects ad copy, peer ads, local `.jpg`/`.mp4` metadata, and `video_segment_metrics`; detects multi-variable confounding in completed `ab_tests`; and computes two-arm test budgets and deadline feasibility for proposed experiments.
- `tools/verifier.py` & `tools/csv_writer.py`: Validates schema, budget reconciliation, caps, and source IDs before writing UTF-8 LF CSV output.

## Comparisons, Evaluation, and Reproducibility

- **A/B comparisons**: Completed `ab_tests` reported by `as_of` are evaluated across their exact delivery arms. Comparisons varying multiple creative elements simultaneously are flagged as confounded, prompting single-variable follow-up proposals with `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, and `fits_deadline` where specified.
- **Evaluator design**: `evaluation/main.py` independently re-reads the SQLite archive at `as_of`, recomputes primary and secondary metrics, verifies A/B isolation and test feasibility, checks budget/scope/ad limits, and confirms UTF-8 LF CSV compliance.
- **Determinism and model costs**: The core pipeline is 100% deterministic with zero external API calls (`$0.00` token cost across 500 requests), producing identical outputs on every run.
