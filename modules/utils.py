"""Shared helpers for configuration, logging, I/O, and strict AP/TS filtering."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.json"

# Telugu Unicode block (U+0C00 to U+0C7F)
TELUGU_CHAR_RE = re.compile(r"[\u0C00-\u0C7F]")
WORD_BOUNDARY_RE = re.compile(r"[^\w\u0C00-\u0C7F]+", re.UNICODE)


def load_env_if_available() -> None:
    """Load local .env file if python-dotenv is installed; never fail if missing."""
    try:
        from dotenv import load_dotenv

        env_path = PROJECT_ROOT / ".env"
        if env_path.exists():
            load_dotenv(env_path, override=False)
    except ImportError:
        pass


def get_logger(name: str) -> logging.Logger:
    """Create a structured, CI-friendly console logger."""
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load JSON configuration file from workspace root or supplied path."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def resolve_path(relative_or_abs: str | Path) -> Path:
    """Resolve a path relative to project root when not already absolute."""
    path = Path(relative_or_abs)
    return path if path.is_absolute() else (PROJECT_ROOT / path)


def ensure_dir(path: str | Path) -> Path:
    """Create directory (and parents) if needed and return the Path."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path: str | Path) -> Any:
    """Read UTF-8 JSON file."""
    with Path(path).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str | Path, data: Any) -> Path:
    """Write UTF-8 JSON file cleanly with parent directory creation."""
    p = Path(path)
    ensure_dir(p.parent)
    with p.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return p


def write_text(path: str | Path, content: str) -> Path:
    """Write UTF-8 text file cleanly with parent directory creation."""
    p = Path(path)
    ensure_dir(p.parent)
    with p.open("w", encoding="utf-8") as fh:
        fh.write(content)
    return p


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_bool_env(name: str, default: bool = False) -> bool:
    """Parse boolean environment variable safely."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _contains_phrase(text_lower: str, padded_text: str, phrase: str) -> bool:
    """Match multi-word phrases directly and short tokens on word boundaries."""
    p = phrase.strip().lower()
    if not p:
        return False
    if " " in p or "-" in p or "&" in p:
        return p in text_lower
    # Boundary match prevents false positives like "ap" inside "apple" or "ts" inside "cats"
    if len(p) <= 3:
        return f" {p} " in padded_text
    return re.search(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", text_lower) is not None


def evaluate_ap_ts_relevance(
    title: str,
    description: str,
    tags: list[str] | None,
    channel_title: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Strictly evaluate whether a topic belongs to Andhra Pradesh or Telangana.

    Returns a structured verdict with score, matched terms, Telugu script flag,
    accepted boolean, and explicit rejection reason when rejected.
    """
    ts_cfg = config.get("trend_scanner", {})
    kw_cfg = ts_cfg.get("ap_ts_keywords", {})
    exclusions = ts_cfg.get("non_ap_ts_exclusion_keywords", [])
    min_score = float(ts_cfg.get("min_ap_ts_score", 2.0))

    combined = " ".join(
        [
            title or "",
            description or "",
            " ".join(tags or []),
            channel_title or "",
        ]
    )
    text_lower = combined.lower()
    padded_text = f" {WORD_BOUNDARY_RE.sub(' ', text_lower)} "

    has_telugu_script = bool(TELUGU_CHAR_RE.search(combined))
    telugu_char_count = len(TELUGU_CHAR_RE.findall(combined))

    matched_strong: list[str] = []
    for kw in kw_cfg.get("strong_geo", []):
        if _contains_phrase(text_lower, padded_text, kw):
            matched_strong.append(kw)

    matched_regional: list[str] = []
    for kw in kw_cfg.get("regional_tokens", []):
        if _contains_phrase(text_lower, padded_text, kw):
            matched_regional.append(kw)

    matched_language: list[str] = []
    for kw in kw_cfg.get("language_markers", []):
        if _contains_phrase(text_lower, padded_text, kw):
            matched_language.append(kw)

    matched_exclusions: list[str] = []
    for kw in exclusions:
        if _contains_phrase(text_lower, padded_text, kw):
            matched_exclusions.append(kw)

    score = 0.0
    score += min(len(matched_strong), 4) * 2.5
    score += min(len(matched_regional), 3) * 1.5
    score += min(len(matched_language), 3) * 1.0
    if has_telugu_script:
        score += 3.0 if telugu_char_count >= 4 else 1.5

    # Strong negative penalty for purely non-AP/TS regions without AP/TS geo anchor
    has_ap_ts_anchor = bool(matched_strong) or has_telugu_script or ("telugu" in matched_regional) or ("andhra" in matched_regional)
    if matched_exclusions and not matched_strong and not has_telugu_script:
        score -= 5.0 * min(len(matched_exclusions), 2)
    elif matched_exclusions and not has_ap_ts_anchor:
        score -= 3.0

    # Strict acceptance rule: must meet score threshold AND carry at least one concrete AP/TS signal
    accepted = True
    rejection_reason: str | None = None

    if matched_exclusions and not matched_strong and not has_telugu_script and "telugu" not in matched_regional:
        accepted = False
        rejection_reason = (
            f"Non-AP/TS region signal detected ({', '.join(matched_exclusions[:3])}) "
            "without Andhra Pradesh / Telangana / Telugu anchor."
        )
    elif score < min_score or not (matched_strong or has_telugu_script or matched_regional):
        accepted = False
        rejection_reason = (
            f"Insufficient AP/TS relevance score ({score:.2f} < {min_score:.2f}) "
            "or missing Andhra Pradesh / Telangana / Telugu markers."
        )

    return {
        "accepted": accepted,
        "ap_ts_score": round(max(score, 0.0), 3),
        "raw_ap_ts_score": round(score, 3),
        "has_telugu_script": has_telugu_script,
        "telugu_char_count": telugu_char_count,
        "matched_strong_geo": matched_strong,
        "matched_regional_tokens": matched_regional,
        "matched_language_markers": matched_language,
        "matched_exclusions": matched_exclusions,
        "rejection_reason": rejection_reason,
    }


def append_github_step_summary(markdown: str) -> None:
    """Append Markdown to GitHub Actions job summary when running in CI."""
    summary_file = os.getenv("GITHUB_STEP_SUMMARY")
    if not summary_file:
        return
    try:
        with open(summary_file, "a", encoding="utf-8") as fh:
            fh.write(markdown.rstrip() + "\n\n")
    except OSError:
        pass
