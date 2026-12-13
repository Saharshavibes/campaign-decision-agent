"""Retriever and parser for Markdown campaign briefs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

from config.settings import CAMPAIGN_BRIEFS_DIR


class BriefRetriever:
    """Loads and caches campaign briefs keyed by campaign_id."""

    def __init__(self, briefs_dir: Path = CAMPAIGN_BRIEFS_DIR) -> None:
        self.briefs_dir = Path(briefs_dir)
        self._cache: Optional[Dict[str, Dict[str, Any]]] = None

    def _load_all(self) -> Dict[str, Dict[str, Any]]:
        if self._cache is not None:
            return self._cache
        briefs: Dict[str, Dict[str, Any]] = {}
        for md_path in sorted(self.briefs_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8")
            parsed = self._parse_brief(text, md_path)
            cid = parsed.get("campaign_id")
            if cid:
                briefs[cid] = parsed
        self._cache = briefs
        return self._cache

    @staticmethod
    def _parse_brief(text: str, path: Path) -> Dict[str, Any]:
        title_match = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
        cid_match = re.search(r"\*\*Campaign ID\*\*\s+`([^`]+)`", text)
        primary_match = re.search(r"\*\*Primary metric\*\*\s+(.+)", text)
        outcome_match = re.search(r"\*\*Qualifying outcome\*\*\s+(.+)", text)
        budget_match = re.search(r"\*\*Total budget\*\*\s+USD\s+([0-9.,]+)", text)
        testing_match = re.search(r"\*\*Testing allowance\*\*\s+(?:Up to\s+)?USD\s+([0-9.,]+)", text)
        deadline_match = re.search(r"\*\*Decision deadline\*\*\s+(.+)", text)

        def _num(m: Optional[re.Match[str]]) -> Optional[float]:
            if not m:
                return None
            return float(m.group(1).replace(",", "").rstrip("."))

        return {
            "campaign_id": cid_match.group(1).strip() if cid_match else None,
            "file_name": path.name,
            "source_id": path.stem,
            "title": title_match.group(1).strip() if title_match else path.stem,
            "primary_metric_desc": primary_match.group(1).strip() if primary_match else "",
            "qualifying_outcome_desc": outcome_match.group(1).strip() if outcome_match else "",
            "total_budget_usd": _num(budget_match),
            "testing_allowance_usd": _num(testing_match),
            "decision_deadline_desc": deadline_match.group(1).strip() if deadline_match else "",
            "raw_text": text,
        }

    def get_brief(self, campaign_id: str) -> Optional[Dict[str, Any]]:
        """Return parsed brief metadata for campaign_id, or None if missing."""
        return self._load_all().get(campaign_id)
