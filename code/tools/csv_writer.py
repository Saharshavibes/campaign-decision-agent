"""Deterministic UTF-8 LF CSV writer for output.csv."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, List

from config.settings import OUTPUT_COLUMNS


def compact_json(value: Any) -> str:
    """Serialize value into compact, single-line UTF-8 JSON."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_output_csv(rows: List[Dict[str, Any]], output_path: Path) -> None:
    """Write rows to output_path using UTF-8 encoding and LF line endings."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=OUTPUT_COLUMNS,
            lineterminator="\n",
            quoting=csv.QUOTE_MINIMAL,
        )
        writer.writeheader()
        for row in rows:
            ordered = {col: row[col] for col in OUTPUT_COLUMNS}
            writer.writerow(ordered)
