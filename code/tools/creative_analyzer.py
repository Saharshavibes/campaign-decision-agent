"""Creative and media inspection analyzer for copy, images, videos, and peer benchmarks."""

from __future__ import annotations

import os
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional


def format_ms_range(start_ms: int, end_ms: int) -> str:
    """Format millisecond range as MM:SS-MM:SS with sub-second precision if needed."""
    def _fmt(ms: int) -> str:
        total_sec = ms / 1000.0
        mins = int(total_sec // 60)
        secs = total_sec - mins * 60
        if abs(secs - round(secs)) < 1e-6:
            return f"{mins:02d}:{int(round(secs)):02d}"
        return f"{mins:02d}:{secs:04.1f}"

    return f"{_fmt(start_ms)}–{_fmt(end_ms)}"


def inspect_jpeg_dimensions(path: Path) -> Optional[Dict[str, Any]]:
    """Read JPEG width and height directly from file headers without external dependencies."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 4 or data[0:2] != b"\xff\xd8":
        return {"format": path.suffix.lower().lstrip("."), "bytes": len(data)}
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return {
                "format": "jpeg",
                "width": width,
                "height": height,
                "bytes": len(data),
            }
        if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if seg_len < 2:
            break
        i += 2 + seg_len
    return {"format": "jpeg", "bytes": len(data)}


def inspect_mp4_header(path: Path) -> Optional[Dict[str, Any]]:
    """Verify MP4 container signature and size locally."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as handle:
            head = handle.read(32)
        is_mp4 = b"ftyp" in head
        return {"format": "mp4", "valid_container": is_mp4, "bytes": size}
    except OSError:
        return None


def inspect_media_metadata(media_paths: List[Path]) -> List[Dict[str, Any]]:
    """Inspect local creative media files and return verifiable file metadata."""
    items: List[Dict[str, Any]] = []
    for p in media_paths:
        ext = p.suffix.lower()
        info: Dict[str, Any] = {"file": p.name, "path": str(p)}
        if ext in (".jpg", ".jpeg"):
            meta = inspect_jpeg_dimensions(p)
            if meta:
                info.update(meta)
        elif ext == ".mp4":
            meta = inspect_mp4_header(p)
            if meta:
                info.update(meta)
        else:
            info["bytes"] = p.stat().st_size if p.exists() else 0
        items.append(info)
    return items


def analyze_video_segments(
    video_segments: List[Dict[str, Any]],
    deliveries_by_id: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Compute segment CTA rate per 100 playbacks and find higher-performing later segments."""
    by_delivery: Dict[str, List[Dict[str, Any]]] = {}
    for seg in video_segments:
        pstart = int(seg.get("playbacks_at_start") or 0)
        cta = int(seg.get("cta_clicks") or 0)
        cta_rate = round((cta / pstart) * 100.0, 2) if pstart > 0 else 0.0
        enriched = dict(seg)
        enriched["cta_per_100_playbacks"] = cta_rate
        enriched["time_range"] = format_ms_range(
            int(seg["segment_start_ms"]), int(seg["segment_end_ms"])
        )
        by_delivery.setdefault(seg["delivery_id"], []).append(enriched)

    findings: List[Dict[str, Any]] = []
    for did, segs in by_delivery.items():
        segs.sort(key=lambda s: int(s["segment_start_ms"]))
        opening = segs[0]
        best_later = None
        for s in segs[1:]:
            if best_later is None or s["cta_per_100_playbacks"] > best_later["cta_per_100_playbacks"]:
                best_later = s
        ad_id = deliveries_by_id.get(did, {}).get("ad_id")
        if best_later and best_later["cta_per_100_playbacks"] > opening["cta_per_100_playbacks"]:
            findings.append(
                {
                    "delivery_id": did,
                    "ad_id": ad_id,
                    "opening": opening,
                    "stronger_later_segment": best_later,
                }
            )
    return findings


def _question_requests_creative_or_test(question: str) -> Dict[str, bool]:
    """Detect explicit requests for video edits, copy/creative tests, or peer inspiration."""
    q = question or ""
    asks_video_edit = bool(
        re.search(
            r"\b(?:opening-shot\s+test|opening\s+edit|opening\s+shot|timestamp|cta\s+clicks\s+per\s+100\s+playbacks|"
            r"earlier\s+prompt|put\s+the\s+.*\s+earlier|earlier\s+in\s+the\s+.*\s+cut|actual\s+footage)\b",
            q,
            re.I,
        )
    )
    asks_copy_or_test = bool(
        re.search(
            r"\b(?:propose\b|follow-up\b|controlled\s+test\b|two-arm\b|sketch\s+the\b|draft\s+a\b|"
            r"write\s+a\s+testable\b|reserve\s+an\s+experiment\b|borrow\s+that\s+angle\b|"
            r"qualifying\s+review\s+result\s+that\s+would\s+justify\s+switching|"
            r"test\s+of\s+the\s+sentence\b|approved\s+delivery-message\s+test\b|"
            r"opening\s+test\b|price\s+the\s+.*(?:test|experiment))\b",
            q,
            re.I,
        )
    )
    asks_peer = bool(re.search(r"\b(?:peer|borrow\s+that\s+angle|read\s+the\s+actual\s+peer)\b", q, re.I))
    return {
        "asks_video_edit": asks_video_edit,
        "asks_copy_or_test": asks_copy_or_test,
        "asks_peer": asks_peer,
    }


def detect_creative_opportunities(
    request: Dict[str, str],
    ads_by_id: Dict[str, Dict[str, Any]],
    peer_ads: List[Dict[str, Any]],
    deliveries_by_id: Dict[str, Dict[str, Any]],
    video_segments: List[Dict[str, Any]],
    ab_analyses: List[Dict[str, Any]],
    allocations: List[Dict[str, Any]],
    media_resolver: Any,
) -> Dict[str, Any]:
    """Generate evidence-backed creative recommendations when supported by data or requested."""
    q = request.get("question") or ""
    flags = _question_requests_creative_or_test(q)
    recs: List[Dict[str, Any]] = []
    notes: List[str] = []
    media_inspected: List[Dict[str, Any]] = []

    # Inspect media files for campaign and peer ads
    for ad in list(ads_by_id.values()) + list(peer_ads):
        paths = media_resolver(ad.get("media_path"))
        if paths:
            media_inspected.extend(inspect_media_metadata(paths))

    allocated_ad_ids = {a["ad_variant_id"] for a in allocations}

    # 1. Video segment opportunities (only when asked, choosing strongest single candidate)
    vid_findings = analyze_video_segments(video_segments, deliveries_by_id)
    if flags["asks_video_edit"] and vid_findings:
        # Prefer allocated ads, then largest CTA rate lift
        vid_findings.sort(
            key=lambda vf: (
                0 if vf.get("ad_id") in allocated_ad_ids else 1,
                -(
                    vf["stronger_later_segment"]["cta_per_100_playbacks"]
                    - vf["opening"]["cta_per_100_playbacks"]
                ),
            )
        )
        vf = vid_findings[0]
        ad_id = vf.get("ad_id")
        later = vf["stronger_later_segment"]
        opening = vf["opening"]
        recs.append(
            {
                "ad_variant_id": ad_id,
                "element": "video opening",
                "reference": later["time_range"],
                "proposed_change": (
                    f"Test opening with the {later['time_range']} segment currently shown later in the video."
                ),
                "reason": (
                    f"Segment {later['time_range']} recorded {later['cta_clicks']} CTA clicks across "
                    f"{later['playbacks_at_start']} starts ({later['cta_per_100_playbacks']} per 100), "
                    f"higher than {opening['time_range']} ({opening['cta_per_100_playbacks']} per 100)."
                ),
                "source_id": later["segment_report_id"],
            }
        )

    # 2. Confounded A/B test creative isolation recommendations
    for ab in ab_analyses:
        if ab.get("confounded"):
            varied = ab.get("varied", [])
            target_ad = allocations[0]["ad_variant_id"] if allocations else None
            if not target_ad and ab.get("arm_ads"):
                target_ad = ab["arm_ads"][-1]
            recs.append(
                {
                    "ad_variant_id": target_ad,
                    "element": ", ".join(varied) if varied else "creative variable",
                    "proposed_change": (
                        f"Run a single-variable creative edit isolating one element from ({', '.join(varied)}) while holding copy, audience, and placement fixed."
                    ),
                    "reference": f"Completed comparison {ab['comparison_id']} varied multiple elements simultaneously.",
                    "reason": f"Isolating one factor resolves the confounding in {ab['comparison_id']}.",
                    "source_id": ab["comparison_id"],
                }
            )

    # 3. Copy/verification or creative test prompts explicitly requested
    if not recs and (flags["asks_copy_or_test"] or flags["asks_peer"] or flags["asks_video_edit"]):
        target_ad = allocations[0]["ad_variant_id"] if allocations else None
        if not target_ad:
            for aid, ad in ads_by_id.items():
                if ad.get("ad_source") == "campaign":
                    target_ad = aid
                    break
        ad_obj = ads_by_id.get(target_ad or "", {})
        ad_copy = ad_obj.get("ad_copy") or ""
        if peer_ads and flags["asks_peer"]:
            p0 = peer_ads[0]
            recs.append(
                {
                    "ad_variant_id": target_ad,
                    "element": "ad copy angle",
                    "reference": p0.get("ad_copy", "")[:160],
                    "proposed_change": (
                        f"Adapt an approved client-eligible message inspired by peer ad {p0['ad_id']} ({p0.get('brand', 'peer')}) while excluding unapproved incentives."
                    ),
                    "reason": "Peer creative highlights a testable angle, but its historical rates are not directly transferable.",
                    "source_id": p0["ad_id"],
                }
            )
        elif target_ad and ad_copy:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", ad_copy) if s.strip()]
            ref_line = sentences[1] if len(sentences) > 1 else sentences[0]
            recs.append(
                {
                    "ad_variant_id": target_ad,
                    "element": "ad copy instruction",
                    "reference": ref_line,
                    "proposed_change": "Test a clearer action and verification instruction in the copy while holding media, CTA, and audience fixed.",
                    "reason": "Clarifies the qualifying step required by the campaign objective.",
                    "source_id": target_ad,
                }
            )

    if not os.environ.get("GEMINI_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
        notes.append("No vision API key configured; local media headers/metadata and database segment metrics inspected.")

    return {
        "creative_recommendations": recs,
        "video_findings": vid_findings,
        "media_inspected": media_inspected,
        "notes": notes,
    }
