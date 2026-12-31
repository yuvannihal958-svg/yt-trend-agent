"""Stage 6: Automated Check Gate & Publish Switcher (Direct YouTube Data API v3).

Polls owner-level `videos.list(part="status,processingDetails")` using OAuth2
credentials built purely from `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and
`YOUTUBE_REFRESH_TOKEN` environment variables / GitHub Secrets.

Switches `privacyStatus` to `'public'` ONLY when `AUTO_PUBLISH_AFTER_CHECK=true`
and processing succeeds with zero `rejectionReason` or `failureReason`.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from modules.utils import (
    append_github_step_summary,
    get_logger,
    parse_bool_env,
    read_json,
    resolve_path,
    utc_now_iso,
    write_json,
)
from modules.zapier_mcp_uploader import DEFAULT_YOUTUBE_SCOPES, build_youtube_client

logger = get_logger("publish_gate")

CONTENT_ID_WARNING = (
    "IMPORTANT: YouTube Data API v3 does NOT expose full YouTube Studio Content ID / "
    "copyright-strike verdicts. Automated checks only verify uploadStatus, "
    "processingStatus, failureReason, and rejectionReason. Review the video inside "
    "YouTube Studio if strict copyright verification is required before public release."
)


def _fetch_video_status(youtube: Any, video_id: str) -> dict[str, Any] | None:
    """Fetch owner-level status and processingDetails for a video (works for private videos)."""
    try:
        resp = youtube.videos().list(part="status,processingDetails", id=video_id).execute()
        items = resp.get("items") or []
        if not items:
            return None
        item = items[0]
        status = item.get("status", {})
        proc = item.get("processingDetails", {})
        return {
            "source": "youtube_data_api_v3_oauth",
            "uploadStatus": status.get("uploadStatus"),
            "privacyStatus": status.get("privacyStatus"),
            "rejectionReason": status.get("rejectionReason"),
            "failureReason": status.get("failureReason"),
            "selfDeclaredMadeForKids": status.get("selfDeclaredMadeForKids"),
            "processingStatus": proc.get("processingStatus"),
            "processingFailureReason": proc.get("processingFailureReason"),
        }
    except Exception as exc:
        logger.warning("videos.list status poll failed: %s", exc)
        return None


def _send_webhook_notification(webhook_url: str, message: str) -> bool:
    """Send optional free webhook notification (Discord, Slack, or ntfy)."""
    if not webhook_url:
        return False
    import requests

    try:
        if "ntfy.sh" in webhook_url:
            resp = requests.post(webhook_url, data=message.encode("utf-8"), timeout=15)
        elif "discord.com/api/webhooks" in webhook_url:
            resp = requests.post(webhook_url, json={"content": message[:1900]}, timeout=15)
        else:
            resp = requests.post(webhook_url, json={"text": message}, timeout=15)
        resp.raise_for_status()
        logger.info("Sent manual review notification webhook.")
        return True
    except Exception as exc:
        logger.warning("Webhook notification failed: %s", exc)
        return False


def _format_summary_markdown(report: dict[str, Any]) -> str:
    """Format concise Markdown report for GitHub Actions job summary."""
    studio_link = report.get("studio_url", f"https://studio.youtube.com/video/{report.get('video_id', '')}/edit")
    return f"""## AP & TS YouTube Short — Publish Gate Summary

- **Mode:** `{report.get('mode')}`
- **Transport:** `youtube_data_api_v3`
- **Video ID:** `{report.get('video_id')}`
- **Final Privacy Status:** **`{report.get('final_privacy_status')}`**
- **Decision:** `{report.get('decision')}`
- **Checks Passed:** `{report.get('checks_passed')}` (Polls: `{report.get('polls_completed')}`)
- **Upload Status:** `{report.get('upload_status')}` | **Processing Status:** `{report.get('processing_status')}`
- **Rejection Reason:** `{report.get('rejection_reason')}`
- **YouTube Studio Review:** {studio_link}

