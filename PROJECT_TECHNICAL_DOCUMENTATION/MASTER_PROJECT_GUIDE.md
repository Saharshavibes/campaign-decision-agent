# Master Project Guide — Campaign Decision Agent (`Are the Campaigns Working?`)

Welcome to the complete reverse-engineered technical documentation for your **HackerRank Orchestrate December 2026** project (`C:/Users/Saharsha/hackerrank-orchestrate-december26`).

Every explanation, formula, module name, function name, database schema, and worked example in this guide was verified directly from your existing Python source code in [code](../code), the read-only archive in [dataset](../dataset), and the generated [output.csv](../output.csv).

---

## Quick Project Snapshot

| Property | Verified State in Repository |
| --- | --- |
| **Challenge** | Are the Campaigns Working? (`30` client campaigns, `500` scored requests) |
| **Architecture Style** | Modular Monolith running a Deterministic Tool-Orchestrated Pipeline |
| **Runtime Dependencies** | Python 3 standard library only (`0` external pip dependencies required) |
| **LLM Usage in Current Run** | `0` external API calls, `0` tokens, `$0.00` cost (`system_prompt.md` + `UsageTracker` ready as optional hooks) |
| **Verification Results** | `37 / 37` sample benchmark alignment (`sample_output.csv`), `7 / 7` automated unit/integration tests pass, `500 / 500` `PASS` in `evaluation/evaluation.md` |

---

## Documentation Index

| # | Document | What You Will Learn |
| --- | --- | --- |
| 01 | [01_Problem_Statement_and_Requirements.md](./01_Problem_Statement_and_Requirements.md) | Business goal, why ad budgeting is hard, 13 input columns, 8 output columns, 3 objectives, and `<=`/`>=` guardrails |
| 02 | [02_Project_Planning_and_Design.md](./02_Project_Planning_and_Design.md) | How requirements became modules, design trade-offs, and real bugs fixed during development |
| 03 | [03_System_Architecture.md](./03_System_Architecture.md) | Architecture classification, component layout, and 4 Mermaid diagrams (system, interaction, data flow, workflow) |
| 04 | [04_Module_by_Module_Explanation.md](./04_Module_by_Module_Explanation.md) | Every Python file, config, prompt, and test file explained with line-by-line code examples |
| 05 | [05_Agent_Execution_Flow.md](./05_Agent_Execution_Flow.md) | Complete 18-stage execution lifecycle from `python code/main.py` to `output.csv` and `scored_agent_traces.jsonl` |
| 06 | [06_Algorithms_and_Decision_Logic.md](./06_Algorithms_and_Decision_Logic.md) | Math formulas, pseudocode, and logic for `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`, caps, A/B tests, and video segments |
| 07 | [07_Real_Case_Walkthroughs.md](./07_Real_Case_Walkthroughs.md) | Step-by-step trace of 3 real requests (`case_71`, `case_59`, `case_54`) from raw SQLite rows to `output.csv` |
| 08 | [08_Database_and_Data_Engineering.md](./08_Database_and_Data_Engineering.md) | All 8 SQLite table schemas, ER diagram, `as_of` cutoff rules, and honest scope of media metadata inspection |
| 09 | [09_Evaluation_and_Testing.md](./09_Evaluation_and_Testing.md) | How `evaluation/main.py` audits `500/500` cases, what `7/7` tests prove, and what hidden grading checks |
| 10 | [10_Technology_Stack.md](./10_Technology_Stack.md) | Complete tech stack table, alternatives, offline capability, and dependency inspection |
| 11 | [11_Limitations_and_Future_Improvements.md](./11_Limitations_and_Future_Improvements.md) | Implemented vs. unimplemented features, 7 real limitations (`case_54`, no pixel vision), and hybrid LLM roadmap |
| 12 | [12_Project_Presentation_and_Interview_QA.md](./12_Project_Presentation_and_Interview_QA.md) | 5-min pitch, 10-min deck outline, 3–5 min live demo script, 40+ technical Q&A, and tough judge questions |

---

## Recommended Study Order (for a 3rd-Year CSE Student)

1. Start with **01** and **03** to understand *what* the system solves and see the big-picture Mermaid diagrams.
2. Read **05** and **07** together to follow one real request (`case_71`) through every function call and SQLite table.
3. Study **04**, **06**, and **08** to understand exact Python implementations, formulas, and database joins.
4. Finish with **09**, **11**, and **12** so you can defend your design, explain its honest limitations, and ace technical Q&A.
