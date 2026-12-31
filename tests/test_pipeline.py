"""Automated dry-run & invariant validation tests for AP & TS YouTube Shorts Agent."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

from modules.publish_gate import CONTENT_ID_WARNING
from modules.seo_generator import run_seo_generator, validate_seo_pack
from modules.trend_scanner import run_trend_scanner
from modules.utils import PROJECT_ROOT, evaluate_ap_ts_relevance, load_config


class TestPipelineInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.config = load_config(PROJECT_ROOT / "config.json")

    def test_strict_ap_ts_filter_accepts_ap_ts_and_telugu(self) -> None:
        cases = [
            (
                "Hyderabad Metro Phase 2 Airport Link Update",
                "Telangana government corridor expansion",
                ["hyderabad", "telangana"],
                "TS Daily",
            ),
            (
                "Amaravati & Vizag Growth Plan Explained",
                "Andhra Pradesh coastal IT & CRDA update",
                ["amaravati", "vizag", "ap"],
                "AP Pulse",
            ),
            (
                "తెలంగాణలో కొత్త AI హబ్ అప్డేట్",
                "హైదరాబాద్ గచ్చిబౌలిలో కొత్త ఉద్యోగాలు",
                ["తెలంగాణ"],
                "Telugu Tech",
            ),
        ]
        for title, desc, tags, ch in cases:
            verdict = evaluate_ap_ts_relevance(title, desc, tags, ch, self.config)
            self.assertTrue(verdict["accepted"], f"Should accept AP/TS topic: {title} ({verdict})")

    def test_strict_ap_ts_filter_rejects_non_ap_ts(self) -> None:
        rejected_cases = [
            (
                "Mumbai Coastal Road Traffic Guide",
                "Updates from Maharashtra and Pune expressway",
                ["mumbai", "maharashtra"],
                "Mumbai News",
            ),
            (
                "Delhi NCR Metro Delay | Hindi News",
                "Noida and Gurgaon commuters impacted",
                ["delhi", "noida", "hindi news"],
                "NCR Live",
            ),
            (
                "Bengaluru Rain Alert | Karnataka Weather",
                "Heavy showers in Bangalore Whitefield",
                ["bengaluru", "karnataka"],
                "Kannada Watch",
            ),
            (
                "Apple Launches New Laptop Chip",
                "Fast apps and great battery life for creators",
                ["apple", "laptop", "apps"],
                "Global Tech",
            ),
        ]
        for title, desc, tags, ch in rejected_cases:
            verdict = evaluate_ap_ts_relevance(title, desc, tags, ch, self.config)
            self.assertFalse(verdict["accepted"], f"Should reject non-AP/TS topic: {title} ({verdict})")
            self.assertTrue(verdict["rejection_reason"])

    def test_dry_run_trends_filters_cleanly(self) -> None:
        out_path = PROJECT_ROOT / "runs" / "latest" / "trends.json"
        res = run_trend_scanner(self.config, dry_run=True, output_path=out_path)
        self.assertEqual(res["accepted_count"], 5)
        self.assertGreaterEqual(res["rejected_count"], 4)
        for item in res["top_trends"]:
            self.assertTrue(item["ap_ts_filter"]["accepted"])

    def test_seo_constraints(self) -> None:
        pack = run_seo_generator(self.config)
        report = validate_seo_pack(pack, self.config)
        self.assertTrue(report["valid"], f"SEO validation failed: {report['errors']}")
        self.assertLess(len(pack["title"]), 70)
        self.assertLessEqual(pack["title"].lower().count("explained"), 1)
        self.assertGreaterEqual(len(pack["hashtags"]), 5)
        self.assertLessEqual(len(pack["hashtags"]), 15)
        for tag in pack["hashtags"]:
            self.assertTrue(tag.startswith("#"))
            self.assertEqual(tag, tag.lower())
        self.assertLess(len(pack["tags_csv"]), 500)

    def test_zero_google_oauth_files_in_repo(self) -> None:
        forbidden = [
            "client_secrets.json",
            "token.json",
        ]
        for name in forbidden:
            matches = list(PROJECT_ROOT.rglob(name))
            self.assertEqual(matches, [], f"Forbidden direct OAuth file found: {matches}")

    def test_workflow_cron_and_secret_wiring(self) -> None:
        wf_path = PROJECT_ROOT / ".github" / "workflows" / "daily_ap_ts_short.yml"
        self.assertTrue(wf_path.exists())
        wf_text = wf_path.read_text(encoding="utf-8")
        wf = yaml.safe_load(wf_text)

        # In YAML 1.1, top-level key 'on' parses as boolean True
        triggers = wf.get("on", wf.get(True, {}))
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        crons = [entry["cron"] for entry in triggers["schedule"]]
        self.assertIn("30 9 * * *", crons)

        self.assertIn("secrets.YOUTUBE_API_KEY", wf_text)
        self.assertIn("secrets.ZAPIER_MCP_TOKEN", wf_text)
        self.assertIn("https://mcp.zapier.com/api/v1/connect", wf_text)
        self.assertIn("AUTO_PUBLISH_AFTER_CHECK", wf_text)
        self.assertIn("Content ID", CONTENT_ID_WARNING)


if __name__ == "__main__":
    unittest.main()
