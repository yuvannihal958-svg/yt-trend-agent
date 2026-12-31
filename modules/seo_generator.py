"""Stage 4: SEO Pack Generator enforcing title, lowercase hashtag, and <500-char tag limits."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from modules.utils import (
    get_logger,
    read_json,
    resolve_path,
    utc_now_iso,
    write_json,
    write_text,
)

logger = get_logger("seo_generator")

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "are",
    "was", "were", "will", "into", "about", "what", "why", "how", "need", "know",
    "big", "new", "full", "latest", "update", "updates", "news", "explained",
    "video", "shorts", "short", "today", "watch", "live", "here", "more", "all",
    "over", "under", "after", "before", "changes", "change", "details", "part",
    "complete", "guide", "daily", "only", "real", "fast",
}


def _slug_tag(raw: str) -> str:
    """Normalize arbitrary phrase into clean lowercase hashtag body."""
    cleaned = re.sub(r"[^a-zA-Z0-9\u0C00-\u0C7F]+", "", (raw or "").strip()).lower()
    return cleaned


def _extract_topic_tokens(text: str) -> list[str]:
    """Extract meaningful alphanumeric topic tokens for hashtags and tags."""
    raw_tokens = re.findall(r"[a-zA-Z0-9]+", (text or "").lower())
    out: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        if len(tok) < 3 or tok in STOPWORDS or tok.isdigit():
            continue
        if tok not in seen:
            seen.add(tok)
            out.append(tok)
    return out


def _build_ctr_title(trend: dict[str, Any], max_len: int = 69) -> str:
    """Craft a punchy CTR title strictly under 70 characters."""
    raw = (trend.get("title") or "AP & TS Update").strip()
    raw = re.sub(r"#\w+", "", raw).strip()
    core = re.split(r"\s[|\-–—:]\s", raw)[0].strip()
    core = re.sub(r"\s+", " ", core)

    has_explained = "explain" in core.lower()
    if has_explained:
        candidates = [
            f"{core} | AP & TS #shorts",
            f"{core}! #shorts",
            f"{core} #shorts",
        ]
    else:
        candidates = [
            f"{core} — Explained! #shorts",
            f"{core} Explained #shorts",
            f"{core} | AP & TS #shorts",
            f"{core} #shorts",
        ]
    for cand in candidates:
        if len(cand) <= max_len:
            return cand

    suffix = "... #shorts"
    trimmed = core[: max_len - len(suffix)].rsplit(" ", 1)[0].strip()
    if not trimmed:
        trimmed = core[: max_len - len(suffix)].strip()
    return f"{trimmed}{suffix}"[:max_len]


def _build_lowercase_hashtags(
    trend: dict[str, Any],
    min_tags: int = 5,
    max_tags: int = 15,
) -> list[str]:
    """Generate 5-15 strictly lowercase, topic-specific hashtags."""
    ap_ts = trend.get("ap_ts_filter", {})
    raw_candidates: list[str] = []

    # Topic-specific geographic anchors first
    for geo in ap_ts.get("matched_strong_geo", []):
        raw_candidates.append(geo)
    # Regional tokens + source tags
    for tok in ap_ts.get("matched_regional_tokens", []):
        if tok in {"ap", "ts", "tg", "telugu", "tenglish", "andhra", "rayalaseema"}:
            raw_candidates.append(tok)
    for t in trend.get("tags", []):
        raw_candidates.append(t)
    # Title topic keywords
    raw_candidates.extend(_extract_topic_tokens(trend.get("title", "")))
    # Channel/format staples (all lowercase)
    raw_candidates.extend(
        [
            "shorts",
            "telugu",
            "telugunews",
            "andhrapradesh",
            "telangana",
            "apts",
            "teluguexplainer",
            "tenglish",
        ]
    )

    hashtags: list[str] = []
    seen: set[str] = set()
    for item in raw_candidates:
        slug = _slug_tag(item)
        if not slug or len(slug) < 2 or len(slug) > 32:
            continue
        tag = f"#{slug}".lower()
        if tag in seen:
            continue
        seen.add(tag)
        hashtags.append(tag)
        if len(hashtags) >= min(max_tags, 12):
            break

    # Safety floor to ensure >= min_tags
    fallback_pool = ["#shorts", "#telugu", "#telangana", "#andhrapradesh", "#apts", "#hyderabad", "#explained"]
    for fb in fallback_pool:
        if len(hashtags) >= min_tags:
            break
        if fb not in seen:
            seen.add(fb)
            hashtags.append(fb)

    return hashtags[:max_tags]


def _build_tags_under_limit(
    trend: dict[str, Any],
    max_chars: int = 499,
) -> tuple[list[str], str]:
    """Generate comma-separated YouTube tags strictly under 500 characters."""
    ap_ts = trend.get("ap_ts_filter", {})
    title_core = re.split(r"\s[|\-–—:]\s", (trend.get("title") or "").strip())[0].strip()

    seed_phrases: list[str] = []
    if title_core:
        seed_phrases.append(title_core.lower()[:60])
    seed_phrases.extend(g.lower() for g in ap_ts.get("matched_strong_geo", []))
    seed_phrases.extend(t.lower().strip() for t in trend.get("tags", []) if len(t.strip()) >= 2)
    seed_phrases.extend(_extract_topic_tokens(trend.get("title", "")))
    seed_phrases.extend(
        [
            "andhra pradesh",
            "telangana",
            "ap ts news",
            "telugu explainer",
            "tenglish shorts",
            "hyderabad news",
            "amaravati update",
            "vizag update",
            "telugu shorts",
            "daily 3pm update",
            "india regional news",
        ]
    )

    tags: list[str] = []
    seen: set[str] = set()
    for phrase in seed_phrases:
        cleaned = re.sub(r"[<>#\"]+", "", phrase)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,")
        if not cleaned or len(cleaned) < 2 or cleaned in seen:
            continue
        candidate_list = tags + [cleaned]
        csv_preview = ", ".join(candidate_list)
        if len(csv_preview) > max_chars:
            continue
        seen.add(cleaned)
        tags.append(cleaned)

    tags_csv = ", ".join(tags)
    return tags, tags_csv


def validate_seo_pack(pack: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate all hard SEO constraints and return structured check report."""
    seo_cfg = (config or {}).get("seo_generator", {})
    max_title = int(seo_cfg.get("max_title_length", 69))
    min_ht = int(seo_cfg.get("min_hashtags", 5))
    max_ht = int(seo_cfg.get("max_hashtags", 15))
    max_tags_chars = int(seo_cfg.get("max_tags_chars", 499))

    title = pack.get("title", "")
    hashtags = pack.get("hashtags", [])
    tags_csv = pack.get("tags_csv", "")

    errors: list[str] = []
    if not (1 <= len(title) <= max_title) or len(title) >= 70:
        errors.append(f"Title length {len(title)} violates <70 char limit.")
    if not (min_ht <= len(hashtags) <= max_ht):
        errors.append(f"Hashtag count {len(hashtags)} outside [{min_ht}, {max_ht}].")
    for ht in hashtags:
        if not ht.startswith("#"):
            errors.append(f"Hashtag missing '#': {ht}")
        if ht != ht.lower():
            errors.append(f"Hashtag is not strictly lowercase: {ht}")
        if " " in ht:
            errors.append(f"Hashtag contains whitespace: {ht}")
    if len(tags_csv) >= 500 or len(tags_csv) > max_tags_chars:
        errors.append(f"Tags CSV length {len(tags_csv)} violates <500 char limit.")

    return {
        "valid": len(errors) == 0,
        "title_length": len(title),
        "hashtag_count": len(hashtags),
        "tags_csv_length": len(tags_csv),
        "errors": errors,
    }


