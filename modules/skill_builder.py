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

LATIN_RE = re.compile(r"[A-Za-z]+")
TELUGU_CHAR_RE = re.compile(r"[\u0C00-\u0C7F]")

# Phrase-first lookup mapping common AP/TS geography & explainer terms to native Telugu script.
EN_TO_TELUGU_TERMS: list[tuple[str, str]] = [
    ("andhra pradesh", "ఆంధ్రప్రదేశ్"),
    ("hyderabad metro", "హైదరాబాద్ మెట్రో"),
    ("hitec city", "హైటెక్ సిటీ"),
    ("hitech city", "హైటెక్ సిటీ"),
    ("old city", "పాతబస్తీ"),
    ("outer ring road", "ఔటర్ రింగ్ రోడ్"),
    ("coastal andhra", "కోస్తాంధ్ర"),
    ("sri city", "శ్రీ సిటీ"),
    ("t-hub", "టీ-హబ్"),
    ("telangana", "తెలంగాణ"),
    ("hyderabad", "హైదరాబాద్"),
    ("secunderabad", "సికింద్రాబాద్"),
    ("cyberabad", "సైబరాబాద్"),
    ("gachibowli", "గచ్చిబౌలి"),
    ("madhapur", "మాదాపూర్"),
    ("amaravati", "అమరావతి"),
    ("visakhapatnam", "విశాఖపట్నం"),
    ("vizag", "వైజాగ్"),
    ("vijayawada", "విజయవాడ"),
    ("warangal", "వరంగల్"),
    ("tirupati", "తిరుపతి"),
    ("guntur", "గుంటూరు"),
    ("kakinada", "కాకినాడ"),
    ("rajahmundry", "రాజమండ్రి"),
    ("nellore", "నెల్లూరు"),
    ("kurnool", "కర్నూలు"),
    ("nizamabad", "నిజామాబాద్"),
    ("karimnagar", "కరీంనగర్"),
    ("khammam", "ఖమ్మం"),
    ("nalgonda", "నల్గొండ"),
    ("kadapa", "కడప"),
    ("anantapur", "అనంతపురం"),
    ("polavaram", "పోలవరం"),
    ("kaleshwaram", "కాళేశ్వరం"),
    ("bhogapuram", "భోగాపురం"),
    ("srisailam", "శ్రీశైలం"),
    ("bhadrachalam", "భద్రాచలం"),
    ("yadadri", "యాదాద్రి"),
    ("rayalaseema", "రాయలసీమ"),
    ("uttarandhra", "ఉత్తరాంధ్ర"),
    ("tollywood", "టాలీవుడ్"),
    ("tgsrtc", "టీజీఎస్ఆర్టీసీ"),
    ("tsrtc", "టీఎస్ఆర్టీసీ"),
    ("apsrtc", "ఏపీఎస్ఆర్టీసీ"),
    ("ttd", "టీటీడీ"),
    ("andhra", "ఆంధ్ర"),
    ("telugu", "తెలుగు"),
    ("metro", "మెట్రో"),
    ("phase", "ఫేజ్"),
    ("airport", "విమానాశ్రయం"),
    ("routes", "మార్గాలు"),
    ("route", "మార్గం"),
    ("capital", "రాజధాని"),
    ("project", "ప్రాజెక్టు"),
    ("works", "పనులు"),
    ("government", "ప్రభుత్వం"),
    ("scheme", "పథకం"),
    ("weather", "వాతావరణం"),
    ("rain", "వర్షం"),
    ("traffic", "ట్రాఫిక్"),
    ("rail", "రైలు"),
    ("upgrade", "అభివృద్ధి"),
    ("startup", "స్టార్టప్"),
    ("tech", "టెక్"),
    ("hub", "హబ్"),
    ("boom", "వృద్ధి"),
    ("jobs", "ఉద్యోగాలు"),
    ("new", "కొత్త"),
    ("big", "పెద్ద"),
    ("changes", "మార్పులు"),
    ("explained", "వివరణ"),
    ("update", "అప్డేట్"),
    ("news", "వార్తలు"),
    ("ai", "ఏఐ"),
    ("it", "ఐటీ"),
    ("ap", "ఆంధ్రప్రదేశ్"),
    ("ts", "తెలంగాణ"),
    ("tg", "తెలంగాణ"),
]


