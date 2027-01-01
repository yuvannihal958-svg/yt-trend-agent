"""Automated dry-run & invariant validation tests for AP & TS YouTube Shorts Agent."""

from __future__ import annotations

import base64
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import yaml

from modules.publish_gate import CONTENT_ID_WARNING
from modules.seo_generator import run_seo_generator, validate_seo_pack
from modules.skill_builder import (
    build_scene_plan,
    classify_topic_archetype,
    resolve_duration_target,
)
from modules.trend_scanner import run_trend_scanner
from modules.utils import PROJECT_ROOT, evaluate_ap_ts_relevance, load_config
from modules.video_generator import (
    _build_gemini_tts_payload,
    _extract_gemini_audio,
    _generate_audio,
    _parse_pcm_sample_rate,
    _write_pcm_to_wav,
    compute_synced_timeline,
    ensure_telugu_script_narration,
    validate_telugu_script,
)
from modules.zapier_mcp_uploader import (
    _build_video_body,
    get_oauth_env_credentials,
    run_youtube_uploader,
)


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
        for name in ("client_secrets.json", "token.json"):
            matches = list(PROJECT_ROOT.rglob(name))
            self.assertEqual(matches, [], f"Forbidden OAuth JSON file found: {matches}")

    def test_oauth_env_credentials_and_video_body(self) -> None:
        with patch.dict(
            os.environ,
            {
                "YOUTUBE_CLIENT_ID": "  cid_123\n",
                "YOUTUBE_CLIENT_SECRET": '"csec_456"',
                "YOUTUBE_REFRESH_TOKEN": " rtok_\r\n 789 \t",
            },
            clear=False,
        ):
            cid, csec, rtok = get_oauth_env_credentials()
            self.assertEqual(cid, "cid_123")
            self.assertEqual(csec, "csec_456")
            self.assertEqual(rtok, "rtok_789")

        with patch.dict(
            os.environ,
            {"YOUTUBE_CLIENT_ID": "", "YOUTUBE_CLIENT_SECRET": "", "YOUTUBE_REFRESH_TOKEN": ""},
            clear=False,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                get_oauth_env_credentials()
            self.assertIn("YOUTUBE_REFRESH_TOKEN", str(ctx.exception))

        pack = run_seo_generator(self.config)
        body = _build_video_body(pack, self.config["youtube_upload"], privacy_status="private")
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertLess(len(", ".join(body["snippet"]["tags"])), 500)

        upload_res = run_youtube_uploader(self.config, dry_run=True)
        self.assertEqual(upload_res["transport"], "youtube_data_api_v3")
        self.assertEqual(upload_res["privacy_status"], "private")

    def test_workflow_cron_secrets_and_no_zapier_or_release_staging(self) -> None:
        wf_path = PROJECT_ROOT / ".github" / "workflows" / "daily_ap_ts_short.yml"
        self.assertTrue(wf_path.exists())
        wf_text = wf_path.read_text(encoding="utf-8")
        wf = yaml.safe_load(wf_text)

        triggers = wf.get("on", wf.get(True, {}))
        self.assertIn("schedule", triggers)
        self.assertIn("workflow_dispatch", triggers)
        crons = [entry["cron"] for entry in triggers["schedule"]]
        self.assertIn("30 9 * * *", crons)

        self.assertIn("secrets.YOUTUBE_API_KEY", wf_text)
        self.assertIn("secrets.YOUTUBE_CLIENT_ID", wf_text)
        self.assertIn("secrets.YOUTUBE_CLIENT_SECRET", wf_text)
        self.assertIn("secrets.YOUTUBE_REFRESH_TOKEN", wf_text)
        self.assertIn("secrets.GEMINI_API_KEY", wf_text)
        self.assertIn("GEMINI_TTS_VOICE", wf_text)
        self.assertIn("Tavi", wf_text)
        self.assertIn("AUTO_PUBLISH_AFTER_CHECK", wf_text)
        self.assertNotIn("ZAPIER_MCP_TOKEN", wf_text)
        self.assertNotIn("mcp.zapier.com", wf_text)
        self.assertNotIn("gh release create", wf_text)
        self.assertIn("Content ID", CONTENT_ID_WARNING)

    def test_gemini_tts_payload_pcm_wav_and_fallbacks(self) -> None:
        vg_cfg = dict(self.config["video_generator"])
        payload = _build_gemini_tts_payload("Namaskaram AP & TS!", voice_name=vg_cfg["gemini_tts_voice"])
        self.assertEqual(payload["generationConfig"]["responseModalities"], ["AUDIO"])
        self.assertEqual(
            payload["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"],
            "Tavi",
        )

        # Fake 0.1s mono 16-bit PCM at 24kHz
        raw_pcm = b"\x00\x00" * 2400
        mock_resp = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "inlineData": {
                                    "mimeType": "audio/pcm;rate=24000",
                                    "data": base64.b64encode(raw_pcm).decode("ascii"),
                                }
                            }
                        ]
                    }
                }
            ]
        }
        decoded, mime = _extract_gemini_audio(mock_resp)
        self.assertEqual(decoded, raw_pcm)
        rate = _parse_pcm_sample_rate(mime)
        self.assertEqual(rate, 24000)

        with tempfile.TemporaryDirectory() as tmp:
            audio_dir = Path(tmp) / "audio"
            audio_dir.mkdir(parents=True, exist_ok=True)
            wav_path = _write_pcm_to_wav(decoded, audio_dir / "test.wav", sample_rate=rate)
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getframerate(), 24000)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getnframes(), 2400)

            # 1. Manual audio override beats dry_run & Gemini TTS
            manual_file = audio_dir / "custom_voice.wav"
            manual_file.write_bytes(wav_path.read_bytes())
            with patch.dict(os.environ, {"MANUAL_AUDIO_PATH": str(manual_file)}, clear=False):
                out_path, source = _generate_audio("hello", 3.0, audio_dir, vg_cfg, dry_run=True)
            self.assertEqual(out_path, manual_file)
            self.assertEqual(source, "manual_file:custom_voice.wav")

            # 2. Gemini TTS ("Tavi") used when GEMINI_API_KEY is present (strictly pure Telugu script)
            telugu_line = "నమస్కారం! హైదరాబాద్ మెట్రో కొత్త మార్గాల వివరాలు తెలుసుకుందాం."
            fake_gemini_out = audio_dir / "voiceover_gemini.wav"
            fake_gemini_out.write_bytes(wav_path.read_bytes())
            with patch.dict(
                os.environ,
                {"MANUAL_AUDIO_PATH": "", "GEMINI_API_KEY": "fake_key_123", "GEMINI_TTS_VOICE": "Tavi"},
                clear=False,
            ), patch("modules.video_generator._generate_gemini_tts", return_value=fake_gemini_out) as mock_gem:
                out_path, source = _generate_audio(telugu_line, 3.0, audio_dir, vg_cfg, dry_run=False)
            mock_gem.assert_called_once()
            self.assertEqual(mock_gem.call_args.kwargs["voice_name"], "Tavi")
            self.assertEqual(mock_gem.call_args.kwargs["text"], telugu_line)
            self.assertEqual(out_path, fake_gemini_out)
            self.assertIn("gemini-tts:", source)
            self.assertTrue(source.endswith(":Tavi"))

            # 3. Clean fallback to edge-tts using native Telugu voice (`te-IN-MohanNeural`) when Gemini raises
            fake_edge_out = audio_dir / "voiceover.mp3"

            async def _fake_edge(text: str, voice: str, rate: str, out_mp3: Path) -> None:
                self.assertEqual(voice, "te-IN-MohanNeural")
                self.assertTrue(validate_telugu_script(text)[0])
                out_mp3.write_bytes(b"ID3" + b"\x00" * 1500)

            with patch.dict(
                os.environ,
                {"MANUAL_AUDIO_PATH": "", "GEMINI_API_KEY": "fake_key_123"},
                clear=False,
            ), patch("modules.video_generator._generate_gemini_tts", side_effect=RuntimeError("quota")), patch(
                "modules.video_generator._generate_edge_tts_async", side_effect=_fake_edge
            ):
                out_path, source = _generate_audio(telugu_line, 3.0, audio_dir, vg_cfg, dry_run=False)
            self.assertEqual(out_path, fake_edge_out)
            self.assertEqual(source, "edge-tts:te-IN-MohanNeural")

            # 4. Clean fallback to local ambient WAV when both Gemini & edge-tts fail
            with patch.dict(
                os.environ,
                {"MANUAL_AUDIO_PATH": "", "GEMINI_API_KEY": "fake_key_123"},
                clear=False,
            ), patch("modules.video_generator._generate_gemini_tts", side_effect=RuntimeError("quota")), patch(
                "modules.video_generator._generate_edge_tts_async", side_effect=RuntimeError("offline")
            ):
                out_path, source = _generate_audio(telugu_line, 1.5, audio_dir, vg_cfg, dry_run=False)
            self.assertTrue(out_path.exists())
            self.assertEqual(source, "local_synth_wav_fallback")

    def test_telugu_script_only_narration_validation(self) -> None:
        # Scene plan generated from English AP/TS title must output 100% native Telugu narration
        trend = {
            "title": "Hyderabad Metro Phase 2 New Routes Explained | Airport & Old City Update",
            "views_per_hour": 25000,
            "like_to_view_ratio": 0.06,
            "composite_score": 88.5,
            "ap_ts_filter": {"matched_strong_geo": ["hyderabad", "telangana", "hitec city"]},
        }
        scenes = build_scene_plan(trend, cut_seconds=2.4, config=self.config)
        self.assertGreaterEqual(len(scenes), 6)
        self.assertLessEqual(len(scenes), 15)
        for s in scenes:
            ok, reason = validate_telugu_script(s["narration"])
            self.assertTrue(ok, f"Scene {s['index']} narration failed Telugu-only check: {reason} | {s['narration']}")

        # Tenglish and mixed Latin/Telugu narration MUST be rejected
        ok_tenglish, _ = validate_telugu_script("Idhi chala mandi miss avthunnaru!")
        self.assertFalse(ok_tenglish)
        ok_mixed, _ = validate_telugu_script("ఆగండి! Hyderabad metro update.")
        self.assertFalse(ok_mixed)

        vg_cfg = dict(self.config["video_generator"])
        with self.assertRaises(ValueError):
            ensure_telugu_script_narration("Idhi Tenglish script", vg_cfg=vg_cfg, dry_run=True)

        pure_telugu = "ఇది పూర్తిగా తెలుగు లిపిలో ఉన్న వివరణ."
        self.assertEqual(
            ensure_telugu_script_narration(pure_telugu, vg_cfg=vg_cfg, dry_run=True),
            pure_telugu,
        )

    def test_dynamic_duration_policy_archetypes_and_sync(self) -> None:
        policy = self.config["duration_policy"]
        self.assertEqual(policy["min_seconds"], 60)
        self.assertEqual(policy["max_seconds"], 178)
        self.assertLess(policy["max_seconds"], 180)
        for arch in ("engineering_build", "science_contrast", "fable_twist", "ap_ts_explainer"):
            self.assertIn(arch, policy["archetypes"])
            target = resolve_duration_target(arch, self.config)
            self.assertGreaterEqual(target["target_seconds"], 60)
            self.assertLessEqual(target["target_seconds"], 178)
            self.assertGreaterEqual(target["target_beats"], 6)
            self.assertLessEqual(target["target_beats"], 15)

        # Archetype classification
        self.assertEqual(
            classify_topic_archetype({"title": "Hyderabad Metro Phase 2 Tunnel & Bridge Engineering"}),
            "engineering_build",
        )
        self.assertEqual(
            classify_topic_archetype({"title": "Solar vs Battery Storage Science Comparison"}),
            "science_contrast",
        )
        self.assertEqual(
            classify_topic_archetype({"title": "Ancient Temple Secret Story With a Twist"}),
            "fable_twist",
        )
        self.assertEqual(
            classify_topic_archetype({"title": "Andhra Pradesh Cabinet Update Today"}),
            "ap_ts_explainer",
        )

        # Verify dynamic beat counts + visual cues + pure Telugu narration for every archetype
        for arch, expected_beats in [
            ("engineering_build", 12),
            ("science_contrast", 9),
            ("fable_twist", 7),
            ("ap_ts_explainer", 8),
        ]:
            scenes = build_scene_plan(
                {
                    "title": "Hyderabad Metro Phase 2 Update",
                    "archetype": arch,
                    "ap_ts_filter": {"matched_strong_geo": ["hyderabad", "telangana"]},
                },
                config=self.config,
            )
            self.assertEqual(len(scenes), expected_beats)
            self.assertEqual(scenes[0]["role"], "HOOK")
            self.assertEqual(scenes[-1]["role"], "CTA")
            for s in scenes:
                for cue in ("camera_move", "cutaway_layer", "hazard_highlight", "payoff"):
                    self.assertTrue(s.get(cue), f"Missing visual cue '{cue}' in {arch} beat {s['index']}")
                ok, reason = validate_telugu_script(s["narration"])
                self.assertTrue(ok, f"{arch} beat {s['index']} narration invalid: {reason}")

        # Audio-synced timeline clamping tests
        short_tl = compute_synced_timeline(audio_duration=42.0, num_scenes=8, duration_policy=policy)
        self.assertEqual(short_tl["final_duration_seconds"], 60.0)
        self.assertTrue(short_tl["pad_audio"])
        self.assertAlmostEqual(sum(short_tl["beat_durations"]), 60.0, places=2)

        mid_tl = compute_synced_timeline(audio_duration=112.5, num_scenes=10, duration_policy=policy)
        self.assertEqual(mid_tl["final_duration_seconds"], 112.5)
        self.assertEqual(mid_tl["pacing_mode"], "exact_audio_sync")
        self.assertEqual(mid_tl["audio_tempo_factor"], 1.0)
        self.assertAlmostEqual(sum(mid_tl["beat_durations"]), 112.5, places=2)

        long_tl = compute_synced_timeline(audio_duration=210.0, num_scenes=12, duration_policy=policy)
        self.assertEqual(long_tl["final_duration_seconds"], 178.0)
        self.assertGreater(long_tl["audio_tempo_factor"], 1.0)
        self.assertLessEqual(long_tl["audio_tempo_factor"], 1.35)
        self.assertAlmostEqual(sum(long_tl["beat_durations"]), 178.0, places=2)


if __name__ == "__main__":
    unittest.main()