def run_seo_generator(
    config: dict[str, Any],
    trends_path: Path | None = None,
    output_json: Path | None = None,
    output_md: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 4 and write runs/latest/seo_pack.json & seo_pack.md."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    seo_cfg = config.get("seo_generator", {})
    t_path = trends_path or (runs_dir / "trends.json")
    out_json = output_json or resolve_path(seo_cfg.get("output_json", "runs/latest/seo_pack.json"))
    out_md = output_md or resolve_path(seo_cfg.get("output_md", "runs/latest/seo_pack.md"))

    trends_data = read_json(t_path)
    top_trends = trends_data.get("top_trends", [])
    if not top_trends:
        raise RuntimeError(f"No top trends found in {t_path}.")
    trend = top_trends[0]

    max_title = int(seo_cfg.get("max_title_length", 69))
    min_ht = int(seo_cfg.get("min_hashtags", 5))
    max_ht = int(seo_cfg.get("max_hashtags", 15))
    max_tags_chars = int(seo_cfg.get("max_tags_chars", 499))

    title = _build_ctr_title(trend, max_len=max_title)
    hashtags = _build_lowercase_hashtags(trend, min_tags=min_ht, max_tags=max_ht)
    tags, tags_csv = _build_tags_under_limit(trend, max_chars=max_tags_chars)

    ap_ts_geo = [g.title() for g in trend.get("ap_ts_filter", {}).get("matched_strong_geo", [])[:4]]
    geo_context = ", ".join(ap_ts_geo) if ap_ts_geo else "Andhra Pradesh & Telangana"
    short_topic = re.split(r"\s[|\-–—:]\s", (trend.get("title") or "").strip())[0].strip()

    description = (
        f"Idhi AP & TS lo fast ga trend avthunna update — 60 seconds lo clear explainer!\n\n"
        f"Topic: {short_topic}\n"
        f"Regional Context: Focusing on {geo_context}, local impact on commuters, students, and daily life "
        f"across Andhra Pradesh and Telangana.\n\n"
        f"Meeku em anipisthondi? Comment your city below! Daily AP & TS explainers at 3:00 PM IST.\n\n"
        f"{' '.join(hashtags)}"
    )

    pack = {
        "generated_at": utc_now_iso(),
        "source_video_id": trend.get("video_id"),
        "source_url": trend.get("url"),
        "category_id": str(seo_cfg.get("category_id", "25")),
        "title": title,
        "description": description,
        "hashtags": hashtags,
        "tags": tags,
        "tags_csv": tags_csv,
    }

    validation = validate_seo_pack(pack, config)
    pack["validation"] = validation
    if not validation["valid"]:
        raise RuntimeError(f"SEO pack failed validation: {'; '.join(validation['errors'])}")

    write_json(out_json, pack)

    md_content = f"""# YouTube Shorts SEO Pack (AP & TS)

- **Generated:** `{pack['generated_at']}`
- **Category ID:** `{pack['category_id']}`
- **Title Length:** `{validation['title_length']} / 69` chars (`< 70` ✅)
- **Hashtag Count:** `{validation['hashtag_count']}` (5–15 lowercase ✅)
- **Tags CSV Length:** `{validation['tags_csv_length']} / 499` chars (`< 500` ✅)

## Title
```text
{pack['title']}
```

## Description
```text
{pack['description']}
```

## Hashtags (strictly lowercase)
`{' '.join(pack['hashtags'])}`

## Comma-Separated Tags (`{validation['tags_csv_length']}` chars)
```text
{pack['tags_csv']}
```
"""
    write_text(out_md, md_content)
    logger.info(
        "Generated valid SEO pack -> %s (title=%d chars, hashtags=%d, tags_csv=%d chars)",
        out_json,
        validation["title_length"],
        validation["hashtag_count"],
        validation["tags_csv_length"],
    )
    return pack
