"""Incremental, nonrecursive MP4 metadata scan. One video_meta.csv per source folder."""
import argparse
import csv
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HEADER = ("file_id filename duration_s width height orientation fps codec pix_fmt "
          "bitrate_kbps size_mb rotation has_audio audio_info keyframe_count "
          "keyframe_times_s _size_bytes _mtime_ns _scanner missing").split()
VERSION = "scan_index.py/2"


def probe(path, executable):
    def read(*args):
        p = subprocess.run([executable, "-v", "error", "-protocol_whitelist", "file",
                            "-f", "mov", *args, "-of", "json", str(path)],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
        if p.returncode or p.stderr.strip():
            raise ValueError(f"{path.name}: ffprobe error {p.stderr.decode('utf8', 'replace')[-500:]}")
        return json.loads(p.stdout)

    info = read("-show_streams", "-show_format")
    fmt = info["format"]
    v = next((s for s in info["streams"] if s["codec_type"] == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    if not v:
        raise ValueError(f"{path.name}: no video stream")
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    seconds = float(v.get("duration") or fmt["duration"])
    w, h = int(v["width"]), int(v["height"])
    if not math.isfinite(seconds) or seconds <= 0 or min(w, h) <= 0:
        raise ValueError(f"{path.name}: invalid video dimensions or duration")
    tags = v.get("tags", {})
    rotation = next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s),
                    tags.get("rotate", tags.get("rotation", "")))
    angle = math.radians(float(rotation or 0))
    ratio = v.get("sample_aspect_ratio", "1:1")
    sar = float(Fraction(ratio.replace(":", "/"))) if ratio not in ("N/A", "0:1") else 1
    # Preserve encoded width/height; only orientation describes the displayed image.
    diff = (w * sar - h) * (abs(math.cos(angle)) - abs(math.sin(angle)))
    rate = v.get("avg_frame_rate")
    fps = float(Fraction(v["r_frame_rate"] if rate in (None, "0/0", "0/1") else rate))
    frames = read("-select_streams", str(v["index"]), "-skip_frame", "nokey",
                  "-show_entries", "frame=best_effort_timestamp_time")
    times = [float(row["best_effort_timestamp_time"]) for row in frames["frames"]]
    if not times or not all(map(math.isfinite, times)) or fps <= 0:
        raise ValueError(f"{path.name}: unusable timing")
    return dict(duration_s=round(seconds, 3), width=w, height=h, rotation=rotation,
                orientation="方形" if abs(diff) < 1e-5 else "横屏" if diff > 0 else "竖屏",
                fps=round(fps, 3), codec=v["codec_name"], pix_fmt=v.get("pix_fmt", ""),
                bitrate_kbps=round(int(fmt["bit_rate"]) / 1000) if fmt.get("bit_rate") else "",
                has_audio=int(bool(a)), audio_info="" if not a else
                f"{a['codec_name']}/{a.get('sample_rate', '')}/{a.get('channels', '')}ch",
                keyframe_count=len(times), keyframe_times_s="|".join(str(round(t, 3)) for t in times))


def previous(out):
    if out.suffix.lower() != ".csv" or ":" in out.name or out.is_symlink():
        raise ValueError("Use a regular .csv file for the metadata index")
    if not out.exists():
        return {}
    if not out.is_file() or out.stat().st_nlink > 1:
        raise ValueError("Refusing a linked or non-file output")
    rows, ids = {}, set()
    with out.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if reader.fieldnames != HEADER:
            raise ValueError("Incompatible video_meta.csv header")
        for row in reader:
            name, fid = row["filename"], row["file_id"]
            if (None in row or None in row.values() or not name.lower().endswith(".mp4")
                    or "/" in name or "\\" in name or name in rows or not fid.isdecimal()
                    or int(fid) < 1 or int(fid) in ids or row["missing"] not in ("0", "1")
                    or not row["_size_bytes"].isdecimal() or not row["_mtime_ns"].isdecimal()):
                raise ValueError(f"Invalid or duplicate metadata row {reader.line_num}")
            rows[name] = row
            ids.add(int(fid))
    return rows


def inventory(root):
    files = {}
    for path in sorted(root.iterdir()):
        if path.suffix.lower() != ".mp4":
            continue
        if path.is_symlink():
            raise ValueError(f"Expected a regular local MP4: {path.name}")
        if path.is_file():
            st = path.stat()
            files[path.name] = (str(st.st_size), str(st.st_mtime_ns))
    return files


def scan(root, out, force=False, ffprobe="ffprobe"):
    if any(str(p).startswith(("//", "\\\\")) for p in (root, out)):
        raise ValueError("Only local paths are supported")
    old = previous(out)
    files = inventory(root)
    rows = []
    fresh, changed, missing = [], [], []
    new_id = 1 + max((int(r["file_id"]) for r in old.values()), default=0)
    scanned = 0
    for name, stamp in files.items():
        row = old.get(name)
        if row is None:
            row = dict(filename=name, file_id=str(new_id))
            new_id += 1
            fresh.append(row["file_id"])
        elif stamp != (row["_size_bytes"], row["_mtime_ns"]):
            changed.append(row["file_id"])
        elif not force and row["_scanner"] == VERSION:
            rows.append(dict(row, missing=0))
            continue
        metadata = probe(root / name, ffprobe)
        rows.append(dict(metadata, filename=name, file_id=row["file_id"], missing=0,
                         _scanner=VERSION, _size_bytes=stamp[0], _mtime_ns=stamp[1],
                         size_mb=round(int(stamp[0]) / 1048576, 2)))
        scanned += 1
    for name, row in old.items():
        if name not in files:
            rows.append(dict(row, missing=1))
            missing.append(row["file_id"])
    report = dict(ok=True, csv=str(out), total=len(rows), scanned=scanned,
                  reused=len(files) - scanned, added=len(fresh), changed=len(changed),
                  missing=len(missing), added_ids=fresh, changed_ids=changed, missing_ids=missing)
    if not scanned and out.exists() and all(str(row["missing"]) == old[row["filename"]]["missing"]
                                            for row in rows):
        return report
    rows.sort(key=lambda row: int(row["file_id"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                    dir=out.parent, delete=False)
    temp = Path(f.name)
    try:
        with f:
            writer = csv.DictWriter(f, fieldnames=HEADER)
            writer.writeheader()
            writer.writerows(rows)
            f.flush()
            os.fsync(f.fileno())
        if inventory(root) != files or previous(out) != old:
            raise ValueError("Files or index changed during scan; retry")
        os.replace(temp, out)
    finally:
        temp.unlink(missing_ok=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    try:
        root = args.dir.absolute()
        out = (args.csv or root / "video_meta.csv").absolute()
        report = scan(root, out, args.force, args.ffprobe)
    except Exception as exc:
        print(json.dumps(dict(ok=False, error=str(exc))))
        return 2
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
