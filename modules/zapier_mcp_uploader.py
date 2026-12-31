"""Stage 5: Zapier MCP Uploader (Upload Video + Update Video Thumbnail).

Routes all YouTube upload/thumbnail/update mutations strictly through the connected
Zapier MCP server (https://mcp.zapier.com/api/v1/connect). Zero Google OAuth
client_secrets.json or token.json files are ever used or stored in this repository.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from modules.utils import (
    get_logger,
    parse_bool_env,
    read_json,
    resolve_path,
    utc_now_iso,
    write_json,
)

logger = get_logger("zapier_mcp_uploader")

VIDEO_ID_RE = re.compile(r"(?:youtu\.be/|v=|shorts/|\"video_id\"\s*:\s*\"|\"id\"\s*:\s*\")([A-Za-z0-9_-]{11})")


def _sanitize_mcp_token(raw_token: str) -> tuple[str, list[str]]:
    """Strip accidental whitespace, newlines, quotes, 'Bearer ' prefix, or URL wrapper.

    Returns (cleaned_token, list_of_normalizations_applied) without ever exposing token contents.
    """
    notes: list[str] = []
    tok = raw_token or ""
    if any(ch.isspace() for ch in tok):
        tok = re.sub(r"\s+", "", tok)
        notes.append("stripped_whitespace_or_newlines")
    if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
        tok = tok[1:-1]
        notes.append("stripped_surrounding_quotes")
    raw_stripped = raw_token.strip().strip('"').strip("'")
    if re.match(r"^bearer(?:\s+|:)\s*", raw_stripped, flags=re.IGNORECASE):
        stripped = re.sub(r"^bearer(?:\s+|:)\s*", "", raw_stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"\s+", "", stripped)
        if stripped and stripped != tok:
            tok = stripped
            notes.append("stripped_bearer_prefix")
    # Handle case where a user pasted the full embed URL `https://mcp.zapier.com/api/v1/connect?token=...`
    if tok.startswith("http://") or tok.startswith("https://"):
        parsed = urlparse(tok)
        qs = parse_qs(parsed.query)
        if "token" in qs and qs["token"]:
            tok = re.sub(r"\s+", "", qs["token"][0])
            notes.append("extracted_from_url_query")
    return tok, notes


def _build_token_url(endpoint_url: str, token: str) -> str:
    """Append `?token=<token>` safely to the MCP endpoint URL (fallback transport only)."""
    parsed = urlparse(endpoint_url)
    qs = parse_qs(parsed.query, keep_blank_values=True)
    qs["token"] = [token]
    return urlunparse(parsed._replace(query=urlencode(qs, doseq=True)))


def _redact_token(text: str, token: str) -> str:
    """Ensure the secret token never appears in logs or exception messages."""
    if not text or not token:
        return text
    return text.replace(token, "***")


class ZapierMCPClient:
    """Minimal Streamable HTTP JSON-RPC 2.0 client for Zapier MCP.

    Official Zapier MCP docs support `Authorization: Bearer <token>` (recommended)
    and `?token=<token>` query parameter over Streamable HTTP.
    """

    def __init__(self, endpoint_url: str, token: str, timeout: int = 90, max_retries: int = 3) -> None:
        self.endpoint_url = endpoint_url.strip()
        cleaned_token, norm_notes = _sanitize_mcp_token(token)
        self.token = cleaned_token
        self.token_notes = norm_notes
        self.auth_mode = "bearer_header"  # switches to "query_param" only if fallback succeeds
        self.timeout = timeout
        self.max_retries = max_retries
        self.session_id: str | None = None
        self._req_id = 0
        self._tools_cache: list[dict[str, Any]] | None = None
        if norm_notes:
            logger.info("Normalized ZAPIER_MCP_TOKEN (%s); final length=%d.", ", ".join(norm_notes), len(self.token))

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _headers(self, include_bearer: bool = True) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if include_bearer:
            headers["Authorization"] = f"Bearer {self.token}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _parse_response_body(self, resp: Any) -> dict[str, Any]:
        """Parse either plain JSON or SSE (`text/event-stream`) Streamable HTTP MCP response."""
        content_type = (resp.headers.get("Content-Type") or "").lower()
        text = resp.text or ""
        if "text/event-stream" in content_type or text.lstrip().startswith("event:") or text.lstrip().startswith("data:"):
            last_json: dict[str, Any] = {}
            for line in text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            last_json = parsed
                    except json.JSONDecodeError:
                        continue
            if last_json:
                return last_json
            raise RuntimeError(f"Unparseable SSE response from Zapier MCP: {text[:400]}")
        return resp.json() if text.strip() else {}

    def _rpc(self, method: str, params: dict[str, Any] | None = None, is_notification: bool = False) -> dict[str, Any]:
        import requests

        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not is_notification:
            payload["id"] = self._next_id()

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                use_bearer = self.auth_mode == "bearer_header"
                target_url = self.endpoint_url if use_bearer else _build_token_url(self.endpoint_url, self.token)
                resp = requests.post(
                    target_url,
                    headers=self._headers(include_bearer=use_bearer),
                    json=payload,
                    timeout=self.timeout,
                )
                # One-shot fallback: Zapier docs also accept `?token=<token>` in case a proxy strips Authorization
                if resp.status_code == 401 and use_bearer and "token=" not in self.endpoint_url:
                    logger.warning(
                        "Zapier MCP returned 401 with Authorization: Bearer header; retrying once with ?token= query parameter..."
                    )
                    fallback_resp = requests.post(
                        _build_token_url(self.endpoint_url, self.token),
                        headers=self._headers(include_bearer=False),
                        json=payload,
                        timeout=self.timeout,
                    )
                    if fallback_resp.status_code != 401:
                        self.auth_mode = "query_param"
                        resp = fallback_resp
                    else:
                        # Preserve primary response details for diagnostics
                        resp = fallback_resp

                sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if sid:
                    self.session_id = sid
                if resp.status_code == 401:
                    www_auth = _redact_token(resp.headers.get("WWW-Authenticate", ""), self.token)
                    body_excerpt = _redact_token((resp.text or "")[:300].strip(), self.token)
                    notes_str = f" normalizations={self.token_notes}" if self.token_notes else ""
                    raise RuntimeError(
                        f"Zapier MCP returned 401 Unauthorized on both 'Authorization: Bearer' and '?token=' "
                        f"(token_length={len(self.token)},{notes_str} www_authenticate='{www_auth}', body='{body_excerpt}'). "
                        "Generate a fresh MCP connection token at https://mcp.zapier.com "
                        "(Select your server -> Settings -> API token -> Generate token) and update GitHub Secret ZAPIER_MCP_TOKEN."
                    )
                resp.raise_for_status()
                if is_notification or resp.status_code == 202:
                    return {}
                body = self._parse_response_body(resp)
                if "error" in body and body["error"]:
                    raise RuntimeError(f"Zapier MCP RPC error in '{method}': {body['error']}")
                return body.get("result", body)
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries and "401 Unauthorized" not in str(exc):
                    wait_s = 2 ** attempt
                    logger.warning("Zapier MCP '%s' attempt %d failed (%s); retrying in %ds...", method, attempt, exc, wait_s)
                    time.sleep(wait_s)
                else:
                    raise
        raise RuntimeError(f"Zapier MCP call failed: {last_err}")

    def initialize(self) -> dict[str, Any]:
        """Perform standard MCP initialize handshake."""
        result = self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "ap-ts-shorts-explainer-agent", "version": "1.0.0"},
            },
        )
        try:
            self._rpc("notifications/initialized", is_notification=True)
        except Exception:
            pass
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        """List tools exposed by the connected Zapier MCP server."""
        if self._tools_cache is None:
            result = self._rpc("tools/list", {})
            self._tools_cache = result.get("tools", []) if isinstance(result, dict) else []
        return self._tools_cache

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a named MCP tool via JSON-RPC `tools/call`."""
        return self._rpc("tools/call", {"name": name, "arguments": arguments})

    def invoke_youtube_action(
        self,
        action_label: str,
        payload: dict[str, Any],
        is_write: bool = True,
        exact_tool_name: str | None = None,
    ) -> dict[str, Any]:
        """Invoke a Zapier YouTube action using exact tool_name, direct tool, or meta-tools."""
        tools = self.list_tools()
        tool_names = [t.get("name", "") for t in tools]
        meta_tool = "execute_zapier_write_action" if is_write else "execute_zapier_read_action"

        # 1. Preferred: Zapier MCP v2 meta-tool with collision-safe exact `tool_name`
        if meta_tool in tool_names and exact_tool_name:
            logger.info("Invoking Zapier MCP '%s' with tool_name='%s'", meta_tool, exact_tool_name)
            return self.call_tool(
                meta_tool,
                {
                    "tool_name": exact_tool_name,
                    "params": payload,
                },
            )

        normalized_label = re.sub(r"[^a-z0-9]+", "_", action_label.lower()).strip("_")

        # 2. Direct tool match (e.g. youtube_upload_video)
        for name in tool_names:
            norm = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if exact_tool_name and name == exact_tool_name:
                logger.info("Invoking direct Zapier MCP tool: %s", name)
                return self.call_tool(name, payload)
            if "youtube" in norm and normalized_label in norm:
                logger.info("Invoking direct Zapier MCP tool: %s", name)
                return self.call_tool(name, payload)

        # 3. Fallback to Zapier dynamic meta-tool by app/action
        if meta_tool in tool_names:
            logger.info("Invoking Zapier MCP meta-tool '%s' for YouTube '%s'", meta_tool, action_label)
            return self.call_tool(
                meta_tool,
                {
                    "app": "YouTube",
                    "action": action_label,
                    "instructions": f"Execute YouTube {action_label} with the provided parameters.",
                    "params": payload,
                },
            )

        # 4. Last fallback: generic action name match
        for name in tool_names:
            norm = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
            if normalized_label in norm:
                logger.info("Invoking matched Zapier MCP tool: %s", name)
                return self.call_tool(name, payload)

        raise RuntimeError(
            f"Could not find Zapier MCP tool for YouTube '{action_label}'. "
            f"Available tools: {tool_names}. Enable 'YouTube: {action_label}' at https://mcp.zapier.com."
        )


