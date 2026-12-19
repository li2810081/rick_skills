"""Local integration tests. Run from the skill directory with python tests/test_video.py."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_video.py"


class VideoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.video = self.root / "试 片.mp4"
        self.out = self.root / "review"

    def make(self, color="blue", audio=None):
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
               f"color={color}:s=160x240:r=25:d=1"]
        if audio:
            cmd += ["-f", "lavfi", "-i", audio, "-c:a", "aac"]
        subprocess.run(cmd + ["-c:v", "mpeg4", "-movflags", "+faststart", str(self.video)], check=True)

    def run_check(self, code, *args):
        p = subprocess.run([sys.executable, "-B", str(CHECK), str(self.video), "--out-dir",
                            str(self.out), *args], capture_output=True)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        report = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(p.stdout), report)
        self.assertEqual(report["ok"], code == 0)
        return report

    def test_black_warns_only_and_cuts_are_bracketed(self):
        # Audio runs longer than the video. Check the actual picture duration.
        self.make("black", "sine=frequency=440:duration=1.5")
        r = self.run_check(0, "--duration", "1", "--width", "160", "--height", "240",
                           "--require-audio", "--cuts", "0.4,0.8")
        self.assertTrue(r["warnings"] and r["black_segments_s"])
        self.assertEqual(r["video"]["frames"], 25)
        self.assertEqual(r["video"]["duration_s"], 1)
        self.assertGreater(r["audio"]["peak_dbfs"], -80)
        for row, a, b in zip(r["samples_s"], [0, .4, .8], [.4, .8, 1]):
            self.assertTrue(a <= row[0] <= row[1] <= row[2] < b)
        self.assertEqual(len(r["samples_s"]), 3)
        with Image.open(self.out / r["contact_sheet"]) as image:
            image.verify()

    def test_missing_audio_only_fails_when_requested(self):
        self.make()
        self.run_check(0)
        r = self.run_check(1, "--require-audio")
        self.assertIn("missing audio track", r["errors"])

    def test_silent_track_and_wrong_target(self):
        self.make(audio="anullsrc=r=44100:d=1")
        r = self.run_check(1, "--duration", "1.3", "--height", "1080", "--width", "1920",
                           "--require-audio")
        for word in ("silent", "duration", "height", "width"):
            self.assertIn(word, " ".join(r["errors"]))

    def test_truncated_video_with_readable_header(self):
        self.make(audio="sine=d=1")
        data = self.video.read_bytes()
        self.video.write_bytes(data[:len(data) // 2])
        subprocess.run(["ffprobe", "-v", "error", "-show_streams", str(self.video)],
                       check=True, capture_output=True)
        r = self.run_check(1, "--duration", "1", "--require-audio")
        self.assertTrue(r["errors"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
