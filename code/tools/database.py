"""Read-only SQLite and CSV retrieval layer with parameterized queries."""

from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from config.settings import DATASET_DIR, MEDIA_DIR, SQLITE_FILES


def _placeholders(items: Iterable[Any]) -> str:
    seq = list(items)
    return ",".join("?" for _ in seq)


class DatasetStore:
    """Cached, read-only SQLite accessor for the marketing dataset."""

    def __init__(self, dataset_dir: Path = DATASET_DIR) -> None:
        self.dataset_dir = Path(dataset_dir)
        self.media_dir = self.dataset_dir / "media" if dataset_dir != DATASET_DIR else MEDIA_DIR
        self._conns: Dict[str, sqlite3.Connection] = {}
        self._ads_cache: Optional[Dict[str, Dict[str, Any]]] = None

    def __enter__(self) -> "DatasetStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """Close all open read-only SQLite connections."""
        for conn in self._conns.values():
            conn.close()
        self._conns.clear()

    def _conn(self, db_name: str) -> sqlite3.Connection:
        if db_name not in self._conns:
            path = (
                self.dataset_dir / f"{db_name}.sqlite"
                if self.dataset_dir != DATASET_DIR
                else SQLITE_FILES[db_name]
            )
            if not path.exists():
                raise FileNotFoundError(f"Missing SQLite database: {path}")
            uri = f"file:{path.resolve().as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True)
            conn.row_factory = sqlite3.Row
            self._conns[db_name] = conn
        return self._conns[db_name]

    def _query(self, db_name: str, sql: str, params: tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
        cur = self._conn(db_name).execute(sql, params)
        return [dict(row) for row in cur.fetchall()]

    @staticmethod
    def load_requests(csv_path: Path) -> List[Dict[str, str]]:
        """Load marketing requests from CSV preserving row order."""
        with open(csv_path, "r", encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def get_scopes_for_case(self, case_id: str) -> List[Dict[str, Any]]:
        """Return all case_scopes rows for a case_id."""
        return self._query(
            "case_scopes",
            "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id,),
        )

    def get_scope_by_id(self, scope_id: str) -> Optional[Dict[str, Any]]:
        """Return a single scope row by scope_id."""
        rows = self._query(
            "case_scopes",
            "SELECT * FROM case_scopes WHERE scope_id = ?",
            (scope_id,),
        )
        return rows[0] if rows else None

    def get_deliveries_for_scopes(self, scope_ids: List[str]) -> List[Dict[str, Any]]:
        """Return all delivery_report rows matching any scope_id."""
        if not scope_ids:
            return []
        ph = _placeholders(scope_ids)
        return self._query(
            "delivery_report",
            f"SELECT * FROM delivery_report WHERE scope_id IN ({ph}) ORDER BY delivery_date, delivery_id",
            tuple(scope_ids),
        )

    def get_deliveries_by_ids(self, delivery_ids: List[str]) -> List[Dict[str, Any]]:
        """Return delivery_report rows for specific delivery_ids."""
        if not delivery_ids:
            return []
        ph = _placeholders(delivery_ids)
        return self._query(
            "delivery_report",
            f"SELECT * FROM delivery_report WHERE delivery_id IN ({ph}) ORDER BY delivery_date, delivery_id",
            tuple(delivery_ids),
        )

    def get_deliveries_for_ads(self, ad_ids: List[str]) -> List[Dict[str, Any]]:
        """Return delivery_report rows for specific ad_ids."""
        if not ad_ids:
            return []
        ph = _placeholders(ad_ids)
        return self._query(
            "delivery_report",
            f"SELECT * FROM delivery_report WHERE ad_id IN ({ph}) ORDER BY delivery_date, delivery_id",
            tuple(ad_ids),
        )

    def _load_all_ads(self) -> Dict[str, Dict[str, Any]]:
        if self._ads_cache is None:
            rows = self._query("ads", "SELECT * FROM ads ORDER BY ad_id")
            self._ads_cache = {r["ad_id"]: r for r in rows}
        return self._ads_cache

    def get_ads_by_ids(self, ad_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        """Return ad catalog metadata keyed by ad_id."""
        all_ads = self._load_all_ads()
        return {aid: all_ads[aid] for aid in ad_ids if aid in all_ads}

    def get_ads_for_campaign(self, campaign_id: str) -> List[Dict[str, Any]]:
        """Return all ads (campaign and peer) linked to campaign_id."""
        all_ads = self._load_all_ads()
        return [ad for ad in all_ads.values() if ad.get("campaign_id") == campaign_id]

    def get_peer_ads_for_campaign(self, campaign_id: str) -> List[Dict[str, Any]]:
        """Return peer ads associated with campaign_id."""
        return [
            ad
            for ad in self.get_ads_for_campaign(campaign_id)
            if ad.get("ad_source") == "peer"
        ]

    def get_ad_limits(self, scope_ids: List[str]) -> List[Dict[str, Any]]:
        """Return all ad_limits rows for the given scope_ids."""
        if not scope_ids:
            return []
        ph = _placeholders(scope_ids)
        return self._query(
            "ad_limits",
            f"SELECT * FROM ad_limits WHERE scope_id IN ({ph}) ORDER BY effective_on, reported_on, limit_id",
            tuple(scope_ids),
        )

    def get_outcome_reports(self, delivery_ids: List[str]) -> List[Dict[str, Any]]:
        """Return outcome_reports rows for the given delivery_ids."""
        if not delivery_ids:
            return []
        ph = _placeholders(delivery_ids)
        return self._query(
            "outcome_reports",
            f"SELECT * FROM outcome_reports WHERE delivery_id IN ({ph}) ORDER BY reported_on, report_id",
            tuple(delivery_ids),
        )

    def get_secondary_reports(self, delivery_ids: List[str]) -> List[Dict[str, Any]]:
        """Return secondary_reports rows for the given delivery_ids."""
        if not delivery_ids:
            return []
        ph = _placeholders(delivery_ids)
        return self._query(
            "secondary_reports",
            f"SELECT * FROM secondary_reports WHERE delivery_id IN ({ph}) ORDER BY reported_on, report_id",
            tuple(delivery_ids),
        )

    def get_ab_tests_for_deliveries(self, delivery_ids: List[str]) -> List[Dict[str, Any]]:
        """Return complete comparison groups for any comparison touching delivery_ids."""
        if not delivery_ids:
            return []
        ph = _placeholders(delivery_ids)
        comp_rows = self._query(
            "ab_tests",
            f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({ph})",
            tuple(delivery_ids),
        )
        comp_ids = [r["comparison_id"] for r in comp_rows]
        if not comp_ids:
            return []
        cph = _placeholders(comp_ids)
        return self._query(
            "ab_tests",
            f"SELECT * FROM ab_tests WHERE comparison_id IN ({cph}) ORDER BY comparison_id, arm_id, delivery_id",
            tuple(comp_ids),
        )

    def get_video_segment_metrics(self, delivery_ids: List[str]) -> List[Dict[str, Any]]:
        """Return video_segment_metrics rows for the given delivery_ids."""
        if not delivery_ids:
            return []
        ph = _placeholders(delivery_ids)
        return self._query(
            "video_segment_metrics",
            f"SELECT * FROM video_segment_metrics WHERE delivery_id IN ({ph}) ORDER BY delivery_id, segment_start_ms, segment_report_id",
            tuple(delivery_ids),
        )

    def resolve_media_paths(self, media_path: Optional[str]) -> List[Path]:
        """Resolve one or newline-separated media_path entries relative to dataset_dir."""
        if not media_path:
            return []
        resolved: List[Path] = []
        for line in str(media_path).splitlines():
            clean = line.strip()
            if not clean:
                continue
            candidate = self.dataset_dir / clean
            if candidate.exists() and candidate.is_file():
                resolved.append(candidate)
        return resolved

    def resolve_media_path(self, media_path: Optional[str]) -> Optional[Path]:
        """Resolve the first existing media_path relative to dataset_dir."""
        paths = self.resolve_media_paths(media_path)
        return paths[0] if paths else None
