"""End-to-end local CLI tests. Requires FFmpeg with lavfi and libx264."""
import cmath
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

CUT = Path(__file__).resolve().parents[1] / "scripts" / "cut.py"


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *args])


class CutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        for color in ("red", "lime", "blue"):
            audio = ["-f", "lavfi", "-i", "sine=frequency=440:d=1"] if color == "red" else []
            ffmpeg("-f", "lavfi", "-i", f"color={color}:s=160x120:r=25:d=1", *audio,
                   "-c:v", "mpeg4", "-c:a", "aac", str(cls.root / f"{color}.mp4"))
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:d=1", str(cls.root / "音乐.wav"))

    def setUp(self):
        self.plan = dict(width=120, height=160, fps=25, duration=1.2, shots=[
            {"id": "open", "src": "red.mp4", "in": .2, "out": .6, "sound": 1},
            {"id": "demo", "src": "lime.mp4", "in": .24, "out": .64},
            {"id": "close", "src": "red.mp4", "out": .4, "sound": 1}],
            audio=[dict(src="音乐.wav", shot="demo", offset=.08, duration=.64, gain=.5)],
            variants={"alt": {"shot": "demo", "src": "blue.mp4", "in": .4}})

    def invoke(self, *args, error=None):
        path = self.root / "剪辑 计划.json"
        path.write_text(json.dumps(self.plan, ensure_ascii=False), encoding="utf8")
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(CUT), str(path), *args],
                           capture_output=True, encoding="utf8")
        self.assertEqual(p.returncode, 2 if error else 0, p.stderr)
        if error:
            self.assertIn(error, p.stderr)
        else:
            return json.loads(p.stdout)

    def test_render_and_replace_only_middle_shot(self):
        for variant, channel in [(None, 1), ("alt", 2)]:
            path = self.root / f"{variant or '主版'}.mp4"
            args = ["--variant", variant] if variant else []
            info = self.invoke(*args, "--out", str(path))
            self.assertEqual(info["duration_s"], 1.2)
            self.assertEqual([float(t) for t in info["cuts"].split(",")], [.4, .8])
            self.assertEqual(info["audio_inputs"], 3)
            probe = json.loads(subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                "stream=duration:frame=best_effort_timestamp_time", "-of", "json", str(path)]))
            self.assertEqual(float(probe["streams"][0]["duration"]), 1.2)
            self.assertEqual([float(f["best_effort_timestamp_time"]) for f in probe["frames"]],
                             [i / 25 for i in range(30)])
            # Decode every frame. Green changes to blue only at frames 10-19.
            rgb = ffmpeg("-i", str(path), "-vf", "scale=1:1", "-pix_fmt", "rgb24",
                         "-f", "rawvideo", "-")
            channels = [p.index(max(p)) for p in struct.iter_unpack("BBB", rgb)]
            self.assertEqual(channels, [0] * 10 + [channel] * 10 + [0] * 10)
            raw = ffmpeg("-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-")
            samples = struct.unpack(f"<{len(raw)//2}h", raw)
            self.assertAlmostEqual(len(samples) / 8000, 1.2, delta=.04)
            # Probe 50 ms windows for the original (440 Hz) and music (880 Hz).
            for start, expected in [(.16, [True, False]), (.41, [False, False]),
                                    (.56, [False, True]), (.92, [True, True])]:
                block = samples[round(start * 8000):round(start * 8000) + 400]
                levels = [abs(sum(x * cmath.exp(2j * math.pi * f * i / 8000)
                                  for i, x in enumerate(block))) / 400 for f in (440, 880)]
                self.assertEqual([value > 200 for value in levels], expected, (start, levels))

    def test_refuse_overwrite(self):
        path = self.root / "occupied.mp4"
        path.write_bytes(b"original")
        self.invoke("--out", str(path), error="new .mp4 path")
        self.assertEqual(path.read_bytes(), b"original")

    def test_invalid_duration_and_source_ranges(self):
        self.plan["duration"] = 1.5
        self.invoke(error="Expected 1.5 seconds")
        self.plan["duration"] = 1.2
        self.plan["audio"][0]["duration"] = .85
        self.invoke(error="Audio exceeds")
        self.plan["shots"][0]["out"] = 1.2
        self.invoke(error="source too short")

    def test_reject_invalid_variants(self):
        self.invoke("--variant", "unknown", error="unknown")
        alt = self.plan["variants"]["alt"]
        alt["shot"] = "absent"
        self.invoke("--variant", "alt", error="unknown variant target")
        alt.update({"shot": "demo", "in": .8})
        self.invoke("--variant", "alt", error="source too short")
        del alt["src"]
        self.invoke("--variant", "alt", error="replacement src")

    def test_duplicate_variant(self):
        self.plan["variants"]["alt"].update(src="./lime.mp4", **{"in": .24})
        self.invoke("--variant", "alt", error="unchanged replacement")


if __name__ == "__main__":
    unittest.main(verbosity=2)
