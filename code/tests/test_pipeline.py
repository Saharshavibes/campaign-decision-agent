"""Automated unit and integration tests for the campaign advisor pipeline."""

from __future__ import annotations

import csv
import json
import sys
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent.campaign_agent import CampaignAdvisorAgent
from config.settings import (
    DEFAULT_OUTPUT_CSV,
    MARKETING_REQUESTS_CSV,
    OUTPUT_COLUMNS,
    SAMPLE_MARKETING_REQUESTS_CSV,
    SAMPLE_OUTPUT_CSV,
)
from tools.ab_test_analyzer import (
    analyze_completed_comparisons,
    extract_test_specs_from_text,
)
from tools.brief_retriever import BriefRetriever
from tools.budget_allocator import allocate_budget
from tools.database import DatasetStore
from tools.evidence_engine import (
    determine_report_status,
    select_active_ad_limits,
    select_latest_outcome_reports,
    select_latest_secondary_reports,
)
from tools.metrics_engine import evaluate_secondary_operator


class TestDeterministicEngines(unittest.TestCase):
    def test_temporal_report_selection_respects_as_of(self) -> None:
        reports = [
            {"report_id": "r1", "delivery_id": "d1", "stage": "outcome", "event": "ev", "count": 100, "reported_on": "2026-08-20"},
            {"report_id": "r2", "delivery_id": "d1", "stage": "outcome", "event": "ev", "count": 70, "reported_on": "2026-08-28"},
        ]
        at_25 = select_latest_outcome_reports(reports, "2026-08-25")
        self.assertEqual(at_25[("d1", "outcome", "ev")]["count"], 100)
        at_28 = select_latest_outcome_reports(reports, "2026-08-28")
        self.assertEqual(at_28[("d1", "outcome", "ev")]["count"], 70)

    def test_unsettled_status_and_active_ad_limits(self) -> None:
        self.assertEqual(determine_report_status(False, "2026-06-08", "2026-06-05"), "pending")
        self.assertEqual(determine_report_status(False, None, "2026-06-05"), "unavailable")
        self.assertEqual(determine_report_status(True, None, "2026-06-05"), "confirmed")

        limits = [
            {"limit_id": "l1", "scope_id": "s1", "ad_id": "a1", "max_spend_usd": 100.0, "effective_on": "2026-07-09", "reported_on": "2026-07-09"},
            {"limit_id": "l2", "scope_id": "s1", "ad_id": "a1", "max_spend_usd": 150.0, "effective_on": "2026-07-19", "reported_on": "2026-07-15"},
        ]
        active = select_active_ad_limits(limits, "2026-07-16")
        self.assertEqual(active[("s1", "a1")]["limit_id"], "l1")

    def test_secondary_operators_and_exact_boundary(self) -> None:
        self.assertTrue(evaluate_secondary_operator(10.0, "<=", 10.0, "confirmed"))
        self.assertFalse(evaluate_secondary_operator(10.01, "<=", 10.0, "confirmed"))
        self.assertTrue(evaluate_secondary_operator(92.0, ">=", 92.0, "confirmed"))
        self.assertFalse(evaluate_secondary_operator(91.99, ">=", 92.0, "confirmed"))
        self.assertIsNone(evaluate_secondary_operator(None, "<=", 10.0, "pending"))

    def test_budget_allocator_caps_and_overflow_prevention(self) -> None:
        req = {"budget_usd": "100", "objective": "cost_per_outcome"}
        entries = [
            {
                "ad_variant_id": "ad_1",
                "scope": {"scope_id": "s1"},
                "scope_meta": {"scope_id": "s1", "eligible": 1, "max_spend_usd": 70.0},
                "active_limit": {"limit_id": "l1", "max_spend_usd": 30.0, "remaining_capacity": None},
                "primary": {"name": "cost_per_outcome", "value": 2.0, "unit": "USD", "status": "confirmed"},
                "secondary": {"name": "r", "value": 3.0, "unit": "percent", "status": "confirmed", "operator": "<=", "limit": 10.0, "meets_limit": True},
                "qualifying_outcomes": 10,
                "spend_usd": 20.0,
            },
            {
                "ad_variant_id": "ad_2",
                "scope": {"scope_id": "s1"},
                "scope_meta": {"scope_id": "s1", "eligible": 1, "max_spend_usd": 70.0},
                "active_limit": None,
                "primary": {"name": "cost_per_outcome", "value": 4.0, "unit": "USD", "status": "confirmed"},
                "secondary": {"name": "r", "value": 4.0, "unit": "percent", "status": "confirmed", "operator": "<=", "limit": 10.0, "meets_limit": True},
                "qualifying_outcomes": 10,
                "spend_usd": 40.0,
            },
        ]
        res = allocate_budget(req, entries)
        self.assertEqual(res["allocated_total_usd"], 70.0)
        self.assertEqual(res["unallocated_budget_usd"], 30)
        self.assertEqual(len(res["allocations"]), 2)

    def test_confounded_ab_detection_and_deadline_math(self) -> None:
        ab_grouped = {
            "ab-test_x": [
                {
                    "comparison_id": "ab-test_x",
                    "arm_id": "arm_01",
                    "delivery_id": "d1",
                    "changed_element": "The product image changed in both cup composition and featured flavor.",
                    "held_fixed": "Both arms shared audience, placement, and total arm spend.",
                }
            ]
        }
        req = {
            "as_of": "2026-07-12",
            "success_event": "ev",
            "secondary_metric": "sec",
            "secondary_operator": "<=",
            "secondary_limit_pct": "8",
            "objective": "cost_per_outcome",
        }
        out = analyze_completed_comparisons(ab_grouped, req, {"d1": {"spend_usd": 36.0, "ad_id": "ad_1"}}, {}, {})
        self.assertTrue(out[0]["confounded"])

        specs = extract_test_specs_from_text(
            "Check whether both arms can report by December 13.",
            [{"reason": "London talent clearance begins 2026-12-11. Media is $23 per arm with no setup charge. The slot takes 19 unique eligible people per arm, with 24 available per arm and room to assign 21 per arm each day. Allow two days after delivery for the claims review."}],
            "2026-12-09",
        )
        self.assertEqual(specs["estimated_cost_usd"], 46.0)
        self.assertFalse(specs["fits_deadline"])


