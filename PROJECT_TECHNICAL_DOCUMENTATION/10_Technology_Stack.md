# 10 · Technology Stack and Design Choices

Inspected directly from `code/requirements.txt` and all `import` statements across `code/**/*.py`.

---

## Complete Technology Stack Table

| Technology / Library | Where Used | Why Selected | Alternatives | Advantages | Limitations |
| --- | --- | --- | --- | --- | --- |
| **Python 3 (`3.15.2`)** | Entire `code/` pipeline, evaluator, tests | Clean readability, built-in data/SQL/CSV/JSON libs, official starter target | Node.js/TypeScript, Go, Java | Fast development, zero build step, strong stdlib | Slower than compiled languages on massive datasets |
| **`sqlite3` (stdlib)** | `tools/database.py` | Official dataset is 8 `.sqlite` files; supports `?mode=ro` read-only URI & `?` params | Pandas `read_sql`, SQLAlchemy | Zero dependencies, safe parameterized queries, fast indexed lookups | Requires writing raw SQL strings |
| **`csv` & `json` (stdlib)** | `database.py`, `csv_writer.py`, `verifier.py`, `evaluation/main.py`, `tests/` | Exact control over `lineterminator="\n"`, UTF-8, and compact `separators=(",",":")` | `pandas.to_csv`, `orjson` | Zero install size, avoids Windows CRLF & pandas type-coercion bugs | Manual handling of numeric formatting (`clean_usd`) |
| **`re`, `math`, `datetime` (stdlib)** | `brief_retriever.py`, `evidence_engine.py`, `metrics_engine.py`, `creative_analyzer.py`, `ab_test_analyzer.py` | Parse Markdown briefs, dates, contribution terms, test pricing/deadlines, `floor()` projections | LLM extraction / spaCy | Deterministic, instant, `$0` cost, offline | Fragile on unexpected phrasing variations |
| **`struct` & `pathlib` (stdlib)** | `creative_analyzer.py`, `settings.py`, `database.py` | Cross-platform paths and binary JPEG SOF / MP4 `ftyp` header checks | `Pillow`, `opencv-python`, `ffmpeg` | Zero external binaries needed | Reads image dimensions/container only, not pixels/frames |
| **`unittest` (stdlib)** | `tests/test_pipeline.py` | Built-in test runner (`python -m unittest`) | `pytest` | Works in any clean Python install with zero `pip install` | Slightly more verbose assertions than `pytest` |
| **`argparse`, `time`, `os`, `sys`** | `main.py`, `evaluation/main.py`, `campaign_agent.py` | Clean CLI flags, latency profiling, optional env-var API key detection | `click`, `typer` | Zero dependencies | Basic CLI help formatting |
| **Optional: `google-genai`, `pillow`** | Listed commented in `requirements.txt` | Documented hook for future multimodal vision/LLM mode | `openai`, `anthropic` | Would unlock pixel/frame inspection & richer prose | Not installed; requires external API key & network |

---

## Core Architectural Questions Answered

- **Why Python?** Matches the repository's `code/main.py` and `code/evaluation/main.py` starter layout and handles CSV, JSON, SQLite, and text processing cleanly in standard library.
- **Why SQLite?** The challenge provides `8` `.sqlite` files directly; querying them in read-only URI mode preserves source truth without duplicating data into memory.
- **Is any external LLM/API integrated?** **No.** `CampaignAdvisorAgent` checks `os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")` (`self.llm_enabled`), and `system_prompt.md` + `UsageTracker` exist as scaffolding, **but no LLM HTTP call is implemented or executed**.
- **Is the solution offline?** **Yes — 100% offline with zero external dependencies**, running solely on Python 3's standard library.
