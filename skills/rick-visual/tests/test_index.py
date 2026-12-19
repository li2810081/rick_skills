import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(HERE))
import write_video_index as index


def tag(fid, start=0, stop=8, **fields):
    return dict(file_id=fid, product_in=start, product_out=stop, use_flag="Y", **fields)


class IndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.meta = self.root / "video_meta.csv"
        self.meta.write_text("file_id,filename,duration_s\n10,甲.mp4,8\n2,乙.mp4,12\n", encoding="utf-8-sig")
        self.tags = self.root / "tags.json"
        self.output = self.root / "index.csv"
        self.argv = [str(HERE / "write_video_index.py"), "--dir", str(self.root), "--tags", str(self.tags)]

    def run_cli(self, data, valid=True):
        self.tags.write_text(json.dumps(data), encoding="utf-8")
        before = self.output.read_bytes() if self.output.exists() else None
        proc = subprocess.run([sys.executable, "-B", "-S", "-X", "utf8", *self.argv],
                              capture_output=True, encoding="utf-8")
        if valid:
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        else:
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertEqual(self.output.read_bytes() if self.output.exists() else None, before)
        return proc.stdout

    def read_rows(self):
        self.assertTrue(self.output.read_bytes().startswith(b"\xef\xbb\xbf"))
        with self.output.open(encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            self.assertEqual(reader.fieldnames, index.HEADER)
            self.assertEqual(len(reader.fieldnames), 16)
            return list(reader)

    def test_merge_update_sort(self):
        self.run_cli([tag(10, note="保留,\n换行")])
        first, = self.read_rows()
        report = self.run_cli({"videos": [tag(2)]})
        self.assertEqual([r["file_id"] for r in self.read_rows()], ["2", "10"])
        self.assertIn("videos=2", report)
        self.run_cli([tag("2", 1.5, 4.75, note="更新")])
        updated, kept = self.read_rows()
        self.assertEqual(kept, first)
        self.assertEqual((updated["note"], updated["product_dur"]), ("更新", "3.25"))
        self.run_cli([])
        self.assertEqual(self.read_rows(), [updated, kept])

    def test_reject_bad_batch(self):
        self.run_cli([tag(10)])
        for batch in ([tag(2), tag("2")], [tag(2), tag(99)], [tag(2, -1)], [tag(2, 1, 1)],
                      [tag(2, 2, 1)], [tag(2, 0, 12.01)], [tag(2, "NaN")],
                      [tag(2, 0, "Infinity")], [tag(2, True)], [tag(2, shot_size="错")]):
            with self.subTest(batch=batch):
                self.run_cli(batch, valid=False)

    def test_identity_conflict(self):
        self.run_cli([tag(10)])
        self.run_cli([tag(2, filename="错.mp4")], valid=False)
        self.meta.write_text("file_id,filename,duration_s\n10,新.mp4,8\n2,乙.mp4,12\n", encoding="utf-8")
        self.run_cli([tag(2)], valid=False)
        self.run_cli([tag(10)], valid=False)

    def test_partial_metadata(self):
        self.run_cli([tag(10)])
        self.meta.write_text("file_id,filename,duration_s\n2,乙.mp4,12\n", encoding="utf-8")
        self.run_cli([tag(2)])
        self.assertEqual([r["file_id"] for r in self.read_rows()], ["2", "10"])

    def test_bad_metadata(self):
        self.run_cli([tag(10)])
        for rows in ("2,乙.mp4,12\n2,错.mp4,12", "2,乙.mp4,NaN", "2,乙.mp4,inf", "2,乙.mp4,"):
            with self.subTest(rows=rows):
                self.meta.write_text("file_id,filename,duration_s\n" + rows, encoding="utf-8")
                self.run_cli([tag(2)], valid=False)

    def test_invalid_existing_index(self):
        self.run_cli([tag(10)])
        header, row = self.output.read_bytes().splitlines(keepends=True)
        for corrupt in (b"wrong,header\n", header + row + row, header + b"2,test\n"):
            with self.subTest(corrupt=corrupt):
                self.output.write_bytes(corrupt)
                self.run_cli([tag(2)], valid=False)

    def test_custom_path_replace_failure(self):
        self.output = self.root / "other.csv"
        self.argv += ["--index", str(self.output)]
        self.run_cli([tag(10)])
        self.assertFalse((self.root / "index.csv").exists())
        self.tags.write_text(json.dumps([tag(2)]), encoding="utf-8")
        old = self.output.read_bytes()
        files = set(self.root.iterdir())
        with patch.object(sys, "argv", self.argv), patch.object(sys, "stderr"):
            for target, method in ((index.os, "replace"), (csv.DictWriter, "writerows")):
                with patch.object(target, method, side_effect=PermissionError) as fail:
                    with self.assertRaises(SystemExit) as error:
                        index.main()
                    fail.assert_called_once()
                    self.assertEqual(error.exception.code, 2)
                    self.assertEqual(self.output.read_bytes(), old)
                    self.assertEqual(set(self.root.iterdir()), files)

    def test_missing_video_cannot_be_tagged(self):
        self.run_cli([tag(10)])
        self.meta.write_text("file_id,filename,duration_s,missing\n10,甲.mp4,8,1\n", encoding="utf-8-sig")
        self.run_cli([tag(10)], valid=False)


if __name__ == "__main__":
    unittest.main()
