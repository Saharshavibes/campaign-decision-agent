"""Configuration constants and paths for the campaign advisor pipeline."""

from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = CODE_DIR.parent if (CODE_DIR.parent / "dataset").exists() else Path.cwd()
DATASET_DIR = REPO_ROOT / "dataset"

MARKETING_REQUESTS_CSV = DATASET_DIR / "marketing_requests.csv"
SAMPLE_MARKETING_REQUESTS_CSV = DATASET_DIR / "sample_marketing_requests.csv"
SAMPLE_OUTPUT_CSV = DATASET_DIR / "sample_output.csv"
OUTPUT_CSV_TEMPLATE = DATASET_DIR / "output.csv"
DEFAULT_OUTPUT_CSV = REPO_ROOT / "output.csv"

CAMPAIGN_BRIEFS_DIR = DATASET_DIR / "campaign_briefs"
MEDIA_DIR = DATASET_DIR / "media"

SQLITE_FILES = {
    "ab_tests": DATASET_DIR / "ab_tests.sqlite",
    "ad_limits": DATASET_DIR / "ad_limits.sqlite",
    "ads": DATASET_DIR / "ads.sqlite",
    "case_scopes": DATASET_DIR / "case_scopes.sqlite",
    "delivery_report": DATASET_DIR / "delivery_report.sqlite",
    "outcome_reports": DATASET_DIR / "outcome_reports.sqlite",
    "secondary_reports": DATASET_DIR / "secondary_reports.sqlite",
    "video_segment_metrics": DATASET_DIR / "video_segment_metrics.sqlite",
}

OUTPUT_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]

EVALUATION_DIR = CODE_DIR / "evaluation"
EVALUATION_MD = EVALUATION_DIR / "evaluation.md"
USAGE_REPORT_MD = EVALUATION_DIR / "usage_report.md"
SCORED_TRACES_JSONL = EVALUATION_DIR / "scored_agent_traces.jsonl"
