#!/usr/bin/env python3
"""Unit and FFmpeg integration tests for video_prep.py and install.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import install as installer  # noqa: E402
import video_prep  # noqa: E402


class TestHelpers(unittest.TestCase):
    def test_timestamp_parsing_and_formatting(self) -> None:
        self.assertEqual(video_prep.parse_timestamp("42"), 42.0)
        self.assertEqual(video_prep.parse_timestamp("01:30"), 90.0)
        self.assertEqual(video_prep.parse_timestamp("01:02:03.5"), 3723.5)
        self.assertEqual(video_prep.format_timestamp(90.2), "01:30")
        self.assertEqual(video_prep.format_timestamp(3723), "01:02:03")
        self.assertEqual(video_prep.format_filename_ts(90), "01m30s")
        self.assertEqual(video_prep.format_filename_ts(3723), "01h02m03s")
        with self.assertRaises(ValueError):
            video_prep.parse_timestamp("-5")

    def test_resolve_mode_matrix(self) -> None:
        self.assertEqual(video_prep.resolve_mode("direct", "text", 5000), "direct")
        self.assertEqual(video_prep.resolve_mode("dual", "av", 60), "dual")
        self.assertEqual(video_prep.resolve_mode("text", "av", 60), "text")

        self.assertEqual(video_prep.resolve_mode("auto", "av", 600), "direct")
        self.assertEqual(video_prep.resolve_mode("auto", "av", 1200), "direct")
        self.assertEqual(video_prep.resolve_mode("auto", "av", 1201), "dual")

        self.assertEqual(video_prep.resolve_mode("auto", "vision", 120), "dual")
        self.assertEqual(video_prep.resolve_mode("auto", "vision", 3600), "dual")

        self.assertEqual(video_prep.resolve_mode("auto", "text", 120), "text")
        self.assertEqual(video_prep.resolve_mode("auto", "text", 3600), "text")

    def test_hamming_distance(self) -> None:
        self.assertEqual(video_prep.hamming_distance(0b1010, 0b1010), 0)
        self.assertEqual(video_prep.hamming_distance(0b1010, 0b0011), 2)

    def test_format_subtitles_all_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)

            # 1. Bilibili JSON
            bili_json = tmp_dir / "bili.json"
            bili_json.write_text(
                json.dumps(
                    {
                        "body": [
                            {"from": 0.5, "to": 4.0, "content": "Hello"},
                            {"from": 5.0, "to": 9.0, "content": "Hello"},
                            {"from": 8.0, "to": 12.0, "content": "World"},
                            {"from": 25.0, "to": 30.0, "content": "Next"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            out_bili = tmp_dir / "bili.txt"
            res_bili = video_prep.format_subtitles_file(bili_json, out_bili, merge_window=18)
            self.assertEqual(res_bili["entries"], 3)
            self.assertEqual(res_bili["lines"], 2)
            self.assertEqual(
                out_bili.read_text(encoding="utf-8"),
                "[00:00] Hello World\n[00:25] Next\n",
            )

            # 2. WebVTT with inline tags & duplicate consecutive cue
            vtt = tmp_dir / "sub.vtt"
            vtt.write_text(
                "WEBVTT\n\n"
                "00:00:01.000 --> 00:00:03.000\n"
                "<c>First</c> line\n\n"
                "00:00:03.000 --> 00:00:05.000\n"
                "First line\n\n"
                "00:00:22.000 --> 00:00:25.000\n"
                "Second <b>section</b>\n",
                encoding="utf-8",
            )
            out_vtt = tmp_dir / "vtt.txt"
            video_prep.format_subtitles_file(vtt, out_vtt, merge_window=18)
            self.assertEqual(
                out_vtt.read_text(encoding="utf-8"),
                "[00:01] First line\n[00:22] Second section\n",
            )

            # 3. SRT
            srt = tmp_dir / "sub.srt"
            srt.write_text(
                "1\n00:00:02,000 --> 00:00:05,000\nAlpha\n\n"
                "2\n00:00:30,000 --> 00:00:35,000\nBeta\n",
                encoding="utf-8",
            )
            out_srt = tmp_dir / "srt.txt"
            video_prep.format_subtitles_file(srt, out_srt, merge_window=18)
            self.assertEqual(
                out_srt.read_text(encoding="utf-8"),
                "[00:02] Alpha\n[00:30] Beta\n",
            )


class TestInstaller(unittest.TestCase):
    def test_dry_run_and_roundtrip_installs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            fake_proj = Path(tmp) / "proj"
            fake_home.mkdir()
            fake_proj.mkdir()

            # Dry run creates nothing
            actions = installer.install_target(
                target="claude",
                root_dir=fake_home,
                project_dir=None,
                uninstall=False,
                dry_run=True,
            )
            self.assertTrue(len(actions) > 0)
            self.assertFalse((fake_home / ".claude").exists())

            # Antigravity plugin install + uninstall
            installer.install_target("antigravity-plugin", fake_home, None, False, False)
            plugin_dir = fake_home / ".gemini" / "config" / "plugins" / "video-summary"
            self.assertTrue((plugin_dir / "plugin.json").is_file())
            self.assertTrue((plugin_dir / "assets" / "logo.svg").is_file())
            self.assertTrue((plugin_dir / "skills" / "video-summary" / "SKILL.md").is_file())
            self.assertTrue(
                (plugin_dir / "skills" / "video-summary" / "scripts" / "video_prep.py").is_file()
            )
            installer.install_target("antigravity-plugin", fake_home, None, True, False)
            self.assertFalse(plugin_dir.exists())

            # Claude install + uninstall
            installer.install_target("claude", fake_home, None, False, False)
            claude_dir = fake_home / ".claude" / "skills" / "video-summary"
            self.assertTrue((claude_dir / "SKILL.md").is_file())
            self.assertTrue((claude_dir / "references" / "harness_matrix.md").is_file())
            installer.install_target("claude", fake_home, None, True, False)
            self.assertFalse(claude_dir.exists())

            # Project install + uninstall
            installer.install_target("project", fake_home, str(fake_proj), False, False)
            proj_dir = fake_proj / ".agents" / "skills" / "video-summary"
            self.assertTrue((proj_dir / "SKILL.md").is_file())
            installer.install_target("project", fake_home, str(fake_proj), True, False)
            self.assertFalse(proj_dir.exists())


class TestCliAndFfmpegIntegration(unittest.TestCase):
    def run_cli(self, *args: str) -> dict | list:
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "video_prep.py"), *args],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"CLI failed: {proc.stderr}")
        return json.loads(proc.stdout)

    def test_doctor(self) -> None:
        report = self.run_cli("doctor")
        assert isinstance(report, dict)
        for key in ("python", "platform", "yt_dlp", "ffmpeg", "ffprobe", "pillow", "asr", "warnings"):
            self.assertIn(key, report)
        self.assertTrue(report["ffmpeg"])
        self.assertTrue(report["ffprobe"])

    def test_synthetic_video_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            sample = tmp_dir / "sample.mp4"
            cmd = [
                "ffmpeg",
                "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=640x360:r=25:d=8,drawbox=x=50:y=50:w=200:h=100:color=white:t=fill",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
                "-f", "lavfi", "-i", "color=c=green:s=640x360:r=25:d=8,drawbox=x=350:y=120:w=220:h=150:color=yellow:t=fill",
                "-f", "lavfi", "-i", "sine=frequency=550:duration=8",
                "-f", "lavfi", "-i", "color=c=red:s=640x360:r=25:d=8,drawbox=x=150:y=200:w=300:h=90:color=cyan:t=fill",
                "-f", "lavfi", "-i", "sine=frequency=660:duration=8",
                "-filter_complex", "[0:v][1:a][2:v][3:a][4:v][5:a]concat=n=3:v=1:a=1[v][a]",
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(sample),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)

            # 1. inspect
            info = self.run_cli("inspect", str(sample))
            assert isinstance(info, dict)
            self.assertAlmostEqual(info["duration"], 24.0, delta=0.5)
            self.assertEqual(info["recommended_modes"], {"av": "direct", "vision": "dual", "text": "text"})

            # 2. prepare --capability av (direct + keyframes)
            out_av = tmp_dir / "out_av"
            res_av = self.run_cli(
                "prepare", str(sample),
                "--out", str(out_av),
                "--capability", "av",
                "--with-keyframes",
                "--scene-threshold", "0.2",
                "--min-interval", "3",
            )
            assert isinstance(res_av, dict)
            self.assertEqual(res_av["mode"], "direct")
            self.assertTrue(Path(res_av["compact_video"]).is_file())
            self.assertGreaterEqual(res_av["keyframe_count"], 3)
            self.assertTrue(Path(res_av["sheets"][0]).is_file())

            # 3. prepare --capability vision (dual)
            out_vis = tmp_dir / "out_vis"
            res_vis = self.run_cli(
                "prepare", str(sample),
                "--out", str(out_vis),
                "--capability", "vision",
                "--scene-threshold", "0.2",
                "--min-interval", "3",
                "--audio-chunk-min", "1",
            )
            assert isinstance(res_vis, dict)
            self.assertEqual(res_vis["mode"], "dual")
            self.assertGreaterEqual(len(res_vis["audio_chunks"]), 1)
            self.assertGreaterEqual(res_vis["keyframe_count"], 3)
            self.assertTrue(Path(res_vis["sheets"][0]).is_file())

            # 4. prepare --capability text (skips video/keyframe generation)
            sub_json = tmp_dir / "sub.json"
            sub_json.write_text(
                json.dumps({"body": [{"from": 1.0, "to": 4.0, "content": "Test line"}]}),
                encoding="utf-8",
            )
            out_txt = tmp_dir / "out_txt"
            res_txt = self.run_cli(
                "prepare", str(sample),
                "--out", str(out_txt),
                "--capability", "text",
                "--subtitle-file", str(sub_json),
            )
            assert isinstance(res_txt, dict)
            self.assertEqual(res_txt["mode"], "text")
            self.assertIsNone(res_txt["compact_video"])
            self.assertEqual(res_txt["keyframe_count"], 0)
            self.assertTrue(Path(res_txt["transcript_path"]).is_file())

            # 5. extract-frame
            out_exact = tmp_dir / "exact"
            frames = self.run_cli(
                "extract-frame", str(sample),
                "--timestamps", "2,12,20",
                "--out", str(out_exact),
            )
            assert isinstance(frames, list)
            self.assertEqual(len(frames), 3)
            for item in frames:
                self.assertTrue(Path(item["path"]).is_file())


if __name__ == "__main__":
    unittest.main()