> **Warning:** {report.get('content_id_warning')}
"""


def run_publish_gate(
    config: dict[str, Any],
    dry_run: bool = False,
    upload_log_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 6: poll processing checks, emit Content ID warning, optionally switch to public."""
    pg_cfg = config.get("publish_gate", {})
    yt_cfg = config.get("youtube_upload", config.get("zapier_mcp", {}))

    log_file = upload_log_path or resolve_path(yt_cfg.get("upload_log_path", "runs/latest/upload_log.json"))
    report_file = resolve_path(pg_cfg.get("report_path", "runs/latest/publish_gate_report.json"))
    auto_publish = parse_bool_env(
        pg_cfg.get("auto_publish_env_var", "AUTO_PUBLISH_AFTER_CHECK"),
        bool(pg_cfg.get("default_auto_publish", False)),
    )
    poll_interval = int(pg_cfg.get("poll_interval_seconds", 30))
    max_poll_interval = int(pg_cfg.get("max_poll_interval_seconds", 90))
    timeout_seconds = int(pg_cfg.get("timeout_seconds", 780))
    webhook_url = os.getenv(pg_cfg.get("webhook_env_var", "NOTIFY_WEBHOOK_URL"), "").strip()
    scopes = list(yt_cfg.get("oauth_scopes", DEFAULT_YOUTUBE_SCOPES))

    upload_log = read_json(log_file)
    video_id = upload_log.get("video_id", "")
    if not video_id:
        raise RuntimeError(f"No video_id recorded in {log_file}.")

    logger.warning(CONTENT_ID_WARNING)

    if dry_run or upload_log.get("mode") in {"dry_run", "skip_upload"}:
        final_privacy = "public" if auto_publish else "private"
        decision = (
            "simulated_published_public"
            if auto_publish
            else "kept_private_manual_studio_review_required"
        )
        report = {
            "generated_at": utc_now_iso(),
            "mode": "dry_run",
            "transport": "youtube_data_api_v3",
            "video_id": video_id,
            "watch_url": upload_log.get("watch_url", f"https://www.youtube.com/shorts/{video_id}"),
            "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
            "auto_publish_after_check": auto_publish,
            "checks_passed": True,
            "upload_status": "processed",
            "processing_status": "succeeded",
            "rejection_reason": None,
            "failure_reason": None,
            "final_privacy_status": final_privacy,
            "decision": decision,
            "polls_completed": 1,
            "content_id_warning": CONTENT_ID_WARNING,
            "webhook_sent": False,
        }
        write_json(report_file, report)
        logger.info("[DRY-RUN] Publish gate decision: %s (final_privacy=%s)", decision, final_privacy)
        append_github_step_summary(_format_summary_markdown(report))
        return report

    youtube = build_youtube_client(scopes=scopes)

    start_time = time.monotonic()
    delay = poll_interval
    polls = 0
    latest_status: dict[str, Any] = {}
    checks_passed = False
    rejection_reason: str | None = None
    failure_reason: str | None = None

    while True:
        polls += 1
        snap = _fetch_video_status(youtube, video_id)
        if snap:
            latest_status = snap
            rejection_reason = snap.get("rejectionReason")
            failure_reason = snap.get("failureReason") or snap.get("processingFailureReason")
            up_st = str(snap.get("uploadStatus") or "").lower()
            proc_st = str(snap.get("processingStatus") or "").lower()

            if rejection_reason or failure_reason or up_st in {"failed", "rejected", "deleted"} or proc_st == "failed":
                checks_passed = False
                logger.error(
                    "Video check FAILED: uploadStatus=%s, processingStatus=%s, rejectionReason=%s, failureReason=%s",
                    up_st,
                    proc_st,
                    rejection_reason,
                    failure_reason,
                )
                break

            if up_st == "processed" or proc_st == "succeeded":
                checks_passed = True
                logger.info(
                    "Video check PASSED on poll #%d (uploadStatus=%s, processingStatus=%s).",
                    polls,
                    up_st or "n/a",
                    proc_st or "n/a",
                )
                break

        elapsed = time.monotonic() - start_time
        if elapsed >= timeout_seconds:
            logger.warning("Publish gate polling timed out after %.0fs (%d polls).", elapsed, polls)
            break

        sleep_for = min(delay, max(1, int(timeout_seconds - elapsed)))
        logger.info("Processing not finished yet (poll #%d); waiting %ds...", polls, sleep_for)
        time.sleep(sleep_for)
        delay = min(int(delay * 1.35), max_poll_interval)

    final_privacy = "private"
    decision = "kept_private_manual_studio_review_required"

    if checks_passed and auto_publish:
        made_for_kids = latest_status.get("selfDeclaredMadeForKids")
        if made_for_kids is None:
            made_for_kids = bool(upload_log.get("made_for_kids", yt_cfg.get("made_for_kids", False)))
        logger.info(
            "AUTO_PUBLISH_AFTER_CHECK=true and checks passed -> switching video_id=%s to PUBLIC via videos.update().",
            video_id,
        )
        youtube.videos().update(
            part="status",
            body={
                "id": video_id,
                "status": {
                    "privacyStatus": "public",
                    "selfDeclaredMadeForKids": bool(made_for_kids),
                },
            },
        ).execute()
        final_privacy = "public"
        decision = "published_public_after_processing_check"
    elif not checks_passed:
        decision = "kept_private_check_failed_or_timed_out"

    report = {
        "generated_at": utc_now_iso(),
        "mode": "live",
        "transport": "youtube_data_api_v3",
        "video_id": video_id,
        "watch_url": upload_log.get("watch_url", f"https://www.youtube.com/shorts/{video_id}"),
        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
        "auto_publish_after_check": auto_publish,
        "checks_passed": checks_passed,
        "upload_status": latest_status.get("uploadStatus"),
        "processing_status": latest_status.get("processingStatus"),
        "rejection_reason": rejection_reason,
        "failure_reason": failure_reason,
        "final_privacy_status": final_privacy,
        "decision": decision,
        "polls_completed": polls,
        "content_id_warning": CONTENT_ID_WARNING,
        "webhook_sent": False,
    }

    append_github_step_summary(_format_summary_markdown(report))

    if final_privacy != "public" and webhook_url:
        msg = (
            f"AP/TS Short ready for manual YouTube Studio review\n"
            f"Video ID: {video_id}\n"
            f"Status: {decision} (privacy={final_privacy})\n"
            f"Studio: {report['studio_url']}\n"
            f"Note: Data API v3 does not expose full Content ID/copyright verdicts."
        )
        report["webhook_sent"] = _send_webhook_notification(webhook_url, msg)

    write_json(report_file, report)
    logger.info("Saved publish gate report to %s (final_privacy=%s, decision=%s).", report_file, final_privacy, decision)
    return report
