# 03 · System Architecture

---

## 1. Architecture Style Classification

Your project is a **Modular Monolith** executing a **Deterministic Tool-Orchestrated Pipeline** (sometimes called a *deterministic agent-tool pipeline*).

- **Why "Modular Monolith" (not microservices)?** All code runs inside a single Python process and single codebase (`code/`), with zero network services, Docker containers, or message queues. Yet inside that single process, responsibilities are cleanly separated into single-purpose modules (`config/`, `tools/`, `agent/`, `evaluation/`, `tests/`).
- **Is it LLM-based, deterministic, or hybrid?**
  - **Currently running behavior:** **100% deterministic.** Although `CampaignAdvisorAgent.__init__()` inspects `GEMINI_API_KEY` and `OPENAI_API_KEY` to set `self.llm_enabled`, and `code/agent/prompts/system_prompt.md` exists as a prompt template, **no live LLM API call is invoked anywhere in `process_request()`**.
  - **Why it still uses an agent structure:** `CampaignAdvisorAgent` implements the *orchestrator + tool-use* pattern—calling discrete data, evidence, metrics, constraint, allocation, creative, A/B, and verification tools in sequence and logging a structured `trace` per case into `scored_agent_traces.jsonl`.

---

## 2. Directory and Component Organization

```text
code/
├── main.py                        # CLI entry point (run_pipeline)
├── requirements.txt               # Documents stdlib-only core + optional packages
├── README.md                      # Setup and single reproduction command
├── config/
│   └── settings.py                # Paths, SQLite map, OUTPUT_COLUMNS contract
├── agent/
│   ├── campaign_agent.py          # CampaignAdvisorAgent & UsageTracker
│   └── prompts/system_prompt.md   # Prompt template for optional LLM mode
├── tools/
│   ├── database.py                # DatasetStore (read-only SQLite + CSV)
│   ├── brief_retriever.py         # BriefRetriever (cached Markdown brief parser)
│   ├── evidence_engine.py         # Temporal cutoff filters (as_of)
│   ├── metrics_engine.py          # Objective & secondary metric calculator
│   ├── constraint_engine.py       # Eligibility, cap, and guardrail validator
│   ├── budget_allocator.py        # Greedy marginal-efficiency allocator
│   ├── creative_analyzer.py       # Copy, peer, video segment & file header inspector
│   ├── ab_test_analyzer.py        # A/B arm summarizer, confounding & test feasibility
│   ├── verifier.py                # Pre-write schema, math & citation checker
│   └── csv_writer.py              # compact_json & UTF-8 LF CSV writer
├── evaluation/
│   ├── main.py                    # Independent 500-case evaluator
│   ├── evaluation.md              # Generated 500 per-case verdicts (500/500 PASS)
│   ├── usage_report.md            # Generated token & cost report ($0.00)
│   └── scored_agent_traces.jsonl  # Generated per-case execution traces (500 lines)
└── tests/
    └── test_pipeline.py           # 7 unittest unit & integration benchmarks
```

---

## 3. High-Level System Architecture Diagram

```mermaid
flowchart TB
    subgraph Inputs["Read-Only Inputs (dataset/)"]
        CSV_IN["marketing_requests.csv (500 rows)"]
        BRIEFS["campaign_briefs/*.md (30 files)"]
        SQL["8 SQLite Databases"]
        MEDIA["media/ (60 .jpg + 28 .mp4)"]
    end

    subgraph Runtime["Single-Process Modular Monolith (code/)"]
        MAIN["main.py :: run_pipeline()"]
        AGENT["agent/campaign_agent.py :: CampaignAdvisorAgent"]
        TOOLS["tools/ :: 10 Specialist Modules"]
        VER["tools/verifier.py :: verify_case_output()"]
        WRITER["tools/csv_writer.py :: write_output_csv()"]
    end

    subgraph Outputs["Generated Artifacts & Audit"]
        CSV_OUT["output.csv (500 rows, UTF-8 LF)"]
        TRACES["evaluation/scored_agent_traces.jsonl"]
        EVAL["evaluation/main.py :: run_evaluation()"]
        REPORTS["evaluation.md + usage_report.md"]
    end

    CSV_IN --> MAIN
    BRIEFS --> TOOLS
    SQL --> TOOLS
    MEDIA --> TOOLS
    MAIN --> AGENT
    AGENT <--> TOOLS
    AGENT --> VER
    VER --> MAIN
    MAIN --> WRITER --> CSV_OUT
    MAIN --> TRACES
    CSV_OUT --> EVAL
    TRACES --> EVAL
    SQL --> EVAL
    BRIEFS --> EVAL
    EVAL --> REPORTS
```

