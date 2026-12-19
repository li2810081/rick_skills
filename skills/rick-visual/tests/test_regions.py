"""Synthetic, local tests for the white-lock comparison CLI."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image


script = Path(__file__).resolve().parents[1] / "scripts" / "compare_regions.py"
spec = importlib.util.spec_from_file_location("region_check", script)
regions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(regions)


class RegionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.original, self.result, self.mask = (root / name for name in ("原图.png", "结果.png", "锁区.png"))
        self.image = Image.new("RGBA", (3, 130), (12, 44, 212, 255))
        self.image.save(self.original)
        self.image.save(self.result)
        self.lock = Image.new("L", self.image.size, 0)
        self.lock.putpixel((1, 0), 255)
        self.lock.putpixel((2, 129), 255)
        self.lock.save(self.mask)

    def check(self, expected, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = regions.main(["--original", str(self.original), "--result", str(self.result),
                                   "--mask", str(self.mask), *extra])
        report = json.loads(out.getvalue())
        self.assertEqual(status, expected, report)
        self.assertEqual(report["status"], ["pass", "fail", "error"][expected])
        return report

    def test_changed_background_ignored(self):
        self.image.putpixel((0, 0), (255, 255, 255, 0))
        self.image.save(self.result)
        report = self.check(0)
        self.assertTrue(report["exact_match"])
        self.assertEqual(report["locked_pixels"], 2)
        self.assertEqual(report["different_pixels"], 0)

    def test_tolerance_and_alpha(self):
        self.image.putpixel((1, 0), (13, 44, 211, 255))
        self.image.putpixel((2, 129), (12, 44, 212, 252))
        self.image.save(self.result)
        strict = self.check(1)
        self.assertEqual(strict["different_pixels"], 2)
        self.assertEqual(strict["max_channel_delta"], 3)
        self.assertEqual(self.check(1, "--tolerance", "2")["over_tolerance_pixels"], 1)
        allowed = self.check(0, "--tolerance", "3")
        self.assertFalse(allowed["exact_match"])
        self.assertEqual(allowed["over_tolerance_pixels"], 0)

    def test_signed_difference(self):
        self.image.putpixel((1, 0), (255, 44, 212, 255))
        self.image.save(self.result)
        self.assertEqual(self.check(1)["max_channel_delta"], 243)

    def test_invalid_tolerance(self):
        for bad in ("-1", "256", "1.5"):
            with self.subTest(bad=bad):
                self.check(2, "--tolerance", bad)

    def test_size_mismatch(self):
        Image.new("RGB", (1, 1)).save(self.result)
        self.assertIn("size mismatch", self.check(2)["error"])
        self.image.save(self.result)
        Image.new("L", (3, 129), 255).save(self.mask)
        self.assertIn("size mismatch", self.check(2)["error"])

    def test_empty_or_invalid_mask(self):
        for value in (0, 128):
            Image.new("L", self.image.size, value).save(self.mask)
            self.check(2)
        for rgba in ((255, 255, 255, 0), (255, 0, 0, 255)):
            Image.new("RGBA", self.image.size, rgba).save(self.mask)
            self.check(2)

    def test_missing_input(self):
        self.mask = self.mask.with_name("missing.png")
        self.check(2)


if __name__ == "__main__":
    unittest.main()
