"""Main orchestrator CLI for the Zero-Laptop AP & TS YouTube Shorts AI Explainer Agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from modules.publish_gate import run_publish_gate
from modules.seo_generator import run_seo_generator
from modules.skill_builder import run_skill_builder
from modules.trend_scanner import run_trend_scanner
from modules.utils import (
    append_github_step_summary,
    get_logger,
    load_config,
    load_env_if_available,
    resolve_path,
)
from modules.video_generator import run_video_generator
from modules.zapier_mcp_uploader import run_zapier_mcp_uploader

logger = get_logger("main")

STAGES = ("trends", "skill", "video", "seo", "upload", "gate")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cloud-capable, zero-laptop AP & TS YouTube Shorts AI Explainer Agent."
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Path to configuration JSON file (default: config.json).",
    )
    parser.add_argument(
        "--stage",
        choices=("all", *STAGES),
        default="all",
        help="Run a single pipeline stage or 'all' stages sequentially.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run end-to-end validation using offline fixtures (no live API calls or uploads).",
    )
    parser.add_argument(
        "--skip-upload",
        action="store_true",
        help="Generate video, thumbnail, and SEO pack but simulate the Zapier MCP upload step.",
    )
    parser.add_argument(
        "--topic-override",
        default="",
        help="Optional custom headline override for the active skill & video.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_env_if_available()
    args = parse_args(argv)
    config = load_config(resolve_path(args.config))

    selected_stages = STAGES if args.stage == "all" else (args.stage,)
    logger.info(
        "Starting AP & TS Shorts pipeline | stages=%s | dry_run=%s | skip_upload=%s",
        ",".join(selected_stages),
        args.dry_run,
        args.skip_upload,
    )

    try:
        if "trends" in selected_stages:
            trends = run_trend_scanner(config, dry_run=args.dry_run)
            top = trends["top_trends"][0]
            logger.info(
                "Top #1 AP/TS Trend: %s (score=%.2f, views/hr=%.1f)",
                top["title"],
                top["composite_score"],
                top["views_per_hour"],
            )

        if "skill" in selected_stages:
            run_skill_builder(config, topic_override=args.topic_override or None)

        if "video" in selected_stages:
            run_video_generator(config, dry_run=args.dry_run)

        if "seo" in selected_stages:
            seo = run_seo_generator(config)
            logger.info(
                "SEO Title (%d chars): %s",
                seo["validation"]["title_length"],
                seo["title"],
            )

        if "upload" in selected_stages:
            run_zapier_mcp_uploader(
                config,
                dry_run=args.dry_run,
                skip_upload=args.skip_upload,
            )

        if "gate" in selected_stages:
            run_publish_gate(config, dry_run=args.dry_run or args.skip_upload)

        append_github_step_summary(
            f"### Pipeline Run Complete\n- **Stages:** `{', '.join(selected_stages)}`\n- **Mode:** `{'dry_run' if args.dry_run else 'live'}`"
        )
        logger.info("Pipeline completed successfully.")
        return 0
    except Exception as exc:
        logger.error("Pipeline failed: %s", exc)
        append_github_step_summary(f"### Pipeline Failed\n```\n{exc}\n```")
        return 1


if __name__ == "__main__":
    sys.exit(main())
