"""Stage 5: Direct YouTube Data API v3 Uploader (Resumable Video + Thumbnail).

Authenticates purely via environment variables / GitHub Secrets:
- YOUTUBE_CLIENT_ID
- YOUTUBE_CLIENT_SECRET
- YOUTUBE_REFRESH_TOKEN

Uses `google-api-python-client` and `google-auth-oauthlib` compatible OAuth2
credentials. ZERO `client_secrets.json` or `token.json` files are ever stored
in this repository.
"""

from __future__ import annotations

import os
import random
import re
import time
from pathlib import Path
from typing import Any

from modules.utils import (
    get_logger,
    parse_bool_env,
    read_json,
    resolve_path,
    utc_now_iso,
    write_json,
)

logger = get_logger("youtube_uploader")

YOUTUBE_OAUTH_TOKEN_URI = "https://oauth2.googleapis.com/token"
DEFAULT_YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
]
RETRIABLE_HTTP_STATUS_CODES = {500, 502, 503, 504}


def _clean_secret(value: str | None) -> str:
    """Strip all accidental whitespace, newlines (including wrapped pastes), or quotes from env secrets."""
    raw = re.sub(r"\s+", "", value or "")
    if len(raw) >= 2 and ((raw[0] == '"' and raw[-1] == '"') or (raw[0] == "'" and raw[-1] == "'")):
        raw = raw[1:-1]
    return raw


def get_oauth_env_credentials(scopes: list[str] | None = None) -> tuple[str, str, str]:
    """Read and validate required YouTube OAuth environment variables."""
    client_id = _clean_secret(os.getenv("YOUTUBE_CLIENT_ID"))
    client_secret = _clean_secret(os.getenv("YOUTUBE_CLIENT_SECRET"))
    refresh_token = _clean_secret(os.getenv("YOUTUBE_REFRESH_TOKEN"))

    missing: list[str] = []
    if not client_id:
        missing.append("YOUTUBE_CLIENT_ID")
    if not client_secret:
        missing.append("YOUTUBE_CLIENT_SECRET")
    if not refresh_token:
        missing.append("YOUTUBE_REFRESH_TOKEN")

    if missing:
        raise RuntimeError(
            f"Missing required YouTube OAuth environment variable(s): {', '.join(missing)}. "
            "Set YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN in "
            "GitHub Repository Secrets (do NOT commit client_secrets.json or token.json)."
        )
    return client_id, client_secret, refresh_token


