# Zero-Laptop AP & TS YouTube Shorts AI Explainer Agent

A cloud-capable, **zero-paid-API** YouTube Shorts automation pipeline focused strictly on **Andhra Pradesh (AP) & Telangana (TS)** trending topics (Telugu / English / Tenglish). Runs daily at **3:00 PM IST (`30 9 * * *` UTC)** on GitHub Actions even when your laptop is powered off.

All YouTube upload, thumbnail, and privacy-switch mutations route through **Zapier MCP** (`https://mcp.zapier.com/api/v1/connect`) — **no `client_secrets.json` or `token.json` files** are stored in this repo.

---

## Architecture & Pipeline Stages

| Stage | Module | Output | Purpose |
| --- | --- | --- | --- |
| 1 | `modules/trend_scanner.py` | `runs/latest/trends.json` | Queries YouTube Data API v3 (`regionCode="IN"`) with AP/TS/Telugu seed queries; enforces strict AP/TS filter (rejects non-AP/TS topics); ranks top 5 by views/hr, like/view ratio, and subscriber velocity. |
| 2 | `modules/skill_builder.py` | `skills/active_trend_skill.md`, `runs/latest/scene_plan.json` | Generates 9:16 vertical pacing skill (2.0–2.5s cuts, Tenglish hooks, safe zones, caption rules, active beat sheet). |
| 3 | `modules/video_generator.py` | `runs/latest/output.mp4`, `runs/latest/thumbnail.png`, `runs/latest/render_manifest.json` | Renders kinetic HTML/SVG frames with Telugu font stack via headless Playwright/Chromium, free `edge-tts` narration (with local ambient WAV fallback), and `ffmpeg` (`1080x1920`, H.264, `yuv420p`, AAC, `+faststart`). |
| 4 | `modules/seo_generator.py` | `runs/latest/seo_pack.json`, `runs/latest/seo_pack.md` | Generates CTR title (`<70` chars), AP/TS hook description, 5–15 strictly **lowercase** `#hashtags`, and comma-separated tags strictly **`<500`** characters. |
| 5 | `modules/zapier_mcp_uploader.py` | `runs/latest/upload_log.json` | Uploads `output.mp4` via Zapier MCP `Upload Video` as `privacy_status="private"`, applies `thumbnail.png` via `Update Video Thumbnail` (if channel is phone-verified), and records `video_id`. |
| 6 | `modules/publish_gate.py` | `runs/latest/publish_gate_report.json` | Polls processing status with exponential backoff (up to 13 min) for `rejectionReason`/failures. Switches to `public` **only** when `AUTO_PUBLISH_AFTER_CHECK=true` and checks pass; otherwise keeps `private` and posts a manual YouTube Studio review summary/webhook. |

> **Important Content ID Notice:** YouTube Data API v3 does **NOT** expose full YouTube Studio Content ID or copyright-strike verdicts. Automated checks confirm upload/processing status and `rejectionReason` only. Keep `AUTO_PUBLISH_AFTER_CHECK=false` until you verify your audio/visual assets and review workflow in YouTube Studio.

---

## Repository Structure

```text
.
├── .github/workflows/daily_ap_ts_short.yml   # Daily 15:00 IST (09:30 UTC) + workflow_dispatch
├── modules/
│   ├── utils.py                              # Config, logging, strict AP/TS matcher
│   ├── trend_scanner.py                      # Stage 1
│   ├── skill_builder.py                      # Stage 2
│   ├── video_generator.py                    # Stage 3
│   ├── seo_generator.py                      # Stage 4
│   ├── zapier_mcp_uploader.py                # Stage 5 (Zapier MCP)
│   └── publish_gate.py                       # Stage 6
├── skills/active_trend_skill.md              # Auto-updated each run
├── runs/latest/                              # Runtime outputs (gitignored)
├── tests/test_pipeline.py                    # Unit & invariant validation suite
├── config.json
├── requirements.txt
├── main.py
├── .env.example
└── .gitignore
```

---

## Zero-Laptop Cloud Setup (GitHub Actions)

### 1. Enable YouTube Actions on Zapier MCP
1. Go to [mcp.zapier.com](https://mcp.zapier.com) and confirm your YouTube account is connected.
2. Confirm these actions are enabled on your MCP server:
   - **YouTube: Upload Video** (`youtube_upload_video` — receives `tags` as a list)
   - **YouTube: Update Video Thumbnail** (`youtube_update_video_thumbnail` — requires phone-verified YouTube channel)
   - **YouTube: Make API GET Request** (`youtube_make_api_get_request` — used by Stage 6 for owner-level status & `rejectionReason` checks without local OAuth files)
   - **YouTube: Make API Mutating Request** (`youtube_make_api_mutating_request` — used only when `AUTO_PUBLISH_AFTER_CHECK=true` to switch `privacyStatus` to `public`)
   - **YouTube: Find Video** (`youtube_find_video` — fallback check)
3. Copy your Zapier MCP connection token.

### 2. Add GitHub Repository Secrets & Variables
Under **Repo → Settings → Secrets and variables → Actions**:

**Secrets:**
- `YOUTUBE_API_KEY` — Free YouTube Data API v3 key from Google Cloud Console.
- `ZAPIER_MCP_TOKEN` — Your Zapier MCP Bearer connection token.
- `NOTIFY_WEBHOOK_URL` *(optional)* — Free Discord, Slack, or `ntfy.sh` webhook for manual review alerts.

**Variables (optional):**
- `ZAPIER_MCP_URL` — Defaults to `https://mcp.zapier.com/api/v1/connect`.
- `AUTO_PUBLISH_AFTER_CHECK` — Defaults to `false` (recommended safe mode).
- `CHANNEL_PHONE_VERIFIED` — Defaults to `true` (set `false` to skip custom thumbnails).
- `PUBLIC_VIDEO_URL` / `PUBLIC_THUMBNAIL_URL` — Leave blank in CI to use the workflow's built-in free temporary GitHub Release staging (automatically deleted right after upload).

### 3. Schedule & Manual Runs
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
