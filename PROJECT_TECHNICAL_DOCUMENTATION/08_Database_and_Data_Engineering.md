# 08 · Database and Data Engineering

All structured evidence lives in **8 read-only SQLite databases** under `dataset/`, paired with `30` Markdown briefs and `88` local media files.

---

## 1. Complete SQLite Schema Inventory

| Database File | Table Name | Rows | Columns (Verified via `PRAGMA table_info`) | Primary / Join Keys |
| --- | --- | --- | --- | --- |
| `case_scopes.sqlite` | `case_scopes` | 1,239 | `scope_id` (TEXT), `case_id` (TEXT), `country` (TEXT), `region` (TEXT), `audience` (TEXT), `platform` (TEXT), `channel` (TEXT), `device` (TEXT), `os` (TEXT), `language` (TEXT), `age_band` (TEXT), `eligible` (INTEGER), `max_spend_usd` (REAL) | PK: `scope_id`; FK: `case_id` (`NULL` for `45` peer scopes) |
| `delivery_report.sqlite` | `delivery_report` | 2,155 | `delivery_id` (TEXT), `scope_id` (TEXT), `delivery_date` (TEXT), `impressions` (INTEGER), `clicks` (INTEGER), `interactions` (INTEGER), `video_starts` (INTEGER), `spend_usd` (REAL), `ad_id` (TEXT) | PK: `delivery_id`; FKs: `scope_id`, `ad_id` |
| `ads.sqlite` | `ads` | 221 | `ad_id` (TEXT), `campaign_id` (TEXT), `ad_copy` (TEXT), `cta` (TEXT), `media_path` (TEXT), `ad_source` (TEXT), `brand` (TEXT) | PK: `ad_id`; FK: `campaign_id` (`207` campaign, `14` peer) |
| `ad_limits.sqlite` | `ad_limits` | 792 | `limit_id` (TEXT), `scope_id` (TEXT), `ad_id` (TEXT), `max_spend_usd` (REAL), `remaining_capacity` (INTEGER), `effective_on` (TEXT), `reported_on` (TEXT), `reason` (TEXT) | PK: `limit_id`; FKs: `(scope_id, ad_id)` |
| `outcome_reports.sqlite` | `outcome_reports` | 4,571 | `report_id` (TEXT), `delivery_id` (TEXT), `event` (TEXT), `stage` (TEXT), `count` (INTEGER), `reported_on` (TEXT), `settles_on` (TEXT), `measurement_definition` (TEXT) | PK: `report_id`; FK: `delivery_id` (`stage`: `funnel`/`outcome`) |
| `secondary_reports.sqlite` | `secondary_reports` | 2,193 | `report_id` (TEXT), `delivery_id` (TEXT), `metric` (TEXT), `numerator` (INTEGER), `denominator` (INTEGER), `window_days` (INTEGER), `reported_on` (TEXT), `settles_on` (TEXT) | PK: `report_id`; FK: `delivery_id` |
| `ab_tests.sqlite` | `ab_tests` | 210 | `comparison_id` (TEXT), `arm_id` (TEXT), `delivery_id` (TEXT), `assignment_method` (TEXT), `changed_element` (TEXT), `held_fixed` (TEXT), `reported_on` (TEXT) | `98` comparisons; FK: `delivery_id` |
| `video_segment_metrics.sqlite` | `video_segment_metrics` | 594 | `segment_report_id` (TEXT), `delivery_id` (TEXT), `segment_start_ms` (INTEGER), `segment_end_ms` (INTEGER), `playbacks_at_start` (INTEGER), `playbacks_at_end` (INTEGER), `cta_clicks` (INTEGER), `reported_on` (TEXT) | PK: `segment_report_id`; FK: `delivery_id` |

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    MARKETING_REQUESTS ||--o{ CASE_SCOPES : "case_id"
    MARKETING_REQUESTS }o--|| CAMPAIGN_BRIEFS : "campaign_id"
    CASE_SCOPES ||--o{ DELIVERY_REPORT : "scope_id"
    ADS ||--o{ DELIVERY_REPORT : "ad_id"
    CASE_SCOPES ||--o{ AD_LIMITS : "scope_id"
    ADS ||--o{ AD_LIMITS : "ad_id"
    DELIVERY_REPORT ||--o{ OUTCOME_REPORTS : "delivery_id"
    DELIVERY_REPORT ||--o{ SECONDARY_REPORTS : "delivery_id"
    DELIVERY_REPORT ||--o{ AB_TESTS : "delivery_id"
    DELIVERY_REPORT ||--o{ VIDEO_SEGMENT_METRICS : "delivery_id"
```

---

## 3. How Queries Are Constructed (`tools/database.py`)

- **Read-only URI mode:** Every database opens via `sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)`, making accidental writes to `dataset/` impossible at the SQLite driver level.
- **Connection reuse:** `DatasetStore._conns` keeps one open handle per database across all `500` requests, closed cleanly in `finally: store.close()`.
- **SQL injection safety:** Every query uses `?` placeholders (`_placeholders(items)` generates `"?,?,..."` and passes `tuple(items)`).
- **Important multi-delivery join:** A `(scope_id, ad_id)` pair can have multiple `delivery_id`s (`10` pairs in the dataset), and an `ab_test` can link a delivery from another scope (`get_ab_tests_for_deliveries()` fetches the full `comparison_id`, and `campaign_agent.py` loads any missing arm deliveries via `get_deliveries_by_ids()`).

---

## 4. Temporal Cutoffs Across Databases (`evidence_engine.py`)

| Table | Date Column(s) Checked | Rule Applied |
| --- | --- | --- |
| `delivery_report` | `delivery_date` | Keep `delivery_date <= as_of` |
| `outcome_reports` | `reported_on`, `settles_on` | Keep `reported_on <= as_of`; pick latest `(reported_on, report_id)`; if `settles_on > as_of` or `count is None` → `"pending"` |
| `secondary_reports` | `reported_on`, `settles_on` | Keep `reported_on <= as_of`; pick latest `(reported_on, report_id)`; if `settles_on > as_of` or `numerator is None` → `"pending"` |
| `ad_limits` | `reported_on`, `effective_on` | Keep `reported_on <= as_of` AND `effective_on <= as_of`; pick latest `(effective_on, reported_on, limit_id)` |
| `ab_tests` | `reported_on` | Keep `reported_on <= as_of` |
| `video_segment_metrics` | `reported_on` | Keep `reported_on <= as_of` |

---

## 5. How the 88 Local Creative Media Files Are Handled

Under `dataset/media/`, there are **88 files** (`60` `.jpg` images and `28` `.mp4` videos) across `39` brand directories (`30` client brands + `10` peer brands).

**Exact facts from `code/tools/creative_analyzer.py` and `code/tools/database.py`:**
1. `DatasetStore.resolve_media_paths()` splits `ads.media_path` on newlines (handling multi-image carousel ads like CHAGEE `ad_106`) and confirms each file exists on disk.
2. `inspect_media_metadata()` runs on resolved paths:
   - For `.jpg` files, `inspect_jpeg_dimensions()` reads binary JPEG `SOF0`/`SOF1`/`SOF2` markers via `struct.unpack(">HH", ...)` to verify `width`, `height`, and byte size.
   - For `.mp4` files, `inspect_mp4_header()` reads the first `32` bytes to verify the `ftyp` MP4 container header and byte size.
3. **Honest statement on pixel/video analysis:** The existing implementation **does NOT decode or analyze image pixels or video frames** (no Pillow, OpenCV, `ffmpeg`, or vision LLM API call is invoked). Creative recommendations rely exclusively on file header verification, `ads.sqlite` (`ad_copy`, `cta`, `ad_source`), `ab_tests.sqlite`, and `video_segment_metrics.sqlite` (`segment_start_ms`, `segment_end_ms`, `playbacks_at_start`, `cta_clicks`).
