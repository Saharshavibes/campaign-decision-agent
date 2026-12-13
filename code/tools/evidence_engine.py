"""Temporal evidence filtering engine respecting each request's as_of cutoff."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple


def _id_num(identifier: Optional[str]) -> int:
    if not identifier:
        return 0
    m = re.search(r"(\d+)$", identifier)
    return int(m.group(1)) if m else 0


def _is_on_or_before(date_str: Optional[str], as_of: str) -> bool:
    if not date_str:
        return True
    return str(date_str).strip() <= as_of


def select_latest_outcome_reports(
    reports: List[Dict[str, Any]],
    as_of: str,
    success_event: Optional[str] = None,
) -> Dict[Tuple[str, str, str], Dict[str, Any]]:
    """Return latest outcome_reports row <= as_of per (delivery_id, stage, event)."""
    latest: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    for row in reports:
        if not _is_on_or_before(row.get("reported_on"), as_of):
            continue
        if success_event and row.get("stage") == "outcome" and row.get("event") != success_event:
            continue
        key = (row["delivery_id"], row.get("stage", ""), row.get("event", ""))
        prev = latest.get(key)
        if prev is None:
            latest[key] = row
        else:
            prev_rank = (prev.get("reported_on") or "", _id_num(prev.get("report_id")))
            cur_rank = (row.get("reported_on") or "", _id_num(row.get("report_id")))
            if cur_rank > prev_rank:
                latest[key] = row
    return latest


def select_latest_secondary_reports(
    reports: List[Dict[str, Any]],
    as_of: str,
    secondary_metric: Optional[str] = None,
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Return latest secondary_reports row <= as_of per (delivery_id, metric)."""
    latest: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in reports:
        if not _is_on_or_before(row.get("reported_on"), as_of):
            continue
        if secondary_metric and row.get("metric") != secondary_metric:
            continue
        key = (row["delivery_id"], row.get("metric", ""))
        prev = latest.get(key)
        if prev is None:
            latest[key] = row
        else:
            prev_rank = (prev.get("reported_on") or "", _id_num(prev.get("report_id")))
            cur_rank = (row.get("reported_on") or "", _id_num(row.get("report_id")))
            if cur_rank > prev_rank:
                latest[key] = row
    return latest


def select_active_ad_limits(
    limits: List[Dict[str, Any]],
    as_of: str,
) -> Dict[Tuple[str, str], Dict[str, Any]]:
    """Return the active ad_limit per (scope_id, ad_id) effective and reported by as_of."""
    active: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in limits:
        if not _is_on_or_before(row.get("reported_on"), as_of):
            continue
        if not _is_on_or_before(row.get("effective_on"), as_of):
            continue
        key = (row["scope_id"], row["ad_id"])
        prev = active.get(key)
        if prev is None:
            active[key] = row
        else:
            prev_rank = (
                prev.get("effective_on") or "",
                prev.get("reported_on") or "",
                _id_num(prev.get("limit_id")),
            )
            cur_rank = (
                row.get("effective_on") or "",
                row.get("reported_on") or "",
                _id_num(row.get("limit_id")),
            )
            if cur_rank > prev_rank:
                active[key] = row
    return active


def filter_deliveries_by_as_of(
    deliveries: List[Dict[str, Any]],
    as_of: str,
) -> List[Dict[str, Any]]:
    """Keep deliveries that started on or before as_of."""
    return [d for d in deliveries if _is_on_or_before(d.get("delivery_date"), as_of)]


def filter_ab_tests_by_as_of(
    ab_rows: List[Dict[str, Any]],
    as_of: str,
) -> Dict[str, List[Dict[str, Any]]]:
    """Group ab_tests rows by comparison_id keeping only comparisons reported <= as_of."""
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in ab_rows:
        if not _is_on_or_before(row.get("reported_on"), as_of):
            continue
        grouped.setdefault(row["comparison_id"], []).append(row)
    return grouped


def filter_video_segments_by_as_of(
    segments: List[Dict[str, Any]],
    as_of: str,
) -> List[Dict[str, Any]]:
    """Keep video segment metrics reported <= as_of."""
    return [s for s in segments if _is_on_or_before(s.get("reported_on"), as_of)]


def determine_report_status(
    value_present: bool,
    settles_on: Optional[str],
    as_of: str,
    window_days: Optional[int] = None,
    delivery_date: Optional[str] = None,
) -> str:
    """Classify a report's maturity at as_of: confirmed, pending, partial_window, or unavailable."""
    if settles_on and str(settles_on).strip() > as_of:
        return "pending"
    if not value_present:
        if settles_on:
            return "pending"
        return "unavailable"
    return "confirmed"
