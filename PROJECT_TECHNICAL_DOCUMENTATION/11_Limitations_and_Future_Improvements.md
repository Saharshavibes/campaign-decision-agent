# 11 · Limitations and Future Improvements

---

## Implemented vs. Unimplemented Features Summary

| Feature | Status | Reality in Code |
| --- | --- | --- |
| SQLite retrieval, `as_of` cutoffs, `<=`/`>=` guardrails, 3 objectives, greedy allocation, `verifier.py`, `evaluation/main.py`, `tests/` | **Implemented** | Complete, deterministic, passes `500/500` internal checks and `37/37` sample allocations/metrics |
| `UsageTracker` & `system_prompt.md` | **Partially implemented (scaffolding)** | Tracks calls/tokens cleanly if called, and prompt file exists, but no live LLM caller invokes them |
| Pixel-level `.jpg`/`.mp4` inspection, live multimodal LLM prose synthesis, and `max_confirmed_outcomes` indivisible block quotes | **Unimplemented** | Only file headers/sizes are checked locally; `case_54`-style indivisible block quotes in `max_confirmed_outcomes` are not yet isolated |

---

## Seven Concrete Limitations of the Current Implementation

1. **No pixel-level image or video-frame understanding:** `creative_analyzer.py` inspects JPEG `width`/`height` and MP4 `ftyp` signatures—not what objects, cups, scenes, or on-screen text appear visually in the `88` assets. Questions requiring visual inspection beyond `ad_copy` and `video_segment_metrics` miss visual cues.
2. **Regex-bound natural language understanding:** `extract_test_specs_from_text()` and `parse_ad_contributions_from_text()` rely on regular expressions tuned to observed patterns. Unseen wording in new datasets would not parse automatically.
3. **Indivisible block constraint gap in `max_confirmed_outcomes` (`case_54`):** `budget_allocator.py` enforces mutually exclusive full-budget blocks for `net_value` (`full_budget_alternative`), but when a `max_confirmed_outcomes` request says *"Book at most one complete block... No partial blocks"* (`case_54`), it currently allocates greedily across two ads (`$71` + `$89`) instead of treating the `$150` quote (`ad-limit_713`) as indivisible.
4. **Template-based `rationale` prose:** `_build_rationale()` generates concise, accurate summaries of funded ads, metrics, and test fit, but does not directly compute or narrate prose sub-questions (such as *"what if one more return occurred in the cohort?"* or *"claims per $100"*).
5. **Dual guardrail generalization:** `metrics_engine.py` specifically checks `"require zero live-mode misroutes"` (`live_mode_misrouting_rate`), rather than dynamically discovering arbitrary second metrics embedded only in prose.
6. **Shared evaluator logic (non-independent math check):** `evaluation/main.py` uses independent SQL queries and format checks, **but** imports `compute_ad_scope_metrics` and `extract_test_specs_from_text` directly from `tools/`, so any bug inside those two functions would pass both the agent and evaluator.
7. **Sequential single-process execution:** Fine for `500` local SQLite rows (< 1 second), but adding synchronous LLM calls across `500` cases without caching or async batching would become slow and costly.

---

## Realistic Future Hybrid Architecture (Without Changing Current Files)

To upgrade toward a Top-3 production-grade hybrid system later:
1. **Keep the deterministic core untouched:** Keep `database.py`, `evidence_engine.py`, `metrics_engine.py`, `constraint_engine.py`, `budget_allocator.py`, and `verifier.py` as hard mathematical truth.
2. **Add a one-time offline Vision Cache:** Run a multimodal vision model (e.g., Gemini) **once** across the `88` media files in `dataset/media/` and cache structured JSON descriptions (objects, cup counts, timestamps, on-screen text) to disk.
3. **Add a constrained LLM Synthesis Layer:** Pass the deterministic `metric_entries`, `allocations`, `ab_analyses`, and cached media descriptions to an LLM using `system_prompt.md` *only* to answer prose sub-questions in `rationale` and enrich `creative_recommendations_json`, then lock numeric allocations through `verifier.py` so an LLM can **never** violate budget, caps, or `as_of` rules.
