"""Stage 6: Automated Check Gate & Publish Switcher.

Polls processing status with bounded exponential backoff up to 10-15 minutes,
verifies zero rejectionReason/failure, and switches privacyStatus to 'public'
ONLY when AUTO_PUBLISH_AFTER_CHECK=true and checks pass.
"""

from __future__ import annotations

import json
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
from modules.zapier_mcp_uploader import ZapierMCPClient

logger = get_logger("publish_gate")

CONTENT_ID_WARNING = (
    "IMPORTANT: YouTube Data API v3 does NOT expose full YouTube Studio Content ID / "
    "copyright-strike verdicts. Automated checks only verify uploadStatus, "
    "processingStatus, failureReason, and rejectionReason. Review the video inside "
    "YouTube Studio if strict copyright verification is required before public release."
)


def _check_status_via_youtube_api(video_id: str, api_key: str) -> dict[str, Any] | None:
    """Best-effort read-only check using YouTube Data API v3 API key."""
    import requests

    try:
        resp = requests.get(
            "https://www.googleapis.com/youtube/v3/videos",
            params={"part": "status,processingDetails", "id": video_id, "key": api_key},
            timeout=20,
        )
        if resp.status_code != 200:
            return None
        items = resp.json().get("items", [])
        if not items:
            # Expected for private videos queried with API-key-only auth (no OAuth tokens).
            return {"visibility_note": "Private video not visible to API-key-only query; prefer Zapier MCP check."}
        item = items[0]
        status = item.get("status", {})
        proc = item.get("processingDetails", {})
        return {
            "source": "youtube_data_api_v3",
            "uploadStatus": status.get("uploadStatus"),
            "privacyStatus": status.get("privacyStatus"),
            "rejectionReason": status.get("rejectionReason"),
            "failureReason": status.get("failureReason"),
            "processingStatus": proc.get("processingStatus"),
        }
    except Exception as exc:
        logger.warning("YouTube Data API v3 status check error: %s", exc)
        return None


def _parse_mcp_json_payload(res: Any) -> dict[str, Any]:
    """Extract nested JSON dict from Zapier MCP tool response envelopes."""
    if isinstance(res, dict):
        if "items" in res:
            return res
        content = res.get("content")
        if isinstance(content, list):
            for entry in content:
                if isinstance(entry, dict) and entry.get("type") == "text":
                    try:
                        parsed = json.loads(entry.get("text", ""))
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        continue
        for key in ("data", "body", "response", "result"):
            val = res.get(key)
            if isinstance(val, dict):
                return val
            if isinstance(val, str):
                try:
                    parsed = json.loads(val)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue
        return res
    if isinstance(res, str):
        try:
            parsed = json.loads(res)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def _check_status_via_zapier_mcp(
    client: ZapierMCPClient,
    api_get_tool_name: str,
    find_action: str,
    video_id: str,
) -> dict[str, Any] | None:
    """Check owner-level processing & rejectionReason via Zapier MCP (no local OAuth files).

    Uses `youtube_make_api_get_request` to query `videos?part=status,processingDetails`
    under Zapier's authenticated YouTube connection so private videos are visible.
    """
    try:
        res = client.invoke_youtube_action(
            "Make API GET Request",
            {
                "url": "https://www.googleapis.com/youtube/v3/videos",
                "querystring": {
                    "part": "status,processingDetails",
                    "id": video_id,
                },
                "fail_on_errors": True,
            },
            is_write=False,
            exact_tool_name=api_get_tool_name,
        )
        data = _parse_mcp_json_payload(res)
        items = data.get("items") or []
        if items and isinstance(items[0], dict):
            item = items[0]
            status = item.get("status", {})
            proc = item.get("processingDetails", {})
            return {
                "source": "zapier_mcp_api_get",
                "uploadStatus": status.get("uploadStatus"),
                "privacyStatus": status.get("privacyStatus"),
                "rejectionReason": status.get("rejectionReason"),
                "failureReason": status.get("failureReason"),
                "processingStatus": proc.get("processingStatus"),
            }
    except Exception as exc:
        logger.warning("Zapier MCP '%s' check unavailable (%s); trying fallback '%s'.", api_get_tool_name, exc, find_action)

    try:
        res = client.invoke_youtube_action(
            find_action,
            {"video_id": video_id},
            is_write=False,
            exact_tool_name="youtube_find_video",
        )
        text = str(res)
        return {
            "source": "zapier_mcp_find_video",
            "uploadStatus": "processed" if "failed" not in text.lower() else "failed",
            "processingStatus": "processing" if "processing" in text.lower() else "succeeded",
            "rejectionReason": None,
            "failureReason": None,
            "raw_excerpt": text[:400],
        }
    except Exception as exc:
        logger.warning("Zapier MCP '%s' status check unavailable: %s", find_action, exc)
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