def _to_telugu_phrase(text: str, fallback: str = "ఆంధ్రప్రదేశ్ మరియు తెలంగాణ ముఖ్య అప్డేట్") -> str:
    """Convert known AP/TS English terms to native Telugu Unicode and drop stray Latin words."""
    if not text:
        return fallback
    working = text.strip()
    for eng, tel in EN_TO_TELUGU_TERMS:
        if " " in eng or "-" in eng:
            working = re.sub(re.escape(eng), tel, working, flags=re.IGNORECASE)
        else:
            working = re.sub(rf"(?<![A-Za-z]){re.escape(eng)}(?![A-Za-z])", tel, working, flags=re.IGNORECASE)

    # Remove any leftover ASCII Latin tokens so narration strictly stays in Telugu script.
    working = LATIN_RE.sub("", working)
    working = re.sub(r"[|#\[\](){}_/\\]+", " ", working)
    working = re.sub(r"\s*,\s*,+", ", ", working)
    working = re.sub(r"\s+", " ", working).strip(" ,.-:;|")

    if len(TELUGU_CHAR_RE.findall(working)) < 3:
        return fallback
    return working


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
    """Build a structured fast-paced 9:16 scene plan with pure native Telugu narration."""
    core_topic = _clean_short_topic(trend.get("title", "AP & TS Breaking Update"))
    hook_headline = _smart_trim_words(core_topic, max_chars=42)
    badge = _extract_region_badge(trend)
    vph = int(round(trend.get("views_per_hour", 0)))
    like_pct = round(float(trend.get("like_to_view_ratio", 0)) * 100, 1)
    ap_ts = trend.get("ap_ts_filter", {})
    geo_hits = [g.title() for g in ap_ts.get("matched_strong_geo", [])[:3]]
    geo_line = ", ".join(geo_hits) if geo_hits else "Andhra Pradesh & Telangana"

    # Convert narration anchors strictly to native Telugu Unicode script (తెలుగు లిపి).
    telugu_topic = _to_telugu_phrase(core_topic, fallback="ఆంధ్రప్రదేశ్ మరియు తెలంగాణ తాజా వార్త")
    telugu_geos: list[str] = []
    for geo in ap_ts.get("matched_strong_geo", [])[:3]:
        mapped = _to_telugu_phrase(geo, fallback="")
        if mapped and mapped not in telugu_geos:
            telugu_geos.append(mapped)
    telugu_geo_line = ", ".join(telugu_geos) if telugu_geos else "ఆంధ్రప్రదేశ్ మరియు తెలంగాణ"

    # 8 punchy visual scenes (~2.4s each). ALL `narration` fields MUST remain pure Telugu Unicode.
    scenes = [
        {
            "index": 1,
            "role": "HOOK",
            "duration_sec": cut_seconds,
            "badge": badge,
            "headline": f"WAIT — {hook_headline}?",
            "caption": "ఇది చాలా మంది మిస్ అవుతున్నారు!",
            "stat_label": "TRENDING NOW",
            "stat_value": f"{vph:,} views/hr" if vph > 0 else "LIVE UPDATE",
            "accent": "#FF4D4D",
            "narration": f"ఆగండి! {telugu_topic}. ఈ విషయం ఇప్పుడు ఆంధ్రప్రదేశ్ మరియు తెలంగాణలో వేగంగా వైరల్ అవుతోంది.",
        },
        {
            "index": 2,
            "role": "CONTEXT",
            "duration_sec": cut_seconds,
            "badge": "WHY IT MATTERS",
            "headline": f"Focus: {geo_line}",
            "caption": "అసలు ఏం జరుగుతోంది?",
            "stat_label": "REGION",
            "stat_value": "AP • TS",
            "accent": "#00D4FF",
            "narration": f"ముఖ్యంగా {telugu_geo_line} ప్రాంతాల్లో దీని ప్రభావం ఎక్కువగా ఉంది. అసలు ఇక్కడ ఏం జరుగుతోందో సులభంగా తెలుసుకుందాం.",
        },
        {
            "index": 3,
            "role": "POINT 1",
            "duration_sec": cut_seconds,
            "badge": "KEY SHIFT #1",
            "headline": "Fast-Track Execution",
            "caption": "రోజువారీ జీవితంపై ప్రత్యక్ష ప్రభావం.",
            "stat_label": "VELOCITY",
            "stat_value": "RISING FAST",
            "accent": "#FFD166",
            "narration": "మొదటి ముఖ్య అంశం: మౌలిక సదుపాయాలు, ఉద్యోగాలు మరియు రోజువారీ ప్రయాణంపై దీని ప్రభావం స్పష్టంగా కనిపిస్తోంది.",
        },
        {
            "index": 4,
            "role": "POINT 2",
            "duration_sec": cut_seconds,
            "badge": "KEY SHIFT #2",
            "headline": "Local Buzz & Sentiment",
            "caption": "విద్యార్థులు, ప్రజల స్పందన.",
            "stat_label": "ENGAGEMENT",
            "stat_value": f"{like_pct:.1f}% likes",
            "accent": "#06D6A0",
            "narration": f"రెండో అంశం: {telugu_geo_line} ప్రజలు దీనిపై పెద్ద ఎత్తున చర్చిస్తున్నారు. సుమారు {like_pct:.1f} శాతం మంది సానుకూలంగా స్పందించారు.",
        },
        {
            "index": 5,
            "role": "DATA CARD",
            "duration_sec": cut_seconds,
            "badge": "REALITY CHECK",
            "headline": "What Changed Today?",
            "caption": "పుకార్లు కాకుండా నిజాలు చూద్దాం.",
            "stat_label": "TREND SCORE",
            "stat_value": f"{trend.get('composite_score', 0):.0f}/100",
            "accent": "#A78BFA",
            "narration": "హైప్ పక్కన పెట్టి నిజాలు చూద్దాం. అధికారిక గడువులు, నిధులు మరియు క్షేత్రస్థాయి పనులే అసలైన కీలకం.",
        },
        {
            "index": 6,
            "role": "AP/TS IMPACT",
            "duration_sec": cut_seconds,
            "badge": "LOCAL IMPACT",
            "headline": "Who Wins & Who Waits?",
            "caption": "ప్రయాణికులు, యువత మరియు వ్యాపారులు.",
            "stat_label": "AUDIENCE",
            "stat_value": "TELUGU STATES",
            "accent": "#38BDF8",
            "narration": "ప్రయాణికులు, విద్యార్థులు మరియు స్థానిక వ్యాపారులపై రాబోయే నెలల్లో దీని మార్పు స్పష్టంగా కనిపిస్తుంది.",
        },
        {
            "index": 7,
            "role": "TAKEAWAY",
            "duration_sec": cut_seconds,
            "badge": "SMART TAKEAWAY",
            "headline": "Watch Official Signals",
            "caption": "అధికారిక ప్రకటనలను మాత్రమే నమ్మండి.",
            "stat_label": "FORMAT",
            "stat_value": "60S EXPLAINER",
            "accent": "#FB7185",
            "narration": "ముఖ్య సూచన: పుకార్లను నమ్మకండి. ఎప్పుడూ అధికారిక ప్రకటనలు మరియు గడువులను మాత్రమే గమనించండి.",
        },
        {
            "index": 8,
            "role": "CTA",
            "duration_sec": cut_seconds,
            "badge": "JOIN THE CHAT",
            "headline": "Meeku Em Anipisthondi?",
            "caption": "మీ ఊరు కామెంట్ చేయండి + సబ్‌స్క్రైబ్!",
            "stat_label": "DAILY 3 PM IST",
            "stat_value": "SUBSCRIBE",
            "accent": "#22C55E",
            "narration": "మీకు ఏం అనిపిస్తోంది? మీ నగరం పేరు కింద కామెంట్ చేయండి. ప్రతిరోజూ మధ్యాహ్నం మూడు గంటలకు ఆంధ్రప్రదేశ్, తెలంగాణ వివరణల కోసం సబ్‌స్క్రైబ్ చేసుకోండి.",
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
3. **Curiosity + specificity:** Pair a crisp number/metric card with a sharp native Telugu micro-hook (`"ఇది చాలా మంది మిస్ అవుతున్నారు!"`).
4. **Strict Telugu Script Narration:** ALL spoken voiceover narration passed to Gemini TTS (`"Tavi"`) and `edge-tts` (`te-IN-MohanNeural`) MUST be pure native Telugu Unicode script (`తెలుగు లిపి`) — NEVER Tenglish.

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
