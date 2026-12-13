# 01 · Problem Statement and Requirements

> **Audience:** Written for a third-year BTech Computer Science student learning this project from scratch. Every technical term is explained simply as it appears, and every rule comes directly from [problem_statement.md](../problem_statement.md), [AGENTS.md](../AGENTS.md), [SUBMISSION.md](../SUBMISSION.md), and [output_json.md](../dataset/output_json.md).

---

## 1. Original Problem Statement & Business Problem

The HackerRank Orchestrate December 2026 challenge is titled **"Are the Campaigns Working?"**.

Imagine it is budget review day at a digital marketing agency. The agency manages **30 client campaigns** (brands such as Starbucks, JBL, Samsung, CHAGEE, IKEA, Nike, GitHub, Cursor, Target, Stripe, and 20 others). Each client has:
- Multiple **ad variants** (`ad_id`), such as different videos, still images, or ad text.
- Multiple **placements / scopes** (`scope_id`), meaning combinations of country, region/city, platform (Facebook, Instagram), device, OS, language, and audience.
- A **remaining budget** (`budget_usd`) to spend right now.
- A **primary objective** they want to improve.
- A **secondary guardrail** (a safety limit on a quality metric they refuse to break).

Your software must answer **500 budget-review requests** (`dataset/marketing_requests.csv`) and produce a structured campaign plan for each one in `output.csv`.

---

## 2. Why Marketing Campaign Budget Decisions Are Difficult

At first glance, spending ad money sounds simple: *"pick the ad with the most clicks or lowest cost."* In reality, five traps make naive choices wrong:

1. **Clicks are not confirmed business outcomes:** An ad can earn thousands of clicks while failing to produce paid, fulfilled orders after returns or cancellations.
2. **Cheapest often breaks quality limits:** For example, in `case_01` (Starbucks Boston), video ads produced cheaper first orders (`$6`) than text ads (`$9`), **but** had a `12%` seven-day uninstall rate—breaking the client's `<= 10%` ceiling.
3. **Time-travel / future leakage (`as_of` cutoff):** Every request asks you to decide *as of* a historical date (`as_of`). Reports settled *after* `as_of` cannot be treated as known at decision time, and reports still `pending` at `as_of` cannot justify spending money today.
4. **Layered caps and eligibility:** Even a winning ad might be restricted to an ineligible market (`eligible = 0`), a closed slot (`max_spend_usd = 0`), or a per-ad operations cap (`ad_limits.sqlite`) smaller than the remaining budget.
5. **Confounded A/B tests:** If an old experiment changed *two things at once* (for example, changing both drink flavor and cup count in CHAGEE `ab-test_32`), you cannot tell which change caused the lift without running an isolated single-variable follow-up test.

---

## 3. Inputs Provided by the Challenge

All official challenge inputs live read-only inside `dataset/`:

| Input | Count / Contents | Purpose |
| --- | --- | --- |
| `dataset/marketing_requests.csv` | `500` rows, `13` columns | The scored budget-review requests |
| `dataset/sample_marketing_requests.csv` | `37` rows, `13` columns | Development sample requests |
| `dataset/sample_output.csv` | `37` worked plans, `8` columns | Official reference outputs for the `37` samples |
| `dataset/output.csv` | `0` data rows, `8` columns | Blank header template |
| `dataset/output_json.md` | Specification | Field-by-field JSON rules and examples |
| `dataset/campaign_briefs/*.md` | `30` Markdown files | Client goals, qualifying outcomes, total budget, testing allowance, deadlines |
| `dataset/*.sqlite` | `8` SQLite databases | Scopes, deliveries, ads, limits, outcome reports, secondary reports, A/B tests, video segments |
| `dataset/media/` | `88` files (`60` `.jpg`, `28` `.mp4`) | Local creative assets across `39` brand folders |

### Input columns in `marketing_requests.csv`
1. `case_id` — unique request ID (e.g., `case_71`).
2. `campaign_id` — links to one of the `30` briefs (e.g., `campaign_25` → `jbl.md`).
3. `question` — natural-language client prompt with nuances, pricing/deadline terms, or test instructions.
4. `as_of` — strict reporting cutoff date (`YYYY-MM-DD`).
5. `decision_deadline` — client's deadline for the rollout decision.
6. `budget_usd` — total US dollars available to allocate in this request.
7. `objective` — one of `cost_per_outcome`, `net_value`, or `max_confirmed_outcomes`.
8. `success_event` — exact event name in `outcome_reports.sqlite` that counts as a qualifying outcome.
9. `outcome_value_usd` — dollar value per outcome (populated on `36` of `52` `net_value` cases; others embed terms in `question` or `ad_limits.reason`).
10. `incentive_cost_usd` — per-outcome offer/credit cost subtracted in `10` `net_value` requests.
11. `secondary_metric` — exact metric name in `secondary_reports.sqlite`.
12. `secondary_operator` — `<=` (ceiling) or `>=` (floor).
13. `secondary_limit_pct` — percentage limit (e.g., `10` for `10%`).

