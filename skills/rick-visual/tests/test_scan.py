"""Run from the skill root with python -B tests/test_scan.py. Requires ffmpeg and ffprobe."""
import csv
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "scan_index.py"
spec = importlib.util.spec_from_file_location("scan_index", SCRIPT)
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "源 素材"
        self.root.mkdir()
        self.csv = self.root / "video_meta.csv"
        self.clip = self.root / "B 片.MP4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=blue:size=96x48:rate=10:duration=1", "-f", "lavfi", "-i",
                        "sine=frequency=330:duration=1", "-c:v", "mpeg4", "-g", "5",
                        "-c:a", "aac", str(self.clip)], check=True)

    def invoke(self, *opts, code=0):
        p = subprocess.run([sys.executable, "-B", str(SCRIPT), "--dir", str(self.root),
                            *map(str, opts)], capture_output=True)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        result = json.loads(p.stdout)
        self.assertEqual(result["ok"], code == 0)
        return result

    def rows(self, path=None):
        with (path or self.csv).open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, scan.HEADER)
            return list(reader)

    def test_incremental_ids_missing_and_reappearance(self):
        self.assertEqual(self.invoke()["added_ids"], ["1"])
        self.assertEqual(self.invoke("--ffprobe", "no_such_probe")["reused"], 1)
        other = self.root / "A.mp4"
        shutil.copyfile(self.clip, other)
        self.assertEqual(self.invoke()["added_ids"], ["2"])
        saved = self.base / "outside.mp4"
        self.clip.rename(saved)
        self.assertEqual(self.invoke()["missing_ids"], ["1"])
        self.assertEqual(self.rows()[0]["missing"], "1")
        saved.rename(self.clip)
        self.assertEqual(self.invoke()["missing"], 0)
        self.assertEqual(self.rows()[0]["file_id"], "1")
        self.assertEqual(self.rows()[0]["missing"], "0")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(other),
                        "-an", "-c", "copy", str(self.clip)], check=True)
        report = self.invoke()
        self.assertEqual((report["scanned"], report["changed_ids"]), (1, ["1"]))
        self.assertEqual(self.rows()[0]["has_audio"], "0")
        self.assertEqual(self.invoke("--force", "--ffprobe", shutil.which("ffprobe"))["scanned"], 2)

    def test_rotation_keyframes_and_external_csv(self):
        out = self.base / "work" / "自定义.csv"
        (self.root / "nested").mkdir()
        (self.root / "nested" / "bad.mp4").write_bytes(b"not a movie")
        (self.root / "ignored.mov").write_bytes(b"ignored")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.clip), "-c", "copy",
                        "-metadata:s:v:0", "rotate=90", str(self.root / "Z.mp4")], check=True)
        self.assertEqual(self.invoke("--csv", out)["total"], 2)
        self.assertFalse(self.csv.exists())
        a, b = self.rows(out)
        self.assertEqual((a["orientation"], b["orientation"]), ("横屏", "竖屏"))
        self.assertEqual((b["width"], b["height"]), ("96", "48"))
        self.assertEqual(int(b["rotation"]) % 180, 90)
        self.assertEqual(a["has_audio"], "1")
        self.assertEqual(a["keyframe_count"], "2")
        self.assertEqual(a["keyframe_times_s"], "0.0|0.5")

    def test_legacy_refresh_and_bad_index_untouched(self):
        self.invoke()
        self.csv.write_bytes(self.csv.read_bytes().replace(b"scan_index.py/2", b"scan_index.py"))
        self.assertEqual(self.invoke()["scanned"], 1)
        self.assertEqual(self.rows()[0]["file_id"], "1")
        valid = self.csv.read_bytes()
        for bad in (b"", b"filename,note\nkeep,hello\n", valid + valid.splitlines(True)[1]):
            self.csv.write_bytes(bad)
            self.invoke("--force", code=2)
            self.assertEqual(self.csv.read_bytes(), bad)

    def test_probe_failure_preserves_previous_index_and_sources(self):
        self.invoke()
        original, index = self.clip.read_bytes(), self.csv.read_bytes()
        self.invoke("--csv", self.clip, code=2)
        self.assertEqual(self.clip.read_bytes(), original)
        self.invoke("--force", "--ffprobe", "no_such_probe", code=2)
        self.assertEqual(self.csv.read_bytes(), index)
        (self.root / "corrupt.mp4").write_bytes(b"bad data")
        self.invoke(code=2)
        self.assertEqual(self.csv.read_bytes(), index)

    def test_failed_replace_rolls_back(self):
        self.invoke()
        previous = self.csv.read_bytes()
        with patch.object(scan.os, "replace", side_effect=PermissionError("busy")):
            self.assertEqual(scan.scan(self.root, self.csv)["scanned"], 0)
            with self.assertRaises(PermissionError):
                scan.scan(self.root, self.csv, force=True)
        self.assertEqual(self.csv.read_bytes(), previous)
        self.assertEqual(set(self.root.iterdir()), {self.csv, self.clip})


if __name__ == "__main__":
    unittest.main()
