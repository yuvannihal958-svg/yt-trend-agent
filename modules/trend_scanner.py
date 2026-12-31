"""Stage 1: Strict AP & TS Trend Scanner using YouTube Data API v3."""

from __future__ import annotations

import math
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from modules.utils import (
    evaluate_ap_ts_relevance,
    get_logger,
    resolve_path,
    utc_now_iso,
    write_json,
)

logger = get_logger("trend_scanner")

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


def _parse_iso_datetime(ts: str) -> datetime:
    """Parse YouTube ISO-8601 UTC timestamp."""
    if not ts:
        return datetime.now(timezone.utc)
    normalized = ts.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def _parse_iso_duration_seconds(duration: str) -> int:
    """Convert ISO-8601 duration (e.g. PT1M25S) into seconds."""
    if not duration:
        return 0
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration)
    if not match:
        return 0
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = int(match.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds


def _normalize(values: list[float]) -> list[float]:
    """Log-aware min-max normalization to [0.0, 1.0]."""
    if not values:
        return []
    logged = [math.log1p(max(v, 0.0)) for v in values]
    lo, hi = min(logged), max(logged)
    if math.isclose(hi, lo):
        return [1.0 if hi > 0 else 0.0 for _ in logged]
    return [(x - lo) / (hi - lo) for x in logged]


def _get_dry_run_candidates() -> list[dict[str, Any]]:
    """Curated mix of AP/TS and non-AP/TS items to validate strict filtering offline."""
    now = datetime.now(timezone.utc)
    return [
        {
            "video_id": "dryrun_hyd_metro_01",
            "title": "Hyderabad Metro Phase 2 New Routes Explained | Airport & Old City Update",
            "description": (
                "Telangana government approves updated Hyderabad Metro Phase 2 corridor plan "
                "connecting Shamshabad Airport, Old City, and HITEC City. Full breakdown in Tenglish."
            ),
            "channel_id": "ch_telangana_explain",
            "channel_title": "Telugu Infra Explainer",
            "published_at": (now - timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["hyderabad", "telangana", "hyderabad metro", "hitec city", "telugu"],
            "view_count": 184000,
            "like_count": 11200,
            "comment_count": 890,
            "subscriber_count": 125000,
            "duration_seconds": 54,
            "seed_query": "Hyderabad metro traffic update",
        },
        {
            "video_id": "dryrun_amaravati_02",
            "title": "Amaravati Capital Works 2026: 3 Big Changes You Need to Know | AP Update",
            "description": (
                "Andhra Pradesh Amaravati master plan resumes with CRDA seed access road, "
                "government complexes, and greenfield rail connectivity via Vijayawada and Guntur."
            ),
            "channel_id": "ch_ap_pulse",
            "channel_title": "AP Pulse Telugu",
            "published_at": (now - timedelta(hours=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["amaravati", "andhra pradesh", "vijayawada", "guntur", "ap"],
            "view_count": 146000,
            "like_count": 8400,
            "comment_count": 640,
            "subscriber_count": 98000,
            "duration_seconds": 48,
            "seed_query": "Amaravati capital update Telugu",
        },
        {
            "video_id": "dryrun_vizag_it_03",
            "title": "Vizag IT Boom: Why Tech Companies Are Expanding to Visakhapatnam",
            "description": (
                "Visakhapatnam coastal IT corridor, Rushikonda Hills, and Bhogapuram Airport "
                "are driving new tech jobs across Uttarandhra and Andhra Pradesh."
            ),
            "channel_id": "ch_vizag_bytes",
            "channel_title": "Vizag Tech Bites",
            "published_at": (now - timedelta(hours=14)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["vizag", "visakhapatnam", "bhogapuram", "andhra pradesh", "telugu"],
            "view_count": 92000,
            "like_count": 6100,
            "comment_count": 410,
            "subscriber_count": 52000,
            "duration_seconds": 52,
            "seed_query": "Vizag IT tech update Telugu",
        },
        {
            "video_id": "dryrun_telugu_script_04",
            "title": "తెలంగాణలో కొత్త AI హబ్ & T-Hub స్టార్టప్ అప్డేట్ | పూర్తి వివరాలు",
            "description": (
                "హైదరాబాద్ గచ్చిబౌలిలో కొత్త AI సిటీ మరియు T-Hub స్టార్టప్ నిధుల వివరాలు. "
                "Telangana youth jobs & tech ecosystem explained simply."
            ),
            "channel_id": "ch_thub_watch",
            "channel_title": "Telangana Tech Watch",
            "published_at": (now - timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["తెలంగాణ", "హైదరాబాద్", "t-hub", "gachibowli", "telugu"],
            "view_count": 118000,
            "like_count": 7800,
            "comment_count": 530,
            "subscriber_count": 74000,
            "duration_seconds": 45,
            "seed_query": "T-Hub Hyderabad startup news",
        },
        {
            "video_id": "dryrun_warangal_tirupati_05",
            "title": "Tirupati & Warangal Heritage Rail Upgrade | AP TS Connectivity News",
            "description": (
                "Faster rail upgrades linking Secunderabad, Warangal, Vijayawada, and Tirupati "
                "TTD pilgrimage routes explained for AP and TS travelers."
            ),
            "channel_id": "ch_deccan_rails",
            "channel_title": "Deccan Mobility",
            "published_at": (now - timedelta(hours=18)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["tirupati", "warangal", "secunderabad", "ttd", "ap", "ts"],
            "view_count": 64000,
            "like_count": 3700,
            "comment_count": 290,
            "subscriber_count": 41000,
            "duration_seconds": 56,
            "seed_query": "Warangal Tirupati Vijayawada development",
        },
        {
            "video_id": "dryrun_polavaram_06",
            "title": "Polavaram Project Latest Update Explained in 45 Seconds | AP Farmers",
            "description": (
                "Andhra Pradesh Polavaram irrigation milestone and Godavari district water impact "
                "explained clearly in Telugu and English."
            ),
            "channel_id": "ch_ap_explain",
            "channel_title": "Coastal Andhra Daily",
            "published_at": (now - timedelta(hours=22)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["polavaram", "andhra pradesh", "rajahmundry", "telugu"],
            "view_count": 55000,
            "like_count": 2900,
            "comment_count": 220,
            "subscriber_count": 60000,
            "duration_seconds": 46,
            "seed_query": "Andhra Pradesh latest news Telugu",
        },
        # Intentionally non-AP/TS candidates (MUST be rejected!)
        {
            "video_id": "dryrun_reject_mumbai_01",
            "title": "Mumbai Coastal Road Phase 2 Traffic Guide | Maharashtra News",
            "description": "Latest updates from Mumbai and Pune expressway commuters in Maharashtra.",
            "channel_id": "ch_maharashtra",
            "channel_title": "Mumbai Daily",
            "published_at": (now - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["mumbai", "maharashtra", "pune"],
            "view_count": 450000,
            "like_count": 32000,
            "comment_count": 1900,
            "subscriber_count": 80000,
            "duration_seconds": 50,
            "seed_query": "India infra",
        },
        {
            "video_id": "dryrun_reject_delhi_02",
            "title": "Delhi NCR Metro Yellow Line Delay Explained | Hindi News",
            "description": "Commuters in New Delhi, Noida, and Gurgaon face delays this morning.",
            "channel_id": "ch_delhi",
            "channel_title": "NCR Newsroom",
            "published_at": (now - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["delhi", "noida", "gurgaon", "hindi news"],
            "view_count": 320000,
            "like_count": 19000,
            "comment_count": 1200,
            "subscriber_count": 150000,
            "duration_seconds": 44,
            "seed_query": "Metro news",
        },
        {
            "video_id": "dryrun_reject_bengaluru_03",
            "title": "Bengaluru Outer Ring Road Rain Alert | Karnataka Updates",
            "description": "Heavy showers hit Bangalore Whitefield and Electronic City in Karnataka.",
            "channel_id": "ch_blr",
            "channel_title": "Bengaluru Watch",
            "published_at": (now - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["bengaluru", "bangalore", "karnataka", "kannada"],
            "view_count": 290000,
            "like_count": 21000,
            "comment_count": 1100,
            "subscriber_count": 90000,
            "duration_seconds": 49,
            "seed_query": "weather update",
        },
        {
            "video_id": "dryrun_reject_generic_apple_04",
            "title": "Apple Launches New Laptop Chip for Creators | Global Tech",
            "description": "Fast apps and crisp graphics on the latest Apple silicon launch in California.",
            "channel_id": "ch_global_tech",
            "channel_title": "Global Tech Buzz",
            "published_at": (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "tags": ["apple", "laptop", "apps", "tech"],
            "view_count": 900000,
            "like_count": 68000,
            "comment_count": 4000,
            "subscriber_count": 500000,
            "duration_seconds": 59,
            "seed_query": "tech update",
        },
    ]


def _fetch_youtube_candidates(config: dict[str, Any], api_key: str) -> list[dict[str, Any]]:
    """Fetch recent candidate videos from YouTube Data API v3."""
    import requests

    region_code = config.get("project", {}).get("region_code", "IN")
    ts_cfg = config.get("trend_scanner", {})
    seed_queries = ts_cfg.get("seed_queries", [])
    max_results = int(ts_cfg.get("max_results_per_query", 15))
    lookback_hours = int(ts_cfg.get("lookback_hours", 72))

    published_after = (datetime.now(timezone.utc) - timedelta(hours=lookback_hours)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )

    session = requests.Session()
    video_to_query: dict[str, str] = {}

    for query in seed_queries:
        params = {
            "part": "snippet",
            "type": "video",
            "q": query,
            "regionCode": region_code,
            "order": "viewCount",
            "publishedAfter": published_after,
            "maxResults": max_results,
            "relevanceLanguage": "te",
            "key": api_key,
        }
        try:
            resp = session.get(f"{YOUTUBE_API_BASE}/search", params=params, timeout=20)
            resp.raise_for_status()
            payload = resp.json()
            for item in payload.get("items", []):
                vid = item.get("id", {}).get("videoId")
                if vid and vid not in video_to_query:
                    video_to_query[vid] = query
        except Exception as exc:
            logger.warning("YouTube search failed for query '%s': %s", query, exc)

    if not video_to_query:
        raise RuntimeError("No candidate videos returned from YouTube Data API v3 search.")

    video_ids = list(video_to_query.keys())
    videos_data: list[dict[str, Any]] = []
    channel_ids: set[str] = set()

    for i in range(0, len(video_ids), 50):
        batch = video_ids[i : i + 50]
        resp = session.get(
            f"{YOUTUBE_API_BASE}/videos",
            params={
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
                "key": api_key,
            },
            timeout=20,
        )
        resp.raise_for_status()
        for item in resp.json().get("items", []):
            videos_data.append(item)
            cid = item.get("snippet", {}).get("channelId")
            if cid:
                channel_ids.add(cid)

    channel_subs: dict[str, int] = {}
    cid_list = list(channel_ids)
    for i in range(0, len(cid_list), 50):
        batch = cid_list[i : i + 50]
        resp = session.get(
            f"{YOUTUBE_API_BASE}/channels",
            params={
                "part": "statistics",
                "id": ",".join(batch),
                "key": api_key,
            },
            timeout=20,
        )
        resp.raise_for_status()
        for item in resp.json().get("items", []):
            subs_raw = item.get("statistics", {}).get("subscriberCount", "0")
            try:
                channel_subs[item["id"]] = int(subs_raw)
            except (TypeError, ValueError):
                channel_subs[item["id"]] = 0

    candidates: list[dict[str, Any]] = []
    for item in videos_data:
        snippet = item.get("snippet", {})
        stats = item.get("statistics", {})
        content = item.get("contentDetails", {})
        vid = item.get("id", "")
        cid = snippet.get("channelId", "")
        candidates.append(
            {
                "video_id": vid,
                "title": snippet.get("title", ""),
                "description": snippet.get("description", ""),
                "channel_id": cid,
                "channel_title": snippet.get("channelTitle", ""),
                "published_at": snippet.get("publishedAt", ""),
                "tags": snippet.get("tags", []),
                "view_count": int(stats.get("viewCount", 0) or 0),
                "like_count": int(stats.get("likeCount", 0) or 0),
                "comment_count": int(stats.get("commentCount", 0) or 0),
                "subscriber_count": int(channel_subs.get(cid, 0) or 0),
                "duration_seconds": _parse_iso_duration_seconds(content.get("duration", "")),
                "seed_query": video_to_query.get(vid, ""),
            }
        )
    return candidates


def score_and_filter_candidates(
    candidates: list[dict[str, Any]],
    config: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Apply strict AP & TS filtering and rank surviving candidates by viral velocity."""
    ts_cfg = config.get("trend_scanner", {})
    weights = ts_cfg.get("weights", {})
    w_vph = float(weights.get("views_per_hour", 0.45))
    w_like = float(weights.get("like_to_view_ratio", 0.25))
    w_sub = float(weights.get("subscriber_velocity", 0.20))
    w_rel = float(weights.get("ap_ts_relevance_bonus", 0.10))
    top_k = int(ts_cfg.get("top_k", 5))
    strict_filter = bool(ts_cfg.get("strict_ap_ts_filter", True))

    now = datetime.now(timezone.utc)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for cand in candidates:
        verdict = evaluate_ap_ts_relevance(
            title=cand.get("title", ""),
            description=cand.get("description", ""),
            tags=cand.get("tags", []),
            channel_title=cand.get("channel_title", ""),
            config=config,
        )
        if strict_filter and not verdict["accepted"]:
            rejected.append(
                {
                    "video_id": cand.get("video_id"),
                    "title": cand.get("title"),
                    "ap_ts_score": verdict["ap_ts_score"],
                    "matched_exclusions": verdict["matched_exclusions"],
                    "rejection_reason": verdict["rejection_reason"],
                }
            )
            continue

        published_dt = _parse_iso_datetime(cand.get("published_at", ""))
        hours_age = max((now - published_dt).total_seconds() / 3600.0, 0.5)
        views = max(int(cand.get("view_count", 0)), 0)
        likes = max(int(cand.get("like_count", 0)), 0)
        subs = max(int(cand.get("subscriber_count", 0)), 100)

        views_per_hour = views / hours_age
        like_to_view_ratio = likes / max(views, 1)
        subscriber_velocity = (views / subs) / max(hours_age, 1.0)

        enriched = dict(cand)
        enriched.update(
            {
                "hours_since_publish": round(hours_age, 2),
                "views_per_hour": round(views_per_hour, 2),
                "like_to_view_ratio": round(like_to_view_ratio, 5),
                "subscriber_velocity": round(subscriber_velocity, 5),
                "ap_ts_filter": verdict,
                "url": f"https://www.youtube.com/watch?v={cand.get('video_id', '')}",
            }
        )
        accepted.append(enriched)

    if not accepted:
        return [], rejected

    n_vph = _normalize([c["views_per_hour"] for c in accepted])
    n_like = _normalize([c["like_to_view_ratio"] for c in accepted])
    n_sub = _normalize([c["subscriber_velocity"] for c in accepted])
    n_rel = _normalize([c["ap_ts_filter"]["ap_ts_score"] for c in accepted])

    for idx, c in enumerate(accepted):
        composite = (
            w_vph * n_vph[idx]
            + w_like * n_like[idx]
            + w_sub * n_sub[idx]
            + w_rel * n_rel[idx]
        )
        c["composite_score"] = round(composite * 100.0, 2)
        c["score_breakdown"] = {
            "views_per_hour_norm": round(n_vph[idx], 4),
            "like_to_view_norm": round(n_like[idx], 4),
            "subscriber_velocity_norm": round(n_sub[idx], 4),
            "ap_ts_relevance_norm": round(n_rel[idx], 4),
        }

    accepted.sort(key=lambda x: (x["composite_score"], x["views_per_hour"]), reverse=True)
    top_trends = accepted[:top_k]
    for rank, item in enumerate(top_trends, start=1):
        item["rank"] = rank

    return top_trends, rejected


def run_trend_scanner(
    config: dict[str, Any],
    dry_run: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 1 and persist top 5 AP & TS trends to runs/latest/trends.json."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    out_file = output_path or (runs_dir / "trends.json")

    if dry_run:
        logger.info("Running AP & TS Trend Scanner in DRY-RUN mode (fixture candidates).")
        candidates = _get_dry_run_candidates()
        mode = "dry_run"
    else:
        api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError(
                "Missing YOUTUBE_API_KEY environment variable/secret. "
                "Add YOUTUBE_API_KEY in GitHub Repository Secrets (or run with --dry-run)."
            )
        logger.info(
            "Querying YouTube Data API v3 (regionCode=%s) across %d AP/TS seed queries...",
            config.get("project", {}).get("region_code", "IN"),
            len(config.get("trend_scanner", {}).get("seed_queries", [])),
        )
        candidates = _fetch_youtube_candidates(config, api_key)
        mode = "live"

    top_trends, rejected = score_and_filter_candidates(candidates, config)
    if not top_trends:
        raise RuntimeError(
            f"All {len(candidates)} candidates were rejected by strict AP & TS filter. "
            "No valid Andhra Pradesh / Telangana trend available."
        )

    result = {
        "generated_at": utc_now_iso(),
        "mode": mode,
        "region_code": config.get("project", {}).get("region_code", "IN"),
        "strict_ap_ts_filter": True,
        "total_candidates_scanned": len(candidates),
        "accepted_count": len(top_trends),
        "rejected_count": len(rejected),
        "top_trends": top_trends,
        "rejected_samples": rejected[:10],
    }

    write_json(out_file, result)
    logger.info(
        "Saved top %d AP/TS trends to %s (rejected %d non-AP/TS candidates).",
        len(top_trends),
        out_file,
        len(rejected),
    )
    return result