---

## 4. Expected Outputs & Formatting Contract

The solution must generate `output.csv` at the repository root with **exactly 500 data rows** matching the `case_id` order of `marketing_requests.csv`, using **UTF-8** encoding and **LF (`\n`)** line endings (never Windows `CRLF`).

| Column | Required contents |
| --- | --- |
| `case_id` | Exact request ID from `marketing_requests.csv` |
| `allocations_json` | Compact single-line JSON array of `{"ad_variant_id","scope":{"scope_id"},"allocation_usd"}` |
| `unallocated_budget_usd` | `budget_usd - sum(allocation_usd)` (proposed test fees are NOT subtracted here) |
| `decision_metrics_json` | JSON array of primary and secondary metrics per `(ad_variant_id, scope_id)` |
| `creative_recommendations_json` | JSON array of creative edits/ideas (`element`, `proposed_change`, `reference`, `source_id`) |
| `comparisons_json` | JSON array of `analyzed` A/B tests and `proposed` follow-up A/B designs |
| `evidence_refs_json` | JSON array of `{"source_id","detail"}` citations backing every claim |
| `rationale` | Short explanation tying allocations, limits, and budget together |

**JSON rules (`dataset/output_json.md`):**
- Every `*_json` cell is a compact single-line JSON array of objects (`[]` when empty).
- Use JSON `null` when a value is pending or unavailable; use numeric `0` only when a measured value is confirmed to be zero.
- Never hand-edit or manually patch `output.csv`.

---

## 5. Optimization Objectives & Secondary Guardrails

Across the `500` scored requests in `dataset/marketing_requests.csv`:

### Three Primary Optimization Objectives
1. **`cost_per_outcome` (`418` cases)** — **Minimize** cost per qualifying outcome:
   $$\text{Cost per outcome} = \frac{\text{Total historical spend (USD)}}{\text{Confirmed qualifying outcomes}}$$
   *Practical example:* If `ad_201` spent `$685.71` for `69` retained orders, its cost per outcome is `$9.94`, beating `ad_200` at `$13.45`.
2. **`net_value` (`52` cases)** — **Maximize** net profit/contribution in USD:
   $$\text{Net value} = (\text{Qualifying outcomes} \times (\text{Value per outcome} - \text{Incentive cost})) - \text{Spend}$$
   *Practical example:* In `case_59`, `ad_101` projects `21` orders at `$9.20 - $0.55 = $8.65` net contribution on a `$135` booking, giving `$46.65` net value.
3. **`max_confirmed_outcomes` (`30` cases)** — **Maximize** the number of confirmed qualifying outcomes delivered within budget and limits.

### Secondary Guardrails (`<=` and `>=`)
- **`<=` ceilings (`490` cases):** Bad-event rates must stay **at or below** the limit (e.g., `seven_day_uninstall_rate <= 10%`, `paid_pickup_cancellation_rate <= 8%`).
- **`>=` floors (`10` cases):** Good-event rates must stay **at or above** the limit (e.g., `ai_factory_guide_delivery_success_rate >= 92%`, `first_attempt_assigned_test_link_share >= 94%`).
- **Exact boundary equality:** Hitting the limit exactly (e.g., `10.0% <= 10.0%` or `92.0% >= 92.0%`) **passes**.
- **Separate dual guardrails:** Some requests (like `case_429` and `case_382`) add a second safety check inside `question` (`"Require zero live-mode misroutes"`), which must pass independently alongside the CSV's `secondary_metric`.

---

## 6. Business Rules, Evaluation, and Submission Rules

- **Eligibility & Caps:** Only scopes with `eligible == 1` and positive caps (`case_scopes.max_spend_usd > 0`, active `ad_limits.max_spend_usd > 0`, `remaining_capacity != 0`) may receive funds.
- **Unallocated Budget:** Any budget that cannot be backed by eligible, settled, guardrail-passing options must remain in `unallocated_budget_usd`.
- **Evaluator (`evaluation/evaluation.md` & `evaluation/usage_report.md`):** You must build an independent evaluator verifying **Evidence**, **Reasoning**, and **Decision** for all `500` cases, plus report model calls, tokens, and estimated costs.
- **Three Submission Deliverables (`SUBMISSION.md`):** `output.csv`, `code.zip` (solution + evaluator + reports + scored traces, excluding `dataset/` and secrets), and `chat_transcript.zip` (`log.txt` + `agent-trace.zip`).
