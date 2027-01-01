# Zero-Laptop AP & TS YouTube Shorts AI Explainer Agent

A cloud-capable, **zero-paid-API** YouTube Shorts automation pipeline focused strictly on **Andhra Pradesh (AP) & Telangana (TS)** trending topics (Telugu / English / Tenglish). Runs daily at **3:00 PM IST (`30 9 * * *` UTC)** on GitHub Actions even when your laptop is powered off.

All YouTube upload, thumbnail, status-check, and privacy-switch operations run directly through **YouTube Data API v3** (`google-api-python-client` + `google-auth-oauthlib`) using OAuth2 environment variables / GitHub Secrets — **no `client_secrets.json` or `token.json` files** are ever stored in this repo.

---

## Architecture & Pipeline Stages

| Stage | Module | Output | Purpose |
| --- | --- | --- | --- |
| 1 | `modules/trend_scanner.py` | `runs/latest/trends.json` | Queries YouTube Data API v3 (`regionCode="IN"`) with AP/TS/Telugu seed queries; enforces strict AP/TS filter (rejects non-AP/TS topics); ranks top 5 by views/hr, like/view ratio, and subscriber velocity. |
| 2 | `modules/skill_builder.py` | `skills/active_trend_skill.md`, `runs/latest/scene_plan.json` | Generates 9:16 vertical pacing skill (2.0–2.5s cuts, Tenglish hooks, safe zones, caption rules, active beat sheet). |
| 3 | `modules/video_generator.py` | `runs/latest/output.mp4`, `runs/latest/thumbnail.png`, `runs/latest/render_manifest.json` | Renders kinetic HTML/SVG frames with Telugu font stack via headless Playwright/Chromium, voiceover priority (`MANUAL_AUDIO_PATH` / `manual.*` → **Gemini TTS `"Tavi"`** → free `edge-tts` → local ambient WAV), and `ffmpeg` (`1080x1920`, H.264, `yuv420p`, AAC, `+faststart`). |
| 4 | `modules/seo_generator.py` | `runs/latest/seo_pack.json`, `runs/latest/seo_pack.md` | Generates CTR title (`<70` chars), AP/TS hook description, 5–15 strictly **lowercase** `#hashtags`, and comma-separated tags strictly **`<500`** characters. |
| 5 | `modules/zapier_mcp_uploader.py` | `runs/latest/upload_log.json` | Resumable upload of `runs/latest/output.mp4` via `youtube.videos().insert()` as `privacyStatus="private"`, applies `runs/latest/thumbnail.png` via `youtube.thumbnails().set()` (when `CHANNEL_PHONE_VERIFIED=true`), and records `video_id`. |
| 6 | `modules/publish_gate.py` | `runs/latest/publish_gate_report.json` | Polls owner-level `youtube.videos().list(part="status,processingDetails")` with exponential backoff (up to 13 min) for `rejectionReason`/failures. Calls `videos().update()` to switch to `public` **only** when `AUTO_PUBLISH_AFTER_CHECK=true` and checks pass; otherwise keeps `private` and posts a manual YouTube Studio review summary/webhook. |

> **Important Content ID Notice:** YouTube Data API v3 does **NOT** expose full YouTube Studio Content ID or copyright-strike verdicts. Automated checks confirm upload/processing status and `rejectionReason` only. Keep `AUTO_PUBLISH_AFTER_CHECK=false` until you verify your audio/visual assets and review workflow in YouTube Studio.

---

## Zero-Laptop Cloud Setup (GitHub Actions)

### 1. Add GitHub Repository Secrets & Variables
Under **Repo → Settings → Secrets and variables → Actions**:

**Secrets:**
- `YOUTUBE_API_KEY` — Free YouTube Data API v3 key from Google Cloud Console (trend scanner).
- `YOUTUBE_CLIENT_ID` — Google OAuth2 Desktop/Web Client ID (with YouTube Data API v3 enabled).
- `YOUTUBE_CLIENT_SECRET` — Matching Google OAuth2 Client Secret.
- `YOUTUBE_REFRESH_TOKEN` — Refresh token authorized with scopes `youtube.upload` and `youtube`.
- `GEMINI_API_KEY` *(optional)* — Google AI Studio / Gemini API key for Gemini TTS voiceover (default voice: `"Tavi"`). Falls back cleanly to free `edge-tts` if unset or rate-limited.
- `NOTIFY_WEBHOOK_URL` *(optional)* — Free Discord, Slack, or `ntfy.sh` webhook for manual review alerts.

**Variables (optional):**
- `TTS_PROVIDER` — `auto` (default), `gemini`, or `edge`.
- `GEMINI_TTS_MODEL` — Defaults to `gemini-3.8-flash-tts`.
- `GEMINI_TTS_VOICE` — Defaults to `Tavi`.
- `MANUAL_AUDIO_PATH` — Optional path to a pre-recorded voiceover file for a run (highest priority; auto-detects `runs/latest/audio/manual.{wav,mp3,m4a,ogg,flac}` too).
- `AUTO_PUBLISH_AFTER_CHECK` — Defaults to `false` (recommended safe mode).
- `CHANNEL_PHONE_VERIFIED` — Defaults to `true` (set `false` to skip custom thumbnails).

### 2. Schedule & Manual Runs
- **Automatic Daily Run:** `30 9 * * *` (09:30 UTC = **3:00 PM IST** every day).
- **Manual Run:** Actions tab → **Daily AP & TS YouTube Short (3:00 PM IST)** → **Run workflow** (supports `dry_run`, `skip_upload`, `auto_publish_after_check`, and `topic_override`).

---

## Local Dry-Run & Verification

```bash
pip install -r requirements.txt
python -m playwright install chromium

# Run full offline dry-run (all 6 stages + actual 1080x1920 MP4 & 1280x720 thumbnail)
python main.py --dry-run

# Run validation test suite
python -m unittest discover -s tests -v
```