---

## 4. Detailed Component Interaction Diagram

```mermaid
flowchart LR
    M["main.py"] --> DS["DatasetStore (database.py)"]
    M --> BR["BriefRetriever (brief_retriever.py)"]
    M --> CA["CampaignAdvisorAgent (campaign_agent.py)"]

    CA --> DS
    CA --> BR
    CA --> EE["evidence_engine.py"]
    CA --> ME["metrics_engine.py"]
    CA --> BA["budget_allocator.py"]
    BA --> CE["constraint_engine.py"]
    CA --> AB["ab_test_analyzer.py"]
    CA --> CRA["creative_analyzer.py"]
    CA --> VER["verifier.py"]
    M --> CW["csv_writer.py"]
```

---

## 5. Data-Flow Diagram (How Data Moves Between Components)

```mermaid
flowchart TD
    R["1 Request Dict (from marketing_requests.csv)"] --> B["Brief Dict (campaign_briefs)"]
    R --> S["Scope List (case_scopes.sqlite)"]
    S --> D["Deliveries <= as_of (delivery_report.sqlite)"]
    D --> L["Active Limits, Latest Outcome & Secondary Reports, A/B Tests, Video Segments"]
    L --> M["metric_entries List (metrics_engine.py)"]
    M --> A["allocations + unallocated_budget_usd (budget_allocator.py)"]
    L --> AB_OUT["analyzed_abs (ab_test_analyzer.py)"]
    A --> CR_OUT["creative_recommendations (creative_analyzer.py)"]
    AB_OUT --> CR_OUT
    CR_OUT --> PROP["proposed A/B tests (ab_test_analyzer.py)"]
    A --> REC["output_record Dict + trace Dict"]
    M --> REC
    PROP --> REC
    REC --> CHK["validation_errors List (verifier.py)"]
    CHK --> OUT["output.csv + scored_agent_traces.jsonl"]
```

---

## 6. Decision-Making Workflow Diagram

```mermaid
flowchart TD
    START(["process_request(request)"]) --> CUT["Apply as_of cutoff across all tables"]
    CUT --> ELIG{"Scope eligible == 1 and campaign ad?"}
    ELIG -- "No" --> SKIP["Exclude from allocation"]
    ELIG -- "Yes" --> STAT{"Primary confirmed/projected AND Secondary confirmed & passes <= or >= ?"}
    STAT -- "No" --> BLOCK["Block allocation (record reason)"]
    STAT -- "Yes" --> CAP{"Effective cap > 0 and budget_usd > 0?"}
    CAP -- "No" --> BLOCK
    CAP -- "Yes" --> RANK["Sort passing (ad, scope) by objective efficiency"]
    RANK --> ALLOC["Greedy assign min(remaining_budget, scope_cap, ad_cap)"]
    ALLOC --> REM["unallocated_budget_usd = budget_usd - sum(allocations)"]
    REM --> CHECK["verify_case_output() passes?"]
    CHECK -- "Yes" --> DONE(["Return validated record + trace"])
```

---

## 7. Database Access, Validation, and Export Summary

- **Database access:** `DatasetStore` opens all `8` `.sqlite` files once on demand using SQLite's read-only URI mode (`file:<path>?mode=ro`) with `sqlite3.Row` and parameterized `?` queries, caching `ads.sqlite` in memory (`self._ads_cache`).
- **Validation:** Every generated row runs through `verify_case_output()` inline inside `process_request()`, and the entire `500`-row `output.csv` is audited afterward by `evaluation/main.py` plus `tests/test_pipeline.py`.
- **Export:** `csv_writer.py` guarantees compact single-line JSON (`separators=(",", ":")`), UTF-8 encoding, and LF (`\n`) line endings.