def _extract_video_id(result: Any) -> str | None:
    """Best-effort extraction of an 11-char YouTube video ID from Zapier MCP tool output."""
    if isinstance(result, dict):
        for key in ("video_id", "videoId", "id"):
            val = result.get(key)
            if isinstance(val, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", val):
                return val
        for nested in result.values():
            found = _extract_video_id(nested)
            if found:
                return found
    elif isinstance(result, list):
        for item in result:
            found = _extract_video_id(item)
            if found:
                return found
    elif isinstance(result, str):
        # Attempt JSON parse if MCP returned text content containing JSON
        try:
            parsed = json.loads(result)
            found = _extract_video_id(parsed)
            if found:
                return found
        except json.JSONDecodeError:
            pass
        m = VIDEO_ID_RE.search(result)
        if m:
            return m.group(1)
    return None


def _resolve_media_urls(config: dict[str, Any], video_path: Path, thumbnail_path: Path) -> tuple[str | None, str | None, str]:
    """Resolve publicly reachable URLs required by Zapier's YouTube Upload/Thumbnail actions."""
    pub_video = os.getenv("PUBLIC_VIDEO_URL", "").strip()
    pub_thumb = os.getenv("PUBLIC_THUMBNAIL_URL", "").strip()
    if pub_video:
        return pub_video, (pub_thumb or None), "env_public_urls"

    mode = config.get("zapier_mcp", {}).get("media_upload_mode", "auto")
    if mode == "local_path":
        return str(video_path), str(thumbnail_path), "local_path"

    return None, None, "unhosted_local_files"


def run_zapier_mcp_uploader(
    config: dict[str, Any],
    dry_run: bool = False,
    skip_upload: bool = False,
    seo_pack_path: Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 5: upload Short as 'private' and optionally set custom thumbnail via Zapier MCP."""
    runs_dir = resolve_path(config.get("project", {}).get("runs_dir", "runs/latest"))
    mcp_cfg = config.get("zapier_mcp", {})
    vg_cfg = config.get("video_generator", {})

    endpoint_url = os.getenv("ZAPIER_MCP_URL", "").strip() or mcp_cfg.get(
        "endpoint_url", "https://mcp.zapier.com/api/v1/connect"
    )
    token_env = mcp_cfg.get("token_env_var", "ZAPIER_MCP_TOKEN")
    token, _ = _sanitize_mcp_token(os.getenv(token_env, ""))
    upload_action = mcp_cfg.get("upload_action_name", "Upload Video")
    upload_tool_name = mcp_cfg.get("upload_tool_name", "youtube_upload_video")
    thumb_action = mcp_cfg.get("thumbnail_action_name", "Update Video Thumbnail")
    thumb_tool_name = mcp_cfg.get("thumbnail_tool_name", "youtube_update_video_thumbnail")
    initial_privacy = mcp_cfg.get("initial_privacy_status", "private")
    phone_verified = parse_bool_env(
        "CHANNEL_PHONE_VERIFIED", bool(mcp_cfg.get("channel_phone_verified", True))
    )

    video_path = resolve_path(vg_cfg.get("output_video", "runs/latest/output.mp4"))
    thumbnail_path = resolve_path(vg_cfg.get("output_thumbnail", "runs/latest/thumbnail.png"))
    seo_file = seo_pack_path or (runs_dir / "seo_pack.json")
    log_path = resolve_path(mcp_cfg.get("upload_log_path", "runs/latest/upload_log.json"))

    seo_pack = read_json(seo_file)
    pub_video_url, pub_thumb_url, media_strategy = _resolve_media_urls(config, video_path, thumbnail_path)

    # Zapier YouTube `youtube_upload_video` declares `tags` as list of strings
    # (already verified <500 chars when comma-joined by seo_generator.py).
    upload_payload = {
        "video": pub_video_url or str(video_path),
        "title": seo_pack["title"],
        "description": seo_pack["description"],
        "privacy_status": initial_privacy,
        "tags": list(seo_pack.get("tags", [])),
        "category_id": str(seo_pack.get("category_id", "25")),
        "made_for_kids": bool(mcp_cfg.get("made_for_kids", False)),
        "default_language": mcp_cfg.get("default_language", "en-IN"),
    }

    if dry_run or skip_upload:
        reason = "dry_run" if dry_run else "skip_upload"
        log_record = {
            "generated_at": utc_now_iso(),
            "mode": reason,
            "transport": "zapier_mcp",
            "endpoint_url": endpoint_url,
            "oauth_files_used": False,
            "upload_action": upload_action,
            "thumbnail_action": thumb_action,
            "media_strategy": media_strategy,
            "video_file": str(video_path),
            "thumbnail_file": str(thumbnail_path),
            "video_id": "DRYRUNVID01",
            "watch_url": "https://www.youtube.com/shorts/DRYRUNVID01",
            "privacy_status": initial_privacy,
            "thumbnail_status": "simulated_applied" if phone_verified else "skipped_unverified_channel",
            "channel_phone_verified": phone_verified,
            "payload_preview": upload_payload,
            "status": "simulated_success",
        }
        write_json(log_path, log_record)
        logger.info("[%s] Simulated Zapier MCP upload (privacy=%s) -> %s", reason.upper(), initial_privacy, log_path)
        return log_record

    if not token:
        raise RuntimeError(
            f"Missing {token_env} secret. Generate a Zapier MCP connection token at "
            "https://mcp.zapier.com and save it as a GitHub Repository Secret. "
            "Do NOT add Google OAuth client_secrets.json or token.json."
        )

    if not pub_video_url:
        raise RuntimeError(
            "Zapier YouTube 'Upload Video' requires a publicly reachable video URL (PUBLIC_VIDEO_URL). "
            "In GitHub Actions, enable the free temporary GitHub Release media staging step "
            "or set PUBLIC_VIDEO_URL / PUBLIC_THUMBNAIL_URL."
        )

    client = ZapierMCPClient(
        endpoint_url=endpoint_url,
        token=token,
        timeout=int(mcp_cfg.get("request_timeout_seconds", 90)),
        max_retries=int(mcp_cfg.get("max_retries", 3)),
    )
    client.initialize()

    logger.info("Uploading Short via Zapier MCP '%s' (%s) with privacy_status='%s'...", upload_action, upload_tool_name, initial_privacy)
    upload_resp = client.invoke_youtube_action(
        upload_action,
        upload_payload,
        is_write=True,
        exact_tool_name=upload_tool_name,
    )
    video_id = _extract_video_id(upload_resp)
    if not video_id:
        raise RuntimeError(
            f"Upload Video succeeded on Zapier MCP but no YouTube video_id could be extracted. "
            f"Raw response: {str(upload_resp)[:500]}"
        )

    thumbnail_status = "skipped_unverified_channel"
    thumb_response: Any = None
    if phone_verified:
        if pub_thumb_url:
            try:
                thumb_payload = {"video_id": video_id, "thumbnail": pub_thumb_url}
                logger.info("Applying custom thumbnail via Zapier MCP '%s' (%s) for video_id=%s...", thumb_action, thumb_tool_name, video_id)
                thumb_response = client.invoke_youtube_action(
                    thumb_action,
                    thumb_payload,
                    is_write=True,
                    exact_tool_name=thumb_tool_name,
                )
                thumbnail_status = "applied"
            except Exception as exc:
                logger.warning("Thumbnail update failed (channel may need phone verification): %s", exc)
                thumbnail_status = f"failed: {exc}"
        else:
            thumbnail_status = "skipped_missing_public_thumbnail_url"
            logger.warning("PUBLIC_THUMBNAIL_URL not set; skipping '%s'.", thumb_action)
    else:
        logger.info("CHANNEL_PHONE_VERIFIED=false; skipping custom thumbnail upload.")

    log_record = {
        "generated_at": utc_now_iso(),
        "mode": "live",
        "transport": "zapier_mcp",
        "endpoint_url": endpoint_url,
        "oauth_files_used": False,
        "upload_action": upload_action,
        "thumbnail_action": thumb_action,
        "media_strategy": media_strategy,
        "video_id": video_id,
        "watch_url": f"https://www.youtube.com/shorts/{video_id}",
        "privacy_status": initial_privacy,
        "thumbnail_status": thumbnail_status,
        "channel_phone_verified": phone_verified,
        "payload_preview": upload_payload,
        "upload_response_excerpt": str(upload_resp)[:1000],
        "thumbnail_response_excerpt": str(thumb_response)[:500] if thumb_response is not None else None,
        "status": "uploaded_private",
    }
    write_json(log_path, log_record)
    logger.info("Recorded upload_log.json for video_id=%s (privacy=%s).", video_id, initial_privacy)
    return log_record