class TestIntegrationBenchmarks(unittest.TestCase):
    def test_sample_benchmark_exact_alignment(self) -> None:
        store = DatasetStore()
        briefs = BriefRetriever()
        agent = CampaignAdvisorAgent(store, briefs)
        try:
            sample_reqs = store.load_requests(SAMPLE_MARKETING_REQUESTS_CSV)
            with open(SAMPLE_OUTPUT_CSV, "r", encoding="utf-8", newline="") as f:
                gold = {r["case_id"]: r for r in csv.DictReader(f)}

            for req in sample_reqs:
                res = agent.process_request(req)
                self.assertEqual(res["validation_errors"], [], msg=f"Validation errors on {req['case_id']}")
                rec = res["record"]
                g = gold[req["case_id"]]
                self.assertEqual(
                    sorted((x["ad_variant_id"], x["scope"]["scope_id"], float(x["allocation_usd"])) for x in json.loads(rec["allocations_json"])),
                    sorted((x["ad_variant_id"], x["scope"]["scope_id"], float(x["allocation_usd"])) for x in json.loads(g["allocations_json"])),
                    msg=f"Allocation mismatch on {req['case_id']}",
                )
                self.assertAlmostEqual(
                    float(rec["unallocated_budget_usd"]),
                    float(g["unallocated_budget_usd"]),
                    places=4,
                    msg=f"Unallocated mismatch on {req['case_id']}",
                )
        finally:
            store.close()

    def test_root_output_csv_contract(self) -> None:
        self.assertTrue(DEFAULT_OUTPUT_CSV.exists(), "output.csv must exist at repository root")
        raw = DEFAULT_OUTPUT_CSV.read_bytes()
        self.assertNotIn(b"\r\n", raw, "output.csv must use LF line endings")
        raw.decode("utf-8")

        with open(MARKETING_REQUESTS_CSV, "r", encoding="utf-8", newline="") as f:
            expected_ids = [r["case_id"] for r in csv.DictReader(f)]
        with open(DEFAULT_OUTPUT_CSV, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, OUTPUT_COLUMNS)
            out_rows = list(reader)

        self.assertEqual(len(out_rows), 500)
        self.assertEqual([r["case_id"] for r in out_rows], expected_ids)
        for row in out_rows:
            for col in (
                "allocations_json",
                "decision_metrics_json",
                "creative_recommendations_json",
                "comparisons_json",
                "evidence_refs_json",
            ):
                self.assertNotIn("\n", row[col])
                parsed = json.loads(row[col])
                self.assertIsInstance(parsed, list)


if __name__ == "__main__":
    unittest.main()
