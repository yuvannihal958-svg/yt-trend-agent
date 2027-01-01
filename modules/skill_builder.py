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


ARCHETYPE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "engineering_build": (
        "metro", "bridge", "tunnel", "dam", "polavaram", "kaleshwaram", "airport",
        "bhogapuram", "rail", "expressway", "corridor", "engine", "factory",
        "infrastructure", "construction", "phase", "flyover", "rocket", "turbine",
        "project", "మెట్రో", "ప్రాజెక్టు", "వంతెన", "పోలవరం", "విమానాశ్రయం",
    ),
    "science_contrast": (
        "vs", "versus", "why", "science", "physics", "ai", "quantum", "chip",
        "battery", "solar", "weather", "rain", "climate", "difference", "myth",
        "fact", "compare", "contrast", "tech", "సైన్స్", "ఏఐ", "వర్షం", "వాతావరణం",
    ),
    "fable_twist": (
        "story", "twist", "lesson", "secret", "mystery", "history", "legend",
        "temple", "heritage", "fable", "moral", "surprise", "unbelievable",
        "కథ", "చరిత్ర", "రహస్యం", "ఆలయం", "ఆశ్చర్యం",
    ),
}


def classify_topic_archetype(trend: dict[str, Any], default: str = "ap_ts_explainer") -> str:
    """Classify a trend topic into one of the configured duration archetypes."""
    explicit = str(trend.get("archetype") or "").strip().lower()
    if explicit in {"engineering_build", "science_contrast", "fable_twist", "ap_ts_explainer"}:
        return explicit

    haystack = " ".join(
        [
            str(trend.get("title") or ""),
            str(trend.get("description") or ""),
            " ".join(str(t) for t in (trend.get("tags") or [])),
        ]
    ).lower()

    best_name = default
    best_hits = 0
    for arch, keywords in ARCHETYPE_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in haystack)
        if hits > best_hits:
            best_hits = hits
            best_name = arch
    return best_name if best_hits > 0 else default