def build_youtube_client(scopes: list[str] | None = None) -> Any:
    """Build an authenticated YouTube Data API v3 resource using env-var OAuth2 credentials."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id, client_secret, refresh_token = get_oauth_env_credentials(scopes)
    effective_scopes = scopes or DEFAULT_YOUTUBE_SCOPES

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=YOUTUBE_OAUTH_TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=effective_scopes,
    )
    credentials.refresh(Request())
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def _resumable_upload(request: Any, max_retries: int = 5) -> dict[str, Any]:
    """Execute a YouTube Data API v3 resumable upload with exponential backoff."""
    from googleapiclient.errors import HttpError

    response: dict[str, Any] | None = None
    retries = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status is not None:
                logger.info("Upload progress: %d%%", int(status.progress() * 100))
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status in RETRIABLE_HTTP_STATUS_CODES:
                retries += 1
                if retries > max_retries:
                    raise
                sleep_s = min(60.0, (2 ** retries) + random.uniform(0.0, 1.0))
                logger.warning("Retriable HTTP %s during upload; sleeping %.1fs (retry %d/%d)...", exc.resp.status, sleep_s, retries, max_retries)
                time.sleep(sleep_s)
            else:
                raise
    return response


def _build_video_body(seo_pack: dict[str, Any], yt_cfg: dict[str, Any], privacy_status: str) -> dict[str, Any]:
    """Construct the YouTube `videos.insert` request body respecting Shorts metadata constraints."""
    tags = [t.strip() for t in seo_pack.get("tags", []) if t.strip()]
    # Defensive <500 char tags guard matching YouTube's server-side validation
    trimmed_tags: list[str] = []
    running = 0
    for tag in tags:
        cost = len(tag) + (2 if trimmed_tags else 0)
        if running + cost >= 500:
            break
        trimmed_tags.append(tag)
        running += cost

    return {
        "snippet": {
            "title": seo_pack["title"],
            "description": seo_pack["description"],
            "tags": trimmed_tags,
            "categoryId": str(seo_pack.get("category_id", "25")),
            "defaultLanguage": yt_cfg.get("default_language", "en-IN"),
            "defaultAudioLanguage": yt_cfg.get("default_audio_language", "en-IN"),
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": bool(yt_cfg.get("made_for_kids", False)),
            "embeddable": True,
            "publicStatsViewable": True,
        },
    }


def _infer_thumbnail_mimetype(thumbnail_path: Path) -> str:
    return "image/jpeg" if thumbnail_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"


def run_youtube_uploader(
    config: dict[str, Any],
    dry_run: bool = False,
    skip_upload: bool = False,
    seo_pack_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 5: resumable upload as 'private' and optional custom thumbnail via YouTube Data API v3."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    yt_cfg = config.get("youtube_upload", config.get("zapier_mcp", {}))
    vg_cfg = config.get("video_generator", {})

    initial_privacy = yt_cfg.get("initial_privacy_status", "private")
    phone_verified = parse_bool_env(
        "CHANNEL_PHONE_VERIFIED", bool(yt_cfg.get("channel_phone_verified", True))
    )
    chunk_size = int(yt_cfg.get("chunk_size_bytes", 5 * 1024 * 1024))
    max_retries = int(yt_cfg.get("max_retries", 5))
    scopes = list(yt_cfg.get("oauth_scopes", DEFAULT_YOUTUBE_SCOPES))

    video_path = resolve_path(vg_cfg.get("output_video", "runs/latest/output.mp4"))
    thumbnail_path = resolve_path(vg_cfg.get("output_thumbnail", "runs/latest/thumbnail.png"))
    seo_file = seo_pack_path or (runs_dir / "seo_pack.json")
    log_path = resolve_path(yt_cfg.get("upload_log_path", "runs/latest/upload_log.json"))

    seo_pack = read_json(seo_file)
    body = _build_video_body(seo_pack, yt_cfg, privacy_status=initial_privacy)

    if dry_run or skip_upload:
        reason = "dry_run" if dry_run else "skip_upload"
        log_record = {
            "generated_at": utc_now_iso(),
            "mode": reason,
            "transport": "youtube_data_api_v3",
            "auth_mode": "oauth2_env_vars",
            "oauth_files_used": False,
            "video_file": str(video_path),
            "thumbnail_file": str(thumbnail_path),
            "video_id": "DRYRUNVID01",
            "watch_url": "https://www.youtube.com/shorts/DRYRUNVID01",
            "privacy_status": initial_privacy,
            "thumbnail_status": "simulated_applied" if phone_verified else "skipped_unverified_channel",
            "channel_phone_verified": phone_verified,
            "made_for_kids": bool(yt_cfg.get("made_for_kids", False)),
            "payload_preview": body,
            "status": "simulated_success",
        }
        write_json(log_path, log_record)
        logger.info("[%s] Simulated YouTube Data API v3 upload (privacy=%s) -> %s", reason.upper(), initial_privacy, log_path)
        return log_record

    if not video_path.exists():
        raise RuntimeError(f"Rendered video not found at {video_path}. Run video stage first.")

    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    youtube = build_youtube_client(scopes=scopes)

    logger.info(
        "Uploading %s via direct YouTube Data API v3 resumable upload (privacyStatus='%s')...",
        video_path,
        initial_privacy,
    )
    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=chunk_size,
        resumable=True,
    )
    insert_req = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )
    upload_resp = _resumable_upload(insert_req, max_retries=max_retries)
    video_id = upload_resp.get("id")
    if not video_id:
        raise RuntimeError(f"YouTube upload completed without returning a video ID. Response: {upload_resp}")

    thumbnail_status = "skipped_unverified_channel"
    if phone_verified:
        if thumbnail_path.exists():
            try:
                thumb_mime = _infer_thumbnail_mimetype(thumbnail_path)
                logger.info("Applying custom thumbnail %s to video_id=%s...", thumbnail_path, video_id)
                thumb_media = MediaFileUpload(str(thumbnail_path), mimetype=thumb_mime, resumable=False)
                youtube.thumbnails().set(videoId=video_id, media_body=thumb_media).execute()
                thumbnail_status = "applied"
            except HttpError as exc:
                logger.warning("Thumbnail upload failed (channel may need phone verification): %s", exc)
                thumbnail_status = f"failed_http_{exc.resp.status if exc.resp else 'unknown'}"
            except Exception as exc:
                logger.warning("Thumbnail upload failed: %s", exc)
                thumbnail_status = f"failed: {exc}"
        else:
            thumbnail_status = "skipped_missing_thumbnail_file"
            logger.warning("Thumbnail file not found at %s; skipping thumbnails.set().", thumbnail_path)
    else:
        logger.info("CHANNEL_PHONE_VERIFIED=false; skipping custom thumbnail upload.")

    log_record = {
        "generated_at": utc_now_iso(),
        "mode": "live",
        "transport": "youtube_data_api_v3",
        "auth_mode": "oauth2_env_vars",
        "oauth_files_used": False,
        "video_file": str(video_path),
        "thumbnail_file": str(thumbnail_path),
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/shorts/{video_id}",
        "privacy_status": initial_privacy,
        "thumbnail_status": thumbnail_status,
        "channel_phone_verified": phone_verified,
        "made_for_kids": bool(yt_cfg.get("made_for_kids", False)),
        "payload_preview": body,
        "upload_response_status": upload_resp.get("status", {}),
        "status": "uploaded_private",
    }
    write_json(log_path, log_record)
    logger.info("Uploaded video_id=%s (privacy=%s, thumbnail=%s) -> %s", video_id, initial_privacy, thumbnail_status, log_path)
    return log_record


# Backward-compatible alias so existing imports keep working cleanly.
run_zapier_mcp_uploader = run_youtube_uploader
