"""CLI entry point to run the campaign advisor agent and generate output.csv."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agent.campaign_agent import CampaignAdvisorAgent
from config.settings import (
    DATASET_DIR,
    DEFAULT_OUTPUT_CSV,
    MARKETING_REQUESTS_CSV,
    SCORED_TRACES_JSONL,
)
from tools.brief_retriever import BriefRetriever
from tools.csv_writer import write_output_csv
from tools.database import DatasetStore


def run_pipeline(
    input_csv: Path = MARKETING_REQUESTS_CSV,
    output_csv: Path = DEFAULT_OUTPUT_CSV,
    traces_jsonl: Optional[Path] = SCORED_TRACES_JSONL,
    dataset_dir: Path = DATASET_DIR,
    limit: Optional[int] = None,
) -> dict:
    """Run the campaign advisor agent over input_csv and write output_csv and traces."""
    store = DatasetStore(dataset_dir=dataset_dir)
    brief_retriever = BriefRetriever(briefs_dir=dataset_dir / "campaign_briefs")
    agent = CampaignAdvisorAgent(store=store, brief_retriever=brief_retriever)

    try:
        requests = store.load_requests(input_csv)
        if limit is not None:
            requests = requests[:limit]

        records = []
        traces = []
        total_errors = 0

        for req in requests:
            res = agent.process_request(req)
            records.append(res["record"])
            traces.append(res["trace"])
            if res["validation_errors"]:
                total_errors += 1

        write_output_csv(records, output_csv)

        if traces_jsonl is not None:
            traces_jsonl = Path(traces_jsonl)
            traces_jsonl.parent.mkdir(parents=True, exist_ok=True)
            with open(traces_jsonl, "w", encoding="utf-8", newline="\n") as handle:
                for tr in traces:
                    handle.write(json.dumps(tr, ensure_ascii=False) + "\n")

        usage_summary = agent.usage.summary(total_requests=len(requests))
        return {
            "input_csv": str(input_csv),
            "output_csv": str(output_csv),
            "requests_processed": len(requests),
            "cases_with_validation_errors": total_errors,
            "usage": usage_summary,
        }
    finally:
        store.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the HackerRank Orchestrate campaign advisor agent.")
    parser.add_argument("--input", type=Path, default=MARKETING_REQUESTS_CSV, help="Path to marketing requests CSV.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV, help="Path to write output CSV.")
    parser.add_argument("--traces", type=Path, default=SCORED_TRACES_JSONL, help="Path to write scored agent traces JSONL.")
    parser.add_argument("--dataset-dir", type=Path, default=DATASET_DIR, help="Path to dataset directory.")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of rows to process.")
    args = parser.parse_args()

    summary = run_pipeline(
        input_csv=args.input,
        output_csv=args.output,
        traces_jsonl=args.traces,
        dataset_dir=args.dataset_dir,
        limit=args.limit,
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