def resolve_duration_target(
    archetype: str,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve target duration (clamped strictly to [60, 178]s) and beat count (6-15)."""
    policy = (config or {}).get("duration_policy", {})
    global_min = int(policy.get("min_seconds", 60))
    global_max = min(int(policy.get("max_seconds", 178)), 178)  # hard Shorts ceiling < 180s
    min_beats = max(int(policy.get("min_beats", 6)), 6)
    max_beats = min(int(policy.get("max_beats", 15)), 15)

    archetypes = policy.get("archetypes", {})
    arch_cfg = archetypes.get(archetype) or archetypes.get(
        policy.get("default_archetype", "ap_ts_explainer"), {}
    )

    raw_target = int(arch_cfg.get("target_seconds", 84))
    arch_min = max(int(arch_cfg.get("min_seconds", global_min)), global_min)
    arch_max = min(int(arch_cfg.get("max_seconds", global_max)), global_max)
    target_seconds = max(arch_min, min(raw_target, arch_max))

    raw_beats = int(arch_cfg.get("target_beats", round(target_seconds / 10.5)))
    target_beats = max(min_beats, min(raw_beats, max_beats))

    return {
        "archetype": archetype,
        "min_seconds": global_min,
        "max_seconds": global_max,
        "archetype_min_seconds": arch_min,
        "archetype_max_seconds": arch_max,
        "target_seconds": target_seconds,
        "target_beats": target_beats,
        "min_beats": min_beats,
        "max_beats": max_beats,
    }


def build_scene_plan(
    trend: dict[str, Any],
    cut_seconds: float = 2.4,
    config: dict[str, Any] | None = None,
    archetype: str | None = None,
    target_seconds: int | None = None,
    beat_count: int | None = None,
) -> list[dict[str, Any]]:
    """Build a dynamic 6-15 beat 9:16 scene plan with pure Telugu narration and visual cues."""
    core_topic = _clean_short_topic(trend.get("title", "AP & TS Breaking Update"))
    hook_headline = _smart_trim_words(core_topic, max_chars=42)
    badge = _extract_region_badge(trend)
    vph = int(round(trend.get("views_per_hour", 0)))
    like_pct = round(float(trend.get("like_to_view_ratio", 0)) * 100, 1)
    ap_ts = trend.get("ap_ts_filter", {})
    geo_hits = [g.title() for g in ap_ts.get("matched_strong_geo", [])[:3]]
    geo_line = ", ".join(geo_hits) if geo_hits else "Andhra Pradesh & Telangana"

    resolved_arch = archetype or classify_topic_archetype(trend)
    dur_info = resolve_duration_target(resolved_arch, config)
    eff_target_sec = max(
        dur_info["min_seconds"],
        min(int(target_seconds or dur_info["target_seconds"]), dur_info["max_seconds"]),
    )
    eff_beats = max(
        dur_info["min_beats"],
        min(int(beat_count or dur_info["target_beats"]), dur_info["max_beats"]),
    )
    beat_duration = round(eff_target_sec / eff_beats, 2)

    # Convert narration anchors strictly to native Telugu Unicode script (తెలుగు లిపి).
    telugu_topic = _to_telugu_phrase(core_topic, fallback="ఆంధ్రప్రదేశ్ మరియు తెలంగాణ తాజా వార్త")
    telugu_geos: list[str] = []
    for geo in ap_ts.get("matched_strong_geo", [])[:3]:
        mapped = _to_telugu_phrase(geo, fallback="")
        if mapped and mapped not in telugu_geos:
            telugu_geos.append(mapped)
    telugu_geo_line = ", ".join(telugu_geos) if telugu_geos else "ఆంధ్రప్రదేశ్ మరియు తెలంగాణ"

    hook_scene = {
        "role": "HOOK",
        "badge": badge,
        "headline": f"WAIT — {hook_headline}?",
        "caption": "ఇది చాలా మంది మిస్ అవుతున్నారు!",
        "stat_label": "TRENDING NOW",
        "stat_value": f"{vph:,} views/hr" if vph > 0 else "LIVE UPDATE",
        "accent": "#FF4D4D",
        "camera_move": "push_in_macro",
        "cutaway_layer": "outer_shell",
        "hazard_highlight": "attention_spike",
        "payoff": "hook_question",
        "narration": f"ఆగండి! {telugu_topic}. ఈ విషయం ఇప్పుడు ఆంధ్రప్రదేశ్ మరియు తెలంగాణలో వేగంగా వైరల్ అవుతోంది.",
    }

    cta_scene = {
        "role": "CTA",
        "badge": "JOIN THE CHAT",
        "headline": "Meeku Em Anipisthondi?",
        "caption": "మీ ఊరు కామెంట్ చేయండి + సబ్‌స్క్రైబ్!",
        "stat_label": "DAILY 3 PM IST",
        "stat_value": "SUBSCRIBE",
        "accent": "#22C55E",
        "camera_move": "pullback_hero",
        "cutaway_layer": "full_hero",
        "hazard_highlight": "none",
        "payoff": "final_cta",
        "narration": "మీకు ఏం అనిపిస్తోంది? మీ నగరం పేరు కింద కామెంట్ చేయండి. ప్రతిరోజూ మధ్యాహ్నం మూడు గంటలకు ఆంధ్రప్రదేశ్, తెలంగాణ వివరణల కోసం సబ్‌స్క్రైబ్ చేసుకోండి.",
    }

    # 13 rich middle beats -> total pool supports any count from 6 to 15 beats cleanly.
    middle_pool = [
        {
            "role": "CONTEXT",
            "badge": "WHY IT MATTERS",
            "headline": f"Focus: {geo_line}",
            "caption": "అసలు ఏం జరుగుతోంది?",
            "stat_label": "REGION",
            "stat_value": "AP • TS",
            "accent": "#00D4FF",
            "camera_move": "orbit_left_30",
            "cutaway_layer": "map_overlay",
            "hazard_highlight": "none",
            "payoff": "context_anchor",
            "narration": f"ముఖ్యంగా {telugu_geo_line} ప్రాంతాల్లో దీని ప్రభావం ఎక్కువగా ఉంది. అసలు ఇక్కడ ఏం జరుగుతోందో సులభంగా తెలుసుకుందాం.",
        },
        {
            "role": "CUTAWAY OPEN",
            "badge": "INSIDE LOOK",
            "headline": "How It Works Inside",
            "caption": "లోపల అసలు నిర్మాణం ఇదే!",
            "stat_label": "LAYER VIEW",
            "stat_value": "X-RAY CUT",
            "accent": "#38BDF8",
            "camera_move": "pan_reveal_right",
            "cutaway_layer": "internal_mechanism",
            "hazard_highlight": "none",
            "payoff": "reveal_structure",
            "narration": "బయటి నుంచి సాధారణంగా కనిపించినా, దీని వెనుక అసలు నిర్మాణం మరియు ప్రణాళిక చాలా ఆసక్తికరంగా ఉంటుంది.",
        },
        {
            "role": "KEY SHIFT",
            "badge": "KEY SHIFT #1",
            "headline": "Fast-Track Execution",
            "caption": "రోజువారీ జీవితంపై ప్రత్యక్ష ప్రభావం.",
            "stat_label": "VELOCITY",
            "stat_value": "RISING FAST",
            "accent": "#FFD166",
            "camera_move": "dolly_zoom_in",
            "cutaway_layer": "primary_corridor",
            "hazard_highlight": "load_pressure",
            "payoff": "reveal_stat",
            "narration": "మొదటి ముఖ్య అంశం: మౌలిక సదుపాయాలు, ఉద్యోగాలు మరియు రోజువారీ ప్రయాణంపై దీని ప్రభావం స్పష్టంగా కనిపిస్తోంది.",
        },
        {
            "role": "CONTRAST",
            "badge": "OLD VS NEW",
            "headline": "Before vs After Shift",
            "caption": "పాత విధానానికి కొత్త దానికి తేడా.",
            "stat_label": "COMPARE",
            "stat_value": "SIDE BY SIDE",
            "accent": "#06D6A0",
            "camera_move": "split_slide_lr",
            "cutaway_layer": "cross_section_dual",
            "hazard_highlight": "none",
            "payoff": "contrast_split",
            "narration": "పాత విధానంతో పోల్చితే కొత్త మార్పు సమయాన్ని తగ్గించడమే కాకుండా, నాణ్యతను కూడా గణనీయంగా పెంచుతోంది.",
        },
        {
            "role": "DATA CARD",
            "badge": "REALITY CHECK",
            "headline": "What Changed Today?",
            "caption": "పుకార్లు కాకుండా నిజాలు చూద్దాం.",
            "stat_label": "TREND SCORE",
            "stat_value": f"{trend.get('composite_score', 0):.0f}/100",
            "accent": "#A78BFA",
            "camera_move": "slow_tilt_up",
            "cutaway_layer": "data_hud",
            "hazard_highlight": "none",
            "payoff": "proof_point",
            "narration": f"రెండో అంశం: {telugu_geo_line} ప్రజలు దీనిపై పెద్ద ఎత్తున చర్చిస్తున్నారు. సుమారు {like_pct:.1f} శాతం మంది సానుకూలంగా స్పందించారు.",
        },
        {
            "role": "BOTTLENECK",
            "badge": "RISK WATCH",
            "headline": "Where Delays Happen",
            "caption": "అడ్డంకులు ఇక్కడే మొదలవుతాయి!",
            "stat_label": "HAZARD ZONE",
            "stat_value": "WATCHPOINT",
            "accent": "#F97316",
            "camera_move": "tight_macro_shake",
            "cutaway_layer": "stress_joint",
            "hazard_highlight": "bottleneck_warning",
            "payoff": "hazard_reveal",
            "narration": "ఇక్కడే అసలైన సవాలు ఉంది. అనుమతులు, నిధులు మరియు సమన్వయంలో ఆలస్యం జరిగితే మొత్తం గడువు మారిపోతుంది.",
        },
        {
            "role": "CORE MECHANIC",
            "badge": "DEEP DIVE",
            "headline": "The Critical Step",
            "caption": "ఈ దశ పూర్తయితే మొత్తం మారుతుంది.",
            "stat_label": "CORE STAGE",
            "stat_value": "KEY LOCK",
            "accent": "#2DD4BF",
            "camera_move": "orbit_right_45",
            "cutaway_layer": "cross_section_core",
            "hazard_highlight": "none",
            "payoff": "aha_moment",
            "narration": "హైప్ పక్కన పెట్టి నిజాలు చూద్దాం. అధికారిక గడువులు, నిధులు మరియు క్షేత్రస్థాయి పనులే అసలైన కీలకం.",
        },
        {
            "role": "LOCAL IMPACT",
            "badge": "LOCAL IMPACT",
            "headline": "Who Wins & Who Waits?",
            "caption": "ప్రయాణికులు, యువత మరియు వ్యాపారులు.",
            "stat_label": "AUDIENCE",
            "stat_value": "TELUGU STATES",
            "accent": "#38BDF8",
            "camera_move": "crane_rise_wide",
            "cutaway_layer": "city_network",
            "hazard_highlight": "none",
            "payoff": "impact_summary",
            "narration": "ప్రయాణికులు, విద్యార్థులు మరియు స్థానిక వ్యాపారులపై రాబోయే నెలల్లో దీని మార్పు స్పష్టంగా కనిపిస్తుంది.",
        },
        {
            "role": "COST & SCALE",
            "badge": "SCALE VIEW",
            "headline": "Why Scale Matters",
            "caption": "చిన్న మార్పే పెద్ద ఫలితం ఇస్తుంది.",
            "stat_label": "SCOPE",
            "stat_value": "REGIONAL",
            "accent": "#818CF8",
            "camera_move": "zoom_out_context",
            "cutaway_layer": "system_diagram",
            "hazard_highlight": "budget_watch",
            "payoff": "scale_reveal",
            "narration": "ప్రణాళిక పరిధి పెద్దదయ్యే కొద్దీ నిర్వహణ ఖర్చు మరియు భద్రతా ప్రమాణాలు మరింత ముఖ్యమవుతాయి.",
        },
        {
            "role": "FAILURE CHECK",
            "badge": "SAFETY CHECK",
            "headline": "What If One Part Fails?",
            "caption": "భద్రత కోసం బ్యాకప్ వ్యవస్థ ఇదే.",
            "stat_label": "FAILSAFE",
            "stat_value": "PROTECTED",
            "accent": "#EF4444",
            "camera_move": "snap_zoom_out",
            "cutaway_layer": "safety_valve",
            "hazard_highlight": "thermal_or_failure_risk",
            "payoff": "failsafe_twist",
            "narration": "ఒక వేళ ప్రధాన వ్యవస్థలో సమస్య తలెత్తితే, నష్టాన్ని ఆపేందుకు ప్రత్యేక భద్రతా మరియు బ్యాకప్ ఏర్పాట్లు ఉంటాయి.",
        },
        {
            "role": "TIMELINE",
            "badge": "NEXT PHASE",
            "headline": "What Happens Next?",
            "caption": "రాబోయే నెలల్లో కీలక మైలురాళ్లు.",
            "stat_label": "HORIZON",
            "stat_value": "NEXT STEPS",
            "accent": "#FBBF24",
            "camera_move": "track_forward",
            "cutaway_layer": "milestone_rail",
            "hazard_highlight": "none",
            "payoff": "timeline_preview",
            "narration": "రాబోయే కొన్ని నెలల్లో అధికారిక నివేదికలు, తదుపరి దశ పనులు మరియు కొత్త మార్పులు బయటకు రానున్నాయి.",
        },
        {
            "role": "MYTH BUST",
            "badge": "SMART TAKEAWAY",
            "headline": "Watch Official Signals",
            "caption": "అధికారిక ప్రకటనలను మాత్రమే నమ్మండి.",
            "stat_label": "VERIFIED",
            "stat_value": "FACT FIRST",
            "accent": "#FB7185",
            "camera_move": "hold_focus_push",
            "cutaway_layer": "signal_filter",
            "hazard_highlight": "rumor_alert",
            "payoff": "twist_reveal",
            "narration": "ముఖ్య సూచన: పుకార్లను నమ్మకండి. ఎప్పుడూ అధికారిక ప్రకటనలు మరియు గడువులను మాత్రమే గమనించండి.",
        },
        {
            "role": "ASSEMBLY",
            "badge": "BIG PICTURE",
            "headline": "Everything Connects Here",
            "caption": "అన్ని విభాగాలు కలిస్తేనే పూర్తి విజయం.",
            "stat_label": "COMPLETE VIEW",
            "stat_value": "ALL LAYERS",
            "accent": "#34D399",
            "camera_move": "orbit_complete_180",
            "cutaway_layer": "assembly_overview",
            "hazard_highlight": "none",
            "payoff": "hero_resolution",
            "narration": f"మొత్తంగా చూస్తే {telugu_geo_line} అభివృద్ధి దిశలో ఇది ఒక కీలకమైన మలుపుగా మారే అవకాశం కనిపిస్తోంది.",
        },
    ]

    mid_needed = max(0, eff_beats - 2)
    selected_middle = middle_pool[:mid_needed]
    ordered = [hook_scene, *selected_middle, cta_scene]

    scenes: list[dict[str, Any]] = []
    for idx, item in enumerate(ordered, start=1):
        scene = dict(item)
        scene["index"] = idx
        scene["duration_sec"] = beat_duration
        scene["archetype"] = resolved_arch
        scenes.append(scene)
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

    archetype = classify_topic_archetype(selected)
    dur_target = resolve_duration_target(archetype, config)
    min_cut = float(sb_cfg.get("min_cut_seconds", 2.0))
    max_cut = float(sb_cfg.get("max_cut_seconds", 2.5))
    cut_sec = min(max(float(config.get("video_generator", {}).get("scene_duration_seconds", 2.4)), min_cut), max_cut)
    scenes = build_scene_plan(
        selected,
        cut_seconds=cut_sec,
        config=config,
        archetype=archetype,
        target_seconds=dur_target["target_seconds"],
        beat_count=dur_target["target_beats"],
    )

    geo_terms = ", ".join(selected.get("ap_ts_filter", {}).get("matched_strong_geo", [])[:6]) or "AP & TS"
    badge = _extract_region_badge(selected)
    total_target_sec = round(sum(s["duration_sec"] for s in scenes), 1)

    elapsed = 0.0
    beat_row_list: list[str] = []
    for s in scenes:
        start_t = elapsed
        end_t = elapsed + float(s["duration_sec"])
        elapsed = end_t
        beat_row_list.append(
            f"| {s['index']} | `{start_t:.1f}s - {end_t:.1f}s` | **{s['role']}** | "
            f"`{s['camera_move']}` / `{s['cutaway_layer']}` | `{s['hazard_highlight']}` | "
            f"`{s['payoff']}` | {s['caption']} |"
        )
    beat_rows = "\n".join(beat_row_list)

    markdown = f"""# Active Trend Skill — AP & TS YouTube Shorts Explainer

> **Auto-generated:** `{utc_now_iso()}`  
> **Source Mode:** `{trends_data.get('mode', 'unknown')}`  
> **Region Lock:** Andhra Pradesh (AP) & Telangana (TS) ONLY

## 1. Selected #1 Trend Brief
- **Title:** {selected.get('title', '')}
- **Archetype:** `{archetype}`
- **Badge:** `{badge}`
- **Matched AP/TS Signals:** {geo_terms}
- **Composite Score:** `{selected.get('composite_score', 0)}`
- **Velocity:** `{selected.get('views_per_hour', 0):,.1f}` views/hr | Like/View: `{selected.get('like_to_view_ratio', 0)*100:.2f}%` | Sub Velocity: `{selected.get('subscriber_velocity', 0):.4f}`
- **Source Video:** {selected.get('url', '')}

## 2. Dynamic Duration & 9:16 Pacing Rules
- **Canvas:** `1080x1920` (9:16 vertical, H.264, `yuv420p`, 30 fps)
- **Allowed Shorts Range:** **`{dur_target['min_seconds']}s – {dur_target['max_seconds']}s`** (strictly `< 180s`)
- **Archetype Target (`{archetype}`):** **`{dur_target['target_seconds']}s`** across **`{len(scenes)}` beats** (policy allows `6–15` beats)
- **Final Sync Rule:** Video renderer derives final timeline directly from generated/manual Telugu audio length, clamped safely to `[{dur_target['min_seconds']}s, {dur_target['max_seconds']}s]`
- **Planned Base Runtime:** `~{total_target_sec:.1f}s` (micro visual cut cadence: `{min_cut:.1f}s – {max_cut:.1f}s`)
- **Language Style:** {sb_cfg.get('language_style', 'Native Telugu Unicode script (తెలుగు లిపి) narration only — never Tenglish')}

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

## 5. Active Beat Sheet (`{len(scenes)}` Beats, Visual Cues)
| Beat | Time Window | Role | Camera / Cutaway Layer | Hazard Highlight | Payoff | Caption Burst |
| --- | --- | --- | --- | --- | --- | --- |
{beat_rows}

## 6. Thumbnail & Compliance Rules
- **Thumbnail:** `1280x720` (`< 2 MB`), max 3–5 bold words, unmistakable AP/TS badge, high color contrast.
- **Originality:** Synthesized original commentary + original HTML/SVG graphics; NO stolen broadcast footage or copyrighted music.
- **Fact Guardrail:** Never fabricate official quotes or claim unverified policy approvals; frame clearly as explainer/update summary.
"""

    write_text(out_file, markdown)
    logger.info(
        "Updated active trend skill at %s (archetype=%s, beats=%d, target=%ds) for topic: %s",
        out_file,
        archetype,
        len(scenes),
        dur_target["target_seconds"],
        selected.get("title", ""),
    )

    plan_file = runs_dir / "scene_plan.json"
    plan_payload = {
        "generated_at": utc_now_iso(),
        "selected_trend": selected,
        "archetype": archetype,
        "duration_policy": dur_target,
        "beat_count": len(scenes),
        "target_duration_seconds": dur_target["target_seconds"],
        "badge": badge,
        "cut_seconds": cut_sec,
        "scenes": scenes,
    }
    from modules.utils import write_json

    write_json(plan_file, plan_payload)
    return {"skill_path": str(out_file), "scene_plan_path": str(plan_file), "plan": plan_payload}
