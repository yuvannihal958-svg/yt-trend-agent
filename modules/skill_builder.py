"""Stage 2: Skill Builder generating skills/active_trend_skill.md."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from modules.utils import (
    get_logger,
    read_json,
    resolve_path,
    utc_now_iso,
    write_text,
)

logger = get_logger("skill_builder")


def _clean_short_topic(title: str) -> str:
    """Strip noisy separators and extra hashtags to isolate the core topic."""
    t = re.sub(r"#\w+", "", title or "").strip()
    t = re.split(r"\s[|\-–—:]\s", t)[0].strip()
    t = re.sub(r"\s+", " ", t)
    return t[:68].strip() if len(t) > 68 else t


def _extract_region_badge(trend: dict[str, Any]) -> str:
    """Return a concise regional badge label for the active AP/TS trend."""
    ap_ts = trend.get("ap_ts_filter", {})
    strong = [s.lower() for s in ap_ts.get("matched_strong_geo", [])]
    regional = [r.lower() for r in ap_ts.get("matched_regional_tokens", [])]
    is_ts = any(
        k in strong
        for k in ["telangana", "hyderabad", "secunderabad", "cyberabad", "hitec city", "warangal", "t-hub", "gachibowli"]
    ) or ("ts" in regional) or ("tg" in regional)
    is_ap = any(
        k in strong
        for k in ["andhra pradesh", "amaravati", "vizag", "visakhapatnam", "vijayawada", "tirupati", "guntur", "polavaram", "bhogapuram"]
    ) or ("ap" in regional) or ("andhra" in regional)

    if is_ap and is_ts:
        return "AP & TS EXPLAINER"
    if is_ts:
        return "TELANGANA FOCUS"
    if is_ap:
        return "ANDHRA PRADESH FOCUS"
    return "TELUGU EXPLAINER"


def _smart_trim_words(text: str, max_chars: int = 38) -> str:
    """Trim text cleanly on word boundaries without leaving dangling stop words."""
    dangling = {"new", "the", "a", "an", "and", "or", "for", "of", "in", "on", "to", "with", "at", "by", "from"}
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= max_chars:
        return cleaned
    trimmed = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
    words = trimmed.split()
    while len(words) > 2 and words[-1].lower().strip(".,:-") in dangling:
        words.pop()
    return " ".join(words) if words else cleaned[:max_chars].strip()


def build_scene_plan(trend: dict[str, Any], cut_seconds: float = 2.4) -> list[dict[str, Any]]:
    """Build a structured fast-paced 9:16 scene plan with 2.0-2.5s cuts."""
    core_topic = _clean_short_topic(trend.get("title", "AP & TS Breaking Update"))
    hook_headline = _smart_trim_words(core_topic, max_chars=42)
    badge = _extract_region_badge(trend)
    vph = int(round(trend.get("views_per_hour", 0)))
    like_pct = round(float(trend.get("like_to_view_ratio", 0)) * 100, 1)
    ap_ts = trend.get("ap_ts_filter", {})
    geo_hits = [g.title() for g in ap_ts.get("matched_strong_geo", [])[:3]]
    geo_line = ", ".join(geo_hits) if geo_hits else "Andhra Pradesh & Telangana"

    # 8 punchy visual scenes (~2.4s each = ~19.2s base, extended slightly if TTS voiceover runs longer)
    scenes = [
        {
            "index": 1,
            "role": "HOOK",
            "duration_sec": cut_seconds,
            "badge": badge,
            "headline": f"WAIT — {hook_headline}?",
            "caption": "Idhi chala mandi miss avthunnaru!",
            "stat_label": "TRENDING NOW",
            "stat_value": f"{vph:,} views/hr" if vph > 0 else "LIVE UPDATE",
            "accent": "#FF4D4D",
            "narration": f"Stop scrolling! {core_topic}. Ee update AP and Telangana lo ipudu viral avthondi.",
        },
        {
            "index": 2,
            "role": "CONTEXT",
            "duration_sec": cut_seconds,
            "badge": "WHY IT MATTERS",
            "headline": f"Focus: {geo_line}",
            "caption": "Asalu em jaruguthondi?",
            "stat_label": "REGION",
            "stat_value": "AP • TS",
            "accent": "#00D4FF",
            "narration": f"Focus area: {geo_line}. Asalu ikkada em jaruguthondo simple ga telusukundam.",
        },
        {
            "index": 3,
            "role": "POINT 1",
            "duration_sec": cut_seconds,
            "badge": "KEY SHIFT #1",
            "headline": "Fast-Track Execution",
            "caption": "Direct impact on daily life.",
            "stat_label": "VELOCITY",
            "stat_value": "RISING FAST",
            "accent": "#FFD166",
            "narration": "Point one: local infrastructure, jobs, and daily travel meeda direct impact kanipisthondi.",
        },
        {
            "index": 4,
            "role": "POINT 2",
            "duration_sec": cut_seconds,
            "badge": "KEY SHIFT #2",
            "headline": "Local Buzz & Sentiment",
            "caption": "Students & commuters reacting.",
            "stat_label": "ENGAGEMENT",
            "stat_value": f"{like_pct:.1f}% likes",
            "accent": "#06D6A0",
            "narration": f"Point two: people across {geo_line} are actively debating what happens next, with {like_pct:.1f} percent positive response.",
        },
        {
            "index": 5,
            "role": "DATA CARD",
            "duration_sec": cut_seconds,
            "badge": "REALITY CHECK",
            "headline": "What Changed Today?",
            "caption": "Hype pakkana petti facts chuddam.",
            "stat_label": "TREND SCORE",
            "stat_value": f"{trend.get('composite_score', 0):.0f}/100",
            "accent": "#A78BFA",
            "narration": "Hype pakkana petti facts chuddam — official timelines, funding, and ground updates are the real key.",
        },
        {
            "index": 6,
            "role": "AP/TS IMPACT",
            "duration_sec": cut_seconds,
            "badge": "LOCAL IMPACT",
            "headline": "Who Wins & Who Waits?",
            "caption": "Commuters, youth & businesses.",
            "stat_label": "AUDIENCE",
            "stat_value": "TELUGU STATES",
            "accent": "#38BDF8",
            "narration": "Commuters, students, and local businesses will feel the biggest shift over the coming months.",
        },
        {
            "index": 7,
            "role": "TAKEAWAY",
            "duration_sec": cut_seconds,
            "badge": "SMART TAKEAWAY",
            "headline": "Watch Official Signals",
            "caption": "Rumors nammakandi, updates check cheyandi.",
            "stat_label": "FORMAT",
            "stat_value": "60S EXPLAINER",
            "accent": "#FB7185",
            "narration": "Smart takeaway: rumors nammakandi, always track official announcements and timeline milestones.",
        },
        {
            "index": 8,
            "role": "CTA",
            "duration_sec": cut_seconds,
            "badge": "JOIN THE CHAT",
            "headline": "Meeku Em Anipisthondi?",
            "caption": "Comment your city + Subscribe!",
            "stat_label": "DAILY 3 PM IST",
            "stat_value": "SUBSCRIBE",
            "accent": "#22C55E",
            "narration": "Meeku em anipisthondi? Comment your city below, and subscribe for daily 3 PM AP and Telangana explainers!",
        },
    ]
    return scenes


def run_skill_builder(
    config: dict[str, Any],
    trends_path: Path | None = None,
    output_path: Path | None = None,
    topic_override: str | None = None,
) -> dict[str, Any]:
    """Generate/update skills/active_trend_skill.md from the #1 AP/TS trend."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    sb_cfg = config.get("skill_builder", {})
    t_path = trends_path or (runs_dir / "trends.json")
    out_file = output_path or resolve_path(sb_cfg.get("output_path", "skills/active_trend_skill.md"))

    trends_data = read_json(t_path)
    top_trends = trends_data.get("top_trends", [])
    if not top_trends:
        raise RuntimeError(f"No top trends found in {t_path}.")

    selected = dict(top_trends[0])
    if topic_override and topic_override.strip():
        selected["title"] = topic_override.strip()

    min_cut = float(sb_cfg.get("min_cut_seconds", 2.0))
    max_cut = float(sb_cfg.get("max_cut_seconds", 2.5))
    cut_sec = min(max(float(config.get("video_generator", {}).get("scene_duration_seconds", 2.4)), min_cut), max_cut)
    scenes = build_scene_plan(selected, cut_seconds=cut_sec)

    geo_terms = ", ".join(selected.get("ap_ts_filter", {}).get("matched_strong_geo", [])[:6]) or "AP & TS"
    badge = _extract_region_badge(selected)
    total_visual_sec = round(sum(s["duration_sec"] for s in scenes), 1)

    beat_rows = "\n".join(
        f"| {s['index']} | `{(s['index']-1)*cut_sec:.1f}s - {s['index']*cut_sec:.1f}s` | "
        f"**{s['role']}** | {s['headline']} | {s['caption']} |"
        for s in scenes
    )

    markdown = f"""# Active Trend Skill — AP & TS YouTube Shorts Explainer

> **Auto-generated:** `{utc_now_iso()}`  
> **Source Mode:** `{trends_data.get('mode', 'unknown')}`  
> **Region Lock:** Andhra Pradesh (AP) & Telangana (TS) ONLY

## 1. Selected #1 Trend Brief
- **Title:** {selected.get('title', '')}
- **Badge:** `{badge}`
- **Matched AP/TS Signals:** {geo_terms}
- **Composite Score:** `{selected.get('composite_score', 0)}`
- **Velocity:** `{selected.get('views_per_hour', 0):,.1f}` views/hr | Like/View: `{selected.get('like_to_view_ratio', 0)*100:.2f}%` | Sub Velocity: `{selected.get('subscriber_velocity', 0):.4f}`
- **Source Video:** {selected.get('url', '')}

## 2. 9:16 Vertical Pacing & Editing Rules
- **Canvas:** `1080x1920` (9:16 vertical, H.264, `yuv420p`, 30 fps)
- **Cut Rhythm:** Strict **`{min_cut:.1f}s – {max_cut:.1f}s`** visual cut cadence (active: `{cut_sec:.1f}s` per beat)
- **Base Visual Runtime:** `~{total_visual_sec:.1f}s` (auto-syncs to voiceover length when TTS runs)
- **Language Style:** {sb_cfg.get('language_style', 'Tenglish (English clarity + relatable Telugu hooks)')}
- **Zero Static Frames:** Every cut changes accent color, metric card, or focal headline to retain viewers past 3s.

## 3. High-Retention Hook Rules (0.0s – 2.5s)
1. **Open mid-insight:** Never say "Hello friends" or show a slow intro logo.
2. **Regional anchor in frame 1:** Show `AP & TS`, `HYDERABAD`, `AMARAVATI`, or `VIZAG` badge immediately.
3. **Curiosity + specificity:** Pair a crisp number/metric card with a sharp Tenglish micro-hook (`"Idhi chala mandi miss avthunnaru!"`).

## 4. Caption & Safe-Zone Rules
- **Top Safe Margin:** `140px` clear (avoid Shorts top bar)
- **Bottom Safe Margin:** `360px` clear (avoid channel handle, title, audio ticker)
- **Right Safe Margin:** `140px` clear (avoid like/comment/share rail)
- **Caption Bursts:** Max **5–7 words** per pill, high-contrast `#FFFFFF` / `#FFD166` text on dark frosted container
- **Telugu Script Support:** Use Unicode-safe stack `'Noto Sans Telugu', 'Nirmala UI', sans-serif`

## 5. Active Beat Sheet
| Beat | Time Window | Role | On-Screen Headline | Caption Burst |
| --- | --- | --- | --- | --- |
{beat_rows}

## 6. Thumbnail & Compliance Rules
- **Thumbnail:** `1280x720` (`< 2 MB`), max 3–5 bold words, unmistakable AP/TS badge, high color contrast.
- **Originality:** Synthesized original commentary + original HTML/SVG graphics; NO stolen broadcast footage or copyrighted music.
- **Fact Guardrail:** Never fabricate official quotes or claim unverified policy approvals; frame clearly as explainer/update summary.
"""

    write_text(out_file, markdown)
    logger.info("Updated active trend skill at %s for topic: %s", out_file, selected.get("title", ""))

    # Also save structured scene plan inside runs/latest for Stage 3 video renderer
    plan_file = runs_dir / "scene_plan.json"
    plan_payload = {
        "generated_at": utc_now_iso(),
        "selected_trend": selected,
        "badge": badge,
        "cut_seconds": cut_sec,
        "scenes": scenes,
    }
    from modules.utils import write_json

    write_json(plan_file, plan_payload)
    return {"skill_path": str(out_file), "scene_plan_path": str(plan_file), "plan": plan_payload}