def run_publish_gate(
    config: dict[str, Any],
    dry_run: bool = False,
    upload_log_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 6: poll checks, warn on Content ID API gap, optionally switch to public."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    pg_cfg = config.get("publish_gate", {})
    mcp_cfg = config.get("zapier_mcp", {})

    log_file = upload_log_path or resolve_path(mcp_cfg.get("upload_log_path", "runs/latest/upload_log.json"))
    report_file = resolve_path(pg_cfg.get("report_path", "runs/latest/publish_gate_report.json"))
    auto_publish = parse_bool_env(
        pg_cfg.get("auto_publish_env_var", "AUTO_PUBLISH_AFTER_CHECK"),
        bool(pg_cfg.get("default_auto_publish", False)),
    )
    poll_interval = int(pg_cfg.get("poll_interval_seconds", 30))
    max_poll_interval = int(pg_cfg.get("max_poll_interval_seconds", 90))
    timeout_seconds = int(pg_cfg.get("timeout_seconds", 780))
    webhook_url = os.getenv(pg_cfg.get("webhook_env_var", "NOTIFY_WEBHOOK_URL"), "").strip()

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
            "video_id": video_id,
            "watch_url": upload_log.get("watch_url", f"https://www.youtube.com/shorts/{video_id}"),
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

    endpoint_url = os.getenv("ZAPIER_MCP_URL", "").strip() or mcp_cfg.get(
        "endpoint_url", "https://mcp.zapier.com/api/v1/connect"
    )
    token = os.getenv(mcp_cfg.get("token_env_var", "ZAPIER_MCP_TOKEN"), "").strip()
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    api_get_tool_name = mcp_cfg.get("api_get_tool_name", "youtube_make_api_get_request")
    api_mutate_tool_name = mcp_cfg.get("api_mutate_tool_name", "youtube_make_api_mutating_request")
    find_action = mcp_cfg.get("find_video_action_name", "Find Video")

    mcp_client: ZapierMCPClient | None = None
    if token:
        mcp_client = ZapierMCPClient(
            endpoint_url=endpoint_url,
            token=token,
            timeout=int(mcp_cfg.get("request_timeout_seconds", 90)),
            max_retries=int(mcp_cfg.get("max_retries", 3)),
        )
        mcp_client.initialize()

    start_time = time.monotonic()
    delay = poll_interval
    polls = 0
    latest_status: dict[str, Any] = {}
    checks_passed = False
    rejection_reason: str | None = None
    failure_reason: str | None = None

    while True:
        polls += 1
        status_snapshot: dict[str, Any] | None = None
        if mcp_client:
            status_snapshot = _check_status_via_zapier_mcp(
                mcp_client, api_get_tool_name, find_action, video_id
            )
        if (not status_snapshot or status_snapshot.get("uploadStatus") is None) and api_key:
            api_snap = _check_status_via_youtube_api(video_id, api_key)
            if api_snap:
                status_snapshot = {**(status_snapshot or {}), **api_snap}

        if status_snapshot:
            latest_status = status_snapshot
            rejection_reason = status_snapshot.get("rejectionReason")
            failure_reason = status_snapshot.get("failureReason")
            up_st = str(status_snapshot.get("uploadStatus") or "").lower()
            proc_st = str(status_snapshot.get("processingStatus") or "").lower()

            if rejection_reason or failure_reason or up_st in {"failed", "rejected", "deleted"}:
                checks_passed = False
                logger.error(
                    "Video check FAILED: uploadStatus=%s, rejectionReason=%s, failureReason=%s",
                    up_st,
                    rejection_reason,
                    failure_reason,
                )
                break

            if up_st in {"processed", "uploaded", "succeeded"} or proc_st == "succeeded":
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
        if not mcp_client:
            raise RuntimeError("AUTO_PUBLISH_AFTER_CHECK=true requires ZAPIER_MCP_TOKEN to switch privacyStatus.")
        logger.info(
            "AUTO_PUBLISH_AFTER_CHECK=true and checks passed -> switching video_id=%s to PUBLIC via Zapier MCP (%s).",
            video_id,
            api_mutate_tool_name,
        )
        mcp_client.invoke_youtube_action(
            "Make API Mutating Request",
            {
                "method": "PUT",
                "url": "https://www.googleapis.com/youtube/v3/videos",
                "querystring": {"part": "status"},
                "body": json.dumps(
                    {
                        "id": video_id,
                        "status": {"privacyStatus": "public"},
                    }
                ),
                "headers": {"Content-Type": "application/json"},
                "fail_on_errors": True,
            },
            is_write=True,
            exact_tool_name=api_mutate_tool_name,
        )
        final_privacy = "public"
        decision = "published_public_after_processing_check"
    elif not checks_passed:
        decision = "kept_private_check_failed_or_timed_out"

    report = {
        "generated_at": utc_now_iso(),
        "mode": "live",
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

    summary_md = _format_summary_markdown(report)
    append_github_step_summary(summary_md)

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


def _format_summary_markdown(report: dict[str, Any]) -> str:
    """Format concise Markdown report for GitHub Actions job summary."""
    studio_link = report.get("studio_url", f"https://studio.youtube.com/video/{report.get('video_id', '')}/edit")
    return f"""## AP & TS YouTube Short — Publish Gate Summary

- **Mode:** `{report.get('mode')}`
- **Video ID:** `{report.get('video_id')}`
- **Final Privacy Status:** **`{report.get('final_privacy_status')}`**
- **Decision:** `{report.get('decision')}`
- **Checks Passed:** `{report.get('checks_passed')}` (Polls: `{report.get('polls_completed')}`)
- **Rejection Reason:** `{report.get('rejection_reason')}`
- **YouTube Studio Review:** {studio_link}

> **Warning:** {report.get('content_id_warning')}
"""
