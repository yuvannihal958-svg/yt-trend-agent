"""Stage 3: Headless 9:16 Video & Thumbnail Renderer (Playwright/Chromium + Gemini/edge-tts + ffmpeg)."""

from __future__ import annotations

import asyncio
import base64
import html
import math
import os
import re
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any

from modules.utils import (
    ensure_dir,
    get_logger,
    read_json,
    resolve_path,
    utc_now_iso,
    write_json,
)

logger = get_logger("video_generator")


def _find_binary(name: str) -> str:
    """Locate required CLI binary or raise an actionable error."""
    found = shutil.which(name)
    if not found:
        raise RuntimeError(
            f"Required binary '{name}' not found on PATH. "
            "Install ffmpeg (e.g. `apt-get install -y ffmpeg` on Ubuntu or `winget install Gyan.FFmpeg` on Windows)."
        )
    return found


def _build_scene_html(scene: dict[str, Any], total_scenes: int, topic_title: str, width: int, height: int) -> str:
    """Build crisp 1080x1920 kinetic explainer frame with safe zones and Telugu font stack."""
    idx = int(scene["index"])
    pct = round((idx / max(total_scenes, 1)) * 100, 1)
    accent = html.escape(scene.get("accent", "#00D4FF"))
    badge = html.escape(scene.get("badge", "AP & TS EXPLAINER"))
    role = html.escape(scene.get("role", "INSIGHT"))
    headline = html.escape(scene.get("headline", ""))
    caption = html.escape(scene.get("caption", ""))
    stat_label = html.escape(scene.get("stat_label", "UPDATE"))
    stat_value = html.escape(scene.get("stat_value", "LIVE"))
    safe_topic = html.escape(topic_title[:84])
    cam_cue = html.escape(str(scene.get("camera_move", "push_in")).replace("_", " ").upper())
    cutaway_cue = html.escape(str(scene.get("cutaway_layer", "full_hero")).replace("_", " ").upper())
    hazard = str(scene.get("hazard_highlight", "none"))
    hazard_html = (
        f'<span style="color:#fb923c;border-color:#fb923c66;">&#9888; {html.escape(hazard.replace("_", " ").upper())}</span>'
        if hazard and hazard.lower() != "none"
        else ""
    )
    cue_strip = f'<div style="display:flex;flex-wrap:wrap;gap:12px;font-size:21px;font-weight:700;letter-spacing:0.06em;color:#cbd5e1;"><span style="background:rgba(15,23,42,0.72);border:1px solid rgba(255,255,255,0.18);padding:8px 16px;border-radius:999px;">CAM: {cam_cue}</span><span style="background:rgba(15,23,42,0.72);border:1px solid rgba(255,255,255,0.18);padding:8px 16px;border-radius:999px;">LAYER: {cutaway_cue}</span>{hazard_html}</div>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    background:
      radial-gradient(circle at 20% 15%, {accent}33 0%, transparent 45%),
      radial-gradient(circle at 85% 75%, #0ea5e92b 0%, transparent 50%),
      linear-gradient(165deg, #050816 0%, #0b1224 48%, #070b18 100%);
    color: #f8fafc;
    font-family: 'Noto Sans Telugu', 'Nirmala UI', 'Gautami', 'Inter', 'Segoe UI', Arial, sans-serif;
    position: relative;
  }}
  .grid {{
    position: absolute;
    inset: 0;
    background-image:
      linear-gradient(rgba(255,255,255,0.04) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255,255,255,0.04) 1px, transparent 1px);
    background-size: 64px 64px;
    mask-image: linear-gradient(to bottom, rgba(0,0,0,0.6), rgba(0,0,0,0.1));
  }}
  .container {{
    position: relative;
    z-index: 2;
    width: 100%;
    height: 100%;
    /* Strict Shorts safe zones: top 140, right 140, bottom 360, left 72 */
    padding: 150px 140px 380px 72px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .top-bar {{
    display: flex;
    flex-direction: column;
    gap: 24px;
  }}
  .progress-track {{
    width: 100%;
    height: 10px;
    background: rgba(255,255,255,0.12);
    border-radius: 999px;
    overflow: hidden;
  }}
  .progress-fill {{
    width: {pct}%;
    height: 100%;
    background: linear-gradient(90deg, {accent}, #ffffff);
    border-radius: 999px;
  }}
  .badge-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }}
  .badge {{
    display: inline-flex;
    align-items: center;
    gap: 12px;
    background: {accent}22;
    border: 2px solid {accent};
    color: {accent};
    padding: 14px 26px;
    border-radius: 999px;
    font-size: 28px;
    font-weight: 800;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}
  .dot {{
    width: 14px;
    height: 14px;
    border-radius: 50%;
    background: {accent};
    box-shadow: 0 0 18px {accent};
  }}
  .step-chip {{
    font-size: 28px;
    font-weight: 700;
    color: #94a3b8;
    letter-spacing: 0.06em;
  }}
  .hero {{
    display: flex;
    flex-direction: column;
    gap: 34px;
    margin: auto 0;
  }}
  .role-label {{
    font-size: 30px;
    font-weight: 800;
    color: {accent};
    letter-spacing: 0.14em;
    text-transform: uppercase;
  }}
  .headline {{
    font-size: 86px;
    line-height: 1.08;
    font-weight: 900;
    letter-spacing: -0.02em;
    color: #ffffff;
    text-shadow: 0 10px 40px rgba(0,0,0,0.45);
    word-wrap: break-word;
  }}
  .stat-card {{
    background: rgba(15, 23, 42, 0.78);
    border: 2px solid {accent}88;
    border-left: 12px solid {accent};
    border-radius: 30px;
    padding: 36px 42px;
    box-shadow: 0 24px 60px rgba(0,0,0,0.45);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .stat-label {{
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 0.12em;
    color: #94a3b8;
    text-transform: uppercase;
  }}
  .stat-value {{
    font-size: 64px;
    font-weight: 900;
    color: #ffffff;
    letter-spacing: -0.01em;
  }}
  .caption-zone {{
    display: flex;
    flex-direction: column;
    gap: 24px;
  }}
  .caption-pill {{
    background: rgba(2, 6, 23, 0.88);
    border: 2px solid rgba(255,255,255,0.2);
    border-radius: 26px;
    padding: 28px 36px;
    font-size: 46px;
    font-weight: 800;
    line-height: 1.24;
    color: #ffd166;
    text-align: center;
    box-shadow: 0 16px 40px rgba(0,0,0,0.5);
  }}
  .topic-footer {{
    font-size: 25px;
    font-weight: 600;
    color: #cbd5e1;
    opacity: 0.85;
    line-height: 1.3;
    border-top: 1px solid rgba(255,255,255,0.12);
    padding-top: 18px;
  }}
</style>
</head>
<body>
  <div class="grid"></div>
  <div class="container">
    <div class="top-bar">
      <div class="progress-track"><div class="progress-fill"></div></div>
      <div class="badge-row">
        <div class="badge"><span class="dot"></span>{badge}</div>
        <div class="step-chip">{idx:02d} / {total_scenes:02d}</div>
      </div>
    </div>
    <div class="hero">
      <div class="role-label">{role}</div>
      <div class="headline">{headline}</div>
      <div class="stat-card">
        <div class="stat-label">{stat_label}</div>
        <div class="stat-value">{stat_value}</div>
      </div>
    </div>
    <div class="caption-zone">
      {cue_strip}
      <div class="caption-pill">{caption}</div>
      <div class="topic-footer">{safe_topic}</div>
    </div>
  </div>
</body>
</html>"""


def _build_thumbnail_html(plan: dict[str, Any], width: int, height: int) -> str:
    """Build bold 1280x720 high-contrast thumbnail HTML for YouTube."""
    trend = plan.get("selected_trend", {})
    badge = html.escape(plan.get("badge", "AP & TS EXPLAINER"))
    raw_title = (trend.get("title") or "AP & TS Update").split("|")[0].strip()
    words = raw_title.split()[:6]
    dangling = {"new", "the", "a", "an", "and", "or", "for", "of", "in", "on", "to", "with", "at", "by", "from"}
    # Keep concise noun phrase (3-6 words) without stopping on a dangling modifier
    picked = words[:5] if len(words) > 5 else words
    if len(words) > 5 and picked[-1].lower() in dangling:
        picked = words[:6]
    while len(picked) > 3 and picked[-1].lower() in dangling:
        picked.pop()
    short_hook = html.escape(" ".join(picked).upper())
    sub_hook = html.escape("EXPLAINED IN 45 SEC")
    vph = int(round(trend.get("views_per_hour", 0)))
    metric = f"{vph:,} VIEWS/HR" if vph > 0 else "BREAKING UPDATE"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    background:
      radial-gradient(circle at 82% 28%, #ff4d4d55 0%, transparent 45%),
      radial-gradient(circle at 18% 85%, #00d4ff44 0%, transparent 48%),
      linear-gradient(135deg, #040712 0%, #0f172a 55%, #0b1120 100%);
    color: #fff;
    font-family: 'Noto Sans Telugu', 'Nirmala UI', 'Inter', 'Segoe UI', Arial, sans-serif;
    padding: 58px 66px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    position: relative;
  }}
  .stripe {{
    position: absolute;
    right: -80px;
    top: 0;
    bottom: 0;
    width: 300px;
    background: linear-gradient(180deg, #ff4d4d, #f59e0b);
    transform: skewX(-12deg);
    opacity: 0.92;
  }}
  .badge {{
    position: relative;
    z-index: 2;
    align-self: flex-start;
    background: #ffd166;
    color: #020617;
    font-size: 28px;
    font-weight: 900;
    padding: 12px 26px;
    border-radius: 12px;
    letter-spacing: 0.08em;
    text-transform: uppercase;
  }}
  .title-wrap {{
    position: relative;
    z-index: 2;
    max-width: 900px;
    display: flex;
    flex-direction: column;
    gap: 18px;
  }}
  .main-title {{
    font-size: 86px;
    line-height: 1.02;
    font-weight: 900;
    text-shadow: 0 10px 34px rgba(0,0,0,0.65);
  }}
  .sub-title {{
    font-size: 40px;
    font-weight: 900;
    color: #38bdf8;
    letter-spacing: 0.06em;
  }}
  .footer {{
    position: relative;
    z-index: 2;
    display: flex;
    align-items: center;
    gap: 24px;
    font-size: 26px;
    font-weight: 800;
    color: #e2e8f0;
  }}
  .pill {{
    background: rgba(255,255,255,0.14);
    border: 2px solid rgba(255,255,255,0.35);
    padding: 10px 22px;
    border-radius: 999px;
  }}
</style>
</head>
<body>
  <div class="stripe"></div>
  <div class="badge">{badge}</div>
  <div class="title-wrap">
    <div class="main-title">{short_hook}</div>
    <div class="sub-title">{sub_hook}</div>
  </div>
  <div class="footer">
    <div class="pill">{html.escape(metric)}</div>
    <div class="pill">DAILY 3 PM IST</div>
  </div>
</body>
</html>"""


def _synthesize_fallback_wav(output_wav: Path, duration_seconds: float, sample_rate: int = 24000) -> Path:
    """Create a clean, soft ambient chord WAV locally when offline TTS is unavailable."""
    ensure_dir(output_wav.parent)
    total_frames = max(int(duration_seconds * sample_rate), sample_rate)
    freqs = (220.0, 277.18, 329.63)  # Soft A-major ambient bed
    amplitude = 0.045
    with wave.open(str(output_wav), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_frames):
            t = i / sample_rate
            env = 0.65 + 0.35 * math.sin(2.0 * math.pi * 0.25 * t)
            fade_in = min(t / 0.4, 1.0)
            fade_out = min((duration_seconds - t) / 0.6, 1.0)
            sample = sum(math.sin(2.0 * math.pi * f * t) for f in freqs) / len(freqs)
            val = int(max(-1.0, min(1.0, sample * amplitude * env * max(fade_in, 0.0) * max(fade_out, 0.0))) * 32767)
            frames += struct.pack("<h", val)
        wf.writeframes(bytes(frames))
    return output_wav


GEMINI_TTS_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
MANUAL_AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".ogg", ".flac")
TELUGU_CHAR_RE = re.compile(r"[\u0C00-\u0C7F]")
LATIN_LETTER_RE = re.compile(r"[A-Za-z]")


def validate_telugu_script(text: str) -> tuple[bool, str]:
    """Verify narration is strictly native Telugu Unicode script (తెలుగు లిపి) with zero Latin letters."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False, "Narration text is empty."
    latin_hits = LATIN_LETTER_RE.findall(cleaned)
    if latin_hits:
        sample = "".join(latin_hits[:12])
        return False, (
            f"Narration contains disallowed Latin/Tenglish characters (sample='{sample}'). "
            "All TTS narration must use native Telugu Unicode script (తెలుగు లిపి) only."
        )
    telugu_count = len(TELUGU_CHAR_RE.findall(cleaned))
    if telugu_count < 5:
        return False, (
            f"Narration contains only {telugu_count} Telugu Unicode characters; "
            "expected native Telugu script (తెలుగు లిపి)."
        )
    return True, "ok"


def _rewrite_to_telugu_script_via_gemini(
    text: str,
    api_key: str,
    model: str = "gemini-2.5-flash",
    timeout_seconds: int = 45,
) -> str:
    """Convert any Tenglish/English narration text into pure native Telugu Unicode script via Gemini."""
    import requests

    url = f"{GEMINI_TTS_BASE_URL}/{model}:generateContent"
    prompt = (
        "Rewrite the following short-video narration into natural, engaging, spoken Telugu "
        "using ONLY native Telugu Unicode script (తెలుగు లిపి). "
        "STRICT RULES:\n"
        "- Do NOT use any English words or Latin letters (A-Z, a-z) anywhere.\n"
        "- Do NOT transliterate Telugu into English letters (no Tenglish).\n"
        "- Keep numbers, spaces, and basic punctuation only where helpful.\n"
        "- Return ONLY the final spoken Telugu narration text, with no quotes or explanation.\n\n"
        f"INPUT:\n{text.strip()}"
    )
    resp = requests.post(
        url,
        headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=timeout_seconds,
    )
    if resp.status_code != 200:
        safe_err = resp.text.replace(api_key, "***")[:300] if api_key else resp.text[:300]
        raise RuntimeError(f"Gemini Telugu rewrite HTTP {resp.status_code}: {safe_err}")

    candidates = resp.json().get("candidates") or []
    for cand in candidates:
        parts = ((cand.get("content") or {}).get("parts")) or []
        for part in parts:
            if isinstance(part.get("text"), str) and part["text"].strip():
                return part["text"].strip()
    raise RuntimeError("Gemini Telugu rewrite returned empty text.")


def ensure_telugu_script_narration(
    narration_text: str,
    vg_cfg: dict[str, Any],
    dry_run: bool = False,
) -> str:
    """Ensure narration sent to TTS is strictly native Telugu Unicode script (never Tenglish)."""
    if not bool(vg_cfg.get("enforce_telugu_script_tts", True)):
        return (narration_text or "").strip()

    is_valid, reason = validate_telugu_script(narration_text)
    if is_valid:
        return narration_text.strip()

    gemini_key = _clean_env_secret("GEMINI_API_KEY") or _clean_env_secret("GOOGLE_AI_API_KEY")
    text_model = os.getenv("GEMINI_TEXT_MODEL", "").strip() or str(
        vg_cfg.get("gemini_text_model", "gemini-2.5-flash")
    )
    if not dry_run and gemini_key:
        logger.warning("Non-Telugu narration detected (%s); rewriting to native Telugu script via %s...", reason, text_model)
        rewritten = _rewrite_to_telugu_script_via_gemini(
            narration_text,
            api_key=gemini_key,
            model=text_model,
        )
        ok_after, reason_after = validate_telugu_script(rewritten)
        if ok_after:
            logger.info("Successfully converted narration to pure native Telugu Unicode script.")
            return rewritten
        raise ValueError(f"Gemini Telugu conversion failed validation: {reason_after}")

    raise ValueError(reason)


def _clean_env_secret(name: str) -> str:
    """Read an environment variable and strip accidental whitespace/newlines/quotes."""
    raw = re.sub(r"\s+", "", os.getenv(name, ""))
    if len(raw) >= 2 and ((raw[0] == '"' and raw[-1] == '"') or (raw[0] == "'" and raw[-1] == "'")):
        raw = raw[1:-1]
    return raw


def _resolve_manual_audio(audio_dir: Path, vg_cfg: dict[str, Any]) -> Path | None:
    """Locate an optional manually supplied voiceover file for the current run."""
    configured = (
        os.getenv("MANUAL_AUDIO_PATH", "").strip()
        or str(vg_cfg.get("manual_audio_path") or "").strip()
    )
    if configured:
        candidate = resolve_path(configured)
        if candidate.exists() and candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
        logger.warning(
            "MANUAL_AUDIO_PATH '%s' does not exist or is empty; falling back to TTS.",
            candidate,
        )

    for ext in MANUAL_AUDIO_EXTENSIONS:
        auto_file = audio_dir / f"manual{ext}"
        if auto_file.exists() and auto_file.is_file() and auto_file.stat().st_size > 0:
            return auto_file
    return None


def _parse_pcm_sample_rate(mime_type: str, default_rate: int = 24000) -> int:
    """Extract PCM sample rate from mimeType like `audio/pcm;rate=24000`."""
    match = re.search(r"rate=(\d+)", mime_type or "", flags=re.IGNORECASE)
    if match:
        try:
            rate = int(match.group(1))
            if 8000 <= rate <= 96000:
                return rate
        except ValueError:
            pass
    return default_rate


def _write_pcm_to_wav(pcm_bytes: bytes, out_wav: Path, sample_rate: int = 24000, channels: int = 1) -> Path:
    """Wrap raw 16-bit signed little-endian PCM bytes into a playable WAV file."""
    ensure_dir(out_wav.parent)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return out_wav


def _build_gemini_tts_payload(text: str, voice_name: str, style_prompt: str = "") -> dict[str, Any]:
    """Build Gemini REST `generateContent` payload requesting native Telugu audio output."""
    default_rule = (
        "Read the following script purely in natural spoken Telugu (తెలుగు లిపి). "
        "Maintain crisp, engaging vertical-short pacing with authentic Telugu pronunciation."
    )
    effective_style = style_prompt.strip() or default_rule
    spoken_text = f"{effective_style}\n\n{text.strip()}"
    return {
        "contents": [{"parts": [{"text": spoken_text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": voice_name,
                    }
                }
            },
        },
    }


def _extract_gemini_audio(response_json: dict[str, Any]) -> tuple[bytes, str]:
    """Extract decoded audio bytes and mimeType from a Gemini TTS REST JSON response."""
    candidates = response_json.get("candidates") or []
    for cand in candidates:
        parts = ((cand.get("content") or {}).get("parts")) or []
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data"):
                mime_type = str(inline.get("mimeType") or inline.get("mime_type") or "audio/pcm;rate=24000")
                return base64.b64decode(inline["data"]), mime_type
    raise RuntimeError("Gemini TTS response contained no inline audio data.")


def _generate_gemini_tts(
    text: str,
    api_key: str,
    model: str,
    voice_name: str,
    audio_dir: Path,
    style_prompt: str = "",
    timeout_seconds: int = 90,
) -> Path:
    """Call Google AI Studio / Gemini TTS REST API and save output audio to audio_dir."""
    import requests

    url = f"{GEMINI_TTS_BASE_URL}/{model}:generateContent"
    payload = _build_gemini_tts_payload(text=text, voice_name=voice_name, style_prompt=style_prompt)
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout_seconds)
    if resp.status_code != 200:
        safe_err = resp.text.replace(api_key, "***")[:400] if api_key else resp.text[:400]
        raise RuntimeError(f"Gemini TTS HTTP {resp.status_code} ({model}/{voice_name}): {safe_err}")

    audio_bytes, mime_type = _extract_gemini_audio(resp.json())
    mime_lower = mime_type.lower()
    if "pcm" in mime_lower or "l16" in mime_lower:
        out_path = audio_dir / "voiceover_gemini.wav"
        sample_rate = _parse_pcm_sample_rate(mime_type, default_rate=24000)
        return _write_pcm_to_wav(audio_bytes, out_path, sample_rate=sample_rate)

    if "mpeg" in mime_lower or "mp3" in mime_lower:
        ext = ".mp3"
    elif "ogg" in mime_lower:
        ext = ".ogg"
    else:
        ext = ".wav"
    out_path = audio_dir / f"voiceover_gemini{ext}"
    ensure_dir(audio_dir)
    out_path.write_bytes(audio_bytes)
    return out_path


async def _generate_edge_tts_async(text: str, voice: str, rate: str, out_mp3: Path) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_mp3))


def _generate_audio(
    narration_text: str,
    target_duration: float,
    audio_dir: Path,
    vg_cfg: dict[str, Any],
    dry_run: bool,
) -> tuple[Path, str]:
    """Resolve run audio: manual file -> Gemini TTS ('Tavi') -> edge-tts -> local ambient WAV."""
    ensure_dir(audio_dir)

    # 1. Manual audio override takes top priority if provided for this run.
    manual_audio = _resolve_manual_audio(audio_dir, vg_cfg)
    if manual_audio is not None:
        logger.info("Using manual voiceover file override: %s", manual_audio)
        return manual_audio, f"manual_file:{manual_audio.name}"

    enable_tts = bool(vg_cfg.get("enable_tts", True))
    provider = (os.getenv("TTS_PROVIDER", "").strip() or str(vg_cfg.get("tts_provider", "auto"))).lower()
    gemini_key = _clean_env_secret("GEMINI_API_KEY") or _clean_env_secret("GOOGLE_AI_API_KEY")
    gemini_model = os.getenv("GEMINI_TTS_MODEL", "").strip() or str(
        vg_cfg.get("gemini_tts_model", "gemini-3.8-flash-tts")
    )
    gemini_voice = os.getenv("GEMINI_TTS_VOICE", "").strip() or str(
        vg_cfg.get("gemini_tts_voice", "Tavi")
    )
    gemini_style = os.getenv("GEMINI_TTS_STYLE", "").strip() or str(
        vg_cfg.get("gemini_tts_style", "")
    )

    if enable_tts and not dry_run:
        # Strict gate: ALL narration passed to Gemini TTS or edge-tts MUST be pure native Telugu Unicode script.
        narration_text = ensure_telugu_script_narration(narration_text, vg_cfg=vg_cfg, dry_run=dry_run)

        # 2. Google AI Studio / Gemini TTS (default voice: "Tavi").
        if provider in {"auto", "gemini"} and gemini_key:
            try:
                out_gemini = _generate_gemini_tts(
                    text=narration_text,
                    api_key=gemini_key,
                    model=gemini_model,
                    voice_name=gemini_voice,
                    audio_dir=audio_dir,
                    style_prompt=gemini_style,
                    timeout_seconds=int(vg_cfg.get("gemini_tts_timeout_seconds", 90)),
                )
                if out_gemini.exists() and out_gemini.stat().st_size > 1000:
                    logger.info(
                        "Generated Gemini TTS voiceover (model=%s, voice=%s): %s",
                        gemini_model,
                        gemini_voice,
                        out_gemini,
                    )
                    return out_gemini, f"gemini-tts:{gemini_model}:{gemini_voice}"
            except Exception as exc:
                logger.warning(
                    "Gemini TTS (%s/%s) failed (%s); falling back cleanly to edge-tts.",
                    gemini_model,
                    gemini_voice,
                    exc,
                )
        elif provider == "gemini" and not gemini_key:
            logger.warning(
                "TTS_PROVIDER=gemini requested but GEMINI_API_KEY is missing; falling back cleanly to edge-tts."
            )

        # 3. Free edge-tts fallback using native Telugu neural voice (`te-IN-MohanNeural` by default).
        if provider in {"auto", "gemini", "edge", "edge-tts"}:
            try:
                voice = vg_cfg.get("tts_voice_te_in", "te-IN-MohanNeural")
                rate = vg_cfg.get("tts_rate", "+12%")
                out_mp3 = audio_dir / "voiceover.mp3"
                asyncio.run(_generate_edge_tts_async(narration_text, voice, rate, out_mp3))
                if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                    logger.info("Generated edge-tts voiceover (%s): %s", voice, out_mp3)
                    return out_mp3, f"edge-tts:{voice}"
            except Exception as exc:
                logger.warning("edge-tts voiceover failed (%s); falling back to local ambient WAV.", exc)

    # 4. Offline / dry-run ambient WAV fallback.
    out_wav = audio_dir / "ambient_bed.wav"
    _synthesize_fallback_wav(out_wav, target_duration)
    mode_label = "local_synth_wav_dry_run" if dry_run else "local_synth_wav_fallback"
    logger.info("Generated audio bed (%s): %s", mode_label, out_wav)
    return out_wav, mode_label


def _probe_media_duration(ffprobe_bin: str, media_path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(proc.stdout.strip())


def _probe_video_stream(ffprobe_bin: str, video_path: Path) -> dict[str, Any]:
    """Validate rendered video stream codec, dimensions, pixel format, and duration."""
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,pix_fmt,width,height,r_frame_rate",
        "-show_entries",
        "format=duration,size",
        "-of",
        "json",
        str(video_path),
    ]
    import json

    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def _render_frames_with_playwright(
    scenes: list[dict[str, Any]],
    topic_title: str,
    plan: dict[str, Any],
    frames_dir: Path,
    thumbnail_path: Path,
    vg_cfg: dict[str, Any],
) -> list[Path]:
    """Render 1080x1920 scene PNGs and 1280x720 thumbnail using headless Chromium."""
    from playwright.sync_api import sync_playwright

    width = int(vg_cfg.get("width", 1080))
    height = int(vg_cfg.get("height", 1920))
    t_width = int(vg_cfg.get("thumbnail_width", 1280))
    t_height = int(vg_cfg.get("thumbnail_height", 720))

    ensure_dir(frames_dir)
    frame_paths: list[Path] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # Render 9:16 vertical storyboard frames
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            for scene in scenes:
                html_doc = _build_scene_html(scene, len(scenes), topic_title, width, height)
                page.set_content(html_doc, wait_until="load")
                out_png = frames_dir / f"scene_{int(scene['index']):02d}.png"
                page.screenshot(path=str(out_png), type="png")
                frame_paths.append(out_png)
            page.close()

            # Render 16:9 YouTube custom thumbnail (1280x720)
            thumb_page = browser.new_page(viewport={"width": t_width, "height": t_height}, device_scale_factor=1)
            thumb_html = _build_thumbnail_html(plan, t_width, t_height)
            thumb_page.set_content(thumb_html, wait_until="load")
            ensure_dir(thumbnail_path.parent)
            thumb_page.screenshot(path=str(thumbnail_path), type="png")
            thumb_page.close()
        finally:
            browser.close()

    # Ensure thumbnail obeys YouTube 2 MB limit
    max_bytes = int(vg_cfg.get("thumbnail_max_bytes", 2097152))
    if thumbnail_path.stat().st_size > max_bytes:
        from PIL import Image

        with Image.open(thumbnail_path) as img:
            img.convert("RGB").quantize(colors=256).save(thumbnail_path, format="PNG", optimize=True)

    logger.info("Rendered %d Chromium scene frames and thumbnail %s.", len(frame_paths), thumbnail_path)
    return frame_paths


def compute_synced_timeline(
    audio_duration: float,
    num_scenes: int,
    duration_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Derive a final Shorts timeline duration strictly clamped to [min_seconds, max_seconds].

    - Keeps final video strictly within [60, 178] seconds (< 180s for YouTube Shorts).
    - Syncs beat durations evenly to the resolved final timeline.
    - Applies gentle audio-aware pacing: pads short audio to min_seconds, or gently speeds up
      slightly long audio (up to max_audio_tempo, default 1.35x) so Tavi's voiceover completes.
    """
    policy = duration_policy or {}
    min_sec = float(policy.get("min_seconds", 60.0))
    max_sec = min(float(policy.get("max_seconds", 178.0)), 178.0)
    max_tempo = float(policy.get("max_audio_tempo", 1.35))
    raw_audio = max(float(audio_duration), 0.1)
    safe_scenes = max(int(num_scenes), 1)

    pad_audio = False
    trim_audio = False
    audio_tempo = 1.0
    pacing_mode = "exact_audio_sync"

    if raw_audio < min_sec:
        final_duration = min_sec
        pad_audio = True
        pacing_mode = "padded_to_min_seconds"
    elif raw_audio > max_sec:
        needed_tempo = raw_audio / max_sec
        final_duration = max_sec
        if needed_tempo <= max_tempo:
            audio_tempo = round(needed_tempo, 4)
            pacing_mode = "gentle_atempo_to_max_seconds"
        else:
            audio_tempo = round(max_tempo, 4)
            trim_audio = True
            pacing_mode = "capped_at_max_seconds_with_tempo"
    else:
        final_duration = raw_audio

    per_beat = final_duration / safe_scenes
    beat_durations = [round(per_beat, 3) for _ in range(safe_scenes)]
    # Fix floating-point rounding drift on the final beat so sum == final_duration exactly.
    drift = round(final_duration - sum(beat_durations), 3)
    beat_durations[-1] = round(beat_durations[-1] + drift, 3)

    return {
        "raw_audio_duration_seconds": round(raw_audio, 3),
        "final_duration_seconds": round(final_duration, 3),
        "min_seconds": min_sec,
        "max_seconds": max_sec,
        "audio_tempo_factor": audio_tempo,
        "pad_audio": pad_audio,
        "trim_audio": trim_audio,
        "pacing_mode": pacing_mode,
        "beat_durations": beat_durations,
    }


def _assemble_video_ffmpeg(
    ffmpeg_bin: str,
    frame_paths: list[Path],
    audio_path: Path,
    beat_durations: list[float],
    final_duration: float,
    output_video: Path,
    vg_cfg: dict[str, Any],
    audio_tempo: float = 1.0,
    pad_audio: bool = False,
) -> None:
    """Assemble scene PNGs + audio-synced pacing into 1080x1920 H.264 yuv420p MP4 via ffmpeg."""
    ensure_dir(output_video.parent)
    width = int(vg_cfg.get("width", 1080))
    height = int(vg_cfg.get("height", 1920))
    fps = int(vg_cfg.get("fps", 30))
    crf = str(vg_cfg.get("crf", 21))
    preset = str(vg_cfg.get("preset", "veryfast"))
    codec = str(vg_cfg.get("codec", "libx264"))
    pix_fmt = str(vg_cfg.get("pixel_format", "yuv420p"))
    audio_codec = str(vg_cfg.get("audio_codec", "aac"))
    audio_bitrate = str(vg_cfg.get("audio_bitrate", "128k"))

    concat_file = output_video.parent / "frames" / "concat_list.txt"
    lines: list[str] = []
    for fp, dur in zip(frame_paths, beat_durations):
        safe_fp = fp.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{safe_fp}'")
        lines.append(f"duration {max(dur, 0.5):.3f}")
    # Repeat final frame per ffmpeg concat demuxer specification
    last_fp = frame_paths[-1].resolve().as_posix().replace("'", "'\\''")
    lines.append(f"file '{last_fp}'")
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,format={pix_fmt}"
    af_filters: list[str] = []
    if audio_tempo and abs(audio_tempo - 1.0) > 0.005:
        af_filters.append(f"atempo={audio_tempo:.4f}")
    if pad_audio:
        af_filters.append(f"apad=whole_dur={final_duration:.3f}")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-i",
        str(audio_path),
        "-vf",
        vf,
    ]
    if af_filters:
        cmd.extend(["-af", ",".join(af_filters)])
    cmd.extend(
        [
            "-t",
            f"{final_duration:.3f}",
            "-r",
            str(fps),
            "-c:v",
            codec,
            "-preset",
            preset,
            "-crf",
            crf,
            "-pix_fmt",
            pix_fmt,
            "-c:a",
            audio_codec,
            "-b:a",
            audio_bitrate,
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed (exit {proc.returncode}): {proc.stderr[-1000:]}")
    logger.info("Assembled H.264 yuv420p Short (%.2fs): %s", final_duration, output_video)


def run_video_generator(
    config: dict[str, Any],
    dry_run: bool = False,
    scene_plan_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 3: render audio-synced 60-178s output.mp4 (1080x1920 H.264 yuv420p) and thumbnail.png."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    vg_cfg = config.get("video_generator", {})
    dur_policy = config.get("duration_policy", {})
    plan_file = scene_plan_path or (runs_dir / "scene_plan.json")
    output_video = resolve_path(vg_cfg.get("output_video", "runs/latest/output.mp4"))
    output_thumbnail = resolve_path(vg_cfg.get("output_thumbnail", "runs/latest/thumbnail.png"))
    frames_dir = runs_dir / "frames"
    audio_dir = runs_dir / "audio"

    ffmpeg_bin = _find_binary("ffmpeg")
    ffprobe_bin = _find_binary("ffprobe")

    plan = read_json(plan_file)
    scenes = plan.get("scenes", [])
    if not scenes:
        raise RuntimeError(f"No scenes found in {plan_file}. Run skill_builder first.")
    topic_title = plan.get("selected_trend", {}).get("title", "AP & TS Update")
    archetype = str(plan.get("archetype") or dur_policy.get("default_archetype", "ap_ts_explainer"))
    target_duration = float(
        plan.get("target_duration_seconds")
        or dur_policy.get("archetypes", {}).get(archetype, {}).get("target_seconds")
        or dur_policy.get("min_seconds", 60.0)
    )
    narration = " ".join(s.get("narration", "") for s in scenes).strip()

    if _resolve_manual_audio(audio_dir, vg_cfg) is None:
        narration = ensure_telugu_script_narration(narration, vg_cfg=vg_cfg, dry_run=dry_run)

    # Dry-run synthesizes a compact audio bed to stay fast; timeline still scales cleanly to [min_seconds, max_seconds].
    synth_duration = min(target_duration, 12.0) if dry_run else target_duration
    audio_path, audio_source = _generate_audio(
        narration_text=narration,
        target_duration=synth_duration,
        audio_dir=audio_dir,
        vg_cfg=vg_cfg,
        dry_run=dry_run,
    )

    try:
        raw_audio_duration = _probe_media_duration(ffprobe_bin, audio_path)
    except Exception:
        raw_audio_duration = synth_duration

    timeline = compute_synced_timeline(
        audio_duration=raw_audio_duration,
        num_scenes=len(scenes),
        duration_policy=dur_policy,
    )
    logger.info(
        "Synced timeline | archetype=%s | beats=%d | raw_audio=%.2fs | final=%.2fs | mode=%s | tempo=%.2fx",
        archetype,
        len(scenes),
        timeline["raw_audio_duration_seconds"],
        timeline["final_duration_seconds"],
        timeline["pacing_mode"],
        timeline["audio_tempo_factor"],
    )

    frame_paths = _render_frames_with_playwright(
        scenes=scenes,
        topic_title=topic_title,
        plan=plan,
        frames_dir=frames_dir,
        thumbnail_path=output_thumbnail,
        vg_cfg=vg_cfg,
    )

    _assemble_video_ffmpeg(
        ffmpeg_bin=ffmpeg_bin,
        frame_paths=frame_paths,
        audio_path=audio_path,
        beat_durations=timeline["beat_durations"],
        final_duration=timeline["final_duration_seconds"],
        output_video=output_video,
        vg_cfg=vg_cfg,
        audio_tempo=timeline["audio_tempo_factor"],
        pad_audio=timeline["pad_audio"],
    )

    probe = _probe_video_stream(ffprobe_bin, output_video)
    stream = (probe.get("streams") or [{}])[0]
    fmt = probe.get("format") or {}

    actual_dur = round(float(fmt.get("duration", 0.0)), 3)
    manifest = {
        "generated_at": utc_now_iso(),
        "mode": "dry_run" if dry_run else "live",
        "archetype": archetype,
        "output_video": str(output_video),
        "output_thumbnail": str(output_thumbnail),
        "audio_source": audio_source,
        "scene_count": len(scenes),
        "raw_audio_duration_seconds": timeline["raw_audio_duration_seconds"],
        "final_duration_seconds": timeline["final_duration_seconds"],
        "audio_tempo_factor": timeline["audio_tempo_factor"],
        "pacing_mode": timeline["pacing_mode"],
        "beat_durations": timeline["beat_durations"],
        "duration_policy": {
            "min_seconds": timeline["min_seconds"],
            "max_seconds": timeline["max_seconds"],
        },
        "video_codec": stream.get("codec_name"),
        "pixel_format": stream.get("pix_fmt"),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "duration_seconds": actual_dur,
        "video_size_bytes": int(fmt.get("size", output_video.stat().st_size)),
        "thumbnail_size_bytes": int(output_thumbnail.stat().st_size),
    }

    manifest_path = runs_dir / "render_manifest.json"
    write_json(manifest_path, manifest)

    # Hard verification of requested encoding & Shorts duration specs (<180s)
    if manifest["width"] != 1080 or manifest["height"] != 1920:
        raise RuntimeError(f"Expected 1080x1920 video, got {manifest['width']}x{manifest['height']}")
    if manifest["video_codec"] != "h264" or manifest["pixel_format"] != "yuv420p":
        raise RuntimeError(
            f"Expected H.264/yuv420p, got {manifest['video_codec']}/{manifest['pixel_format']}"
        )
    if manifest["duration_seconds"] >= 180.0:
        raise RuntimeError(f"Video duration {manifest['duration_seconds']}s exceeds YouTube Shorts 180s limit!")

    logger.info(
        "Validated Short: %dx%d %s/%s, %.2fs (archetype=%s), %.2f MB | Thumb: %d bytes",
        manifest["width"],
        manifest["height"],
        manifest["video_codec"],
        manifest["pixel_format"],
        manifest["duration_seconds"],
        archetype,
        manifest["video_size_bytes"] / (1024 * 1024),
        manifest["thumbnail_size_bytes"],
    )
    return manifest
