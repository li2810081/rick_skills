"""Decode a local video and produce a JSON report plus a three-column shot sheet."""
import argparse
from bisect import bisect_left
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import subprocess
import sys


def run(*cmd):
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    log = p.stderr.decode("utf-8", "replace")
    if p.returncode:
        raise ValueError(f"{cmd[0]} failed ({p.returncode})\n{log[-850:]}")
    return p.stdout, log


def decode(path, result):
    data, _ = run("ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                  "-show_streams", "-of", "json", path)
    streams = json.loads(data)["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ValueError("no video stream")
    audio = any(s["codec_type"] == "audio" for s in streams)
    result["audio"] = {"present": audio}
    src = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror",
           "-protocol_whitelist", "file,pipe", "-i", path,
           "-map", f"0:{video['index']}"]
    # wrapped_avframe gives timing for every decoded frame without writing raw video.
    sound = ["-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"] if audio else []
    raw, log = run(*src, "-vf", "blackdetect=d=0:pic_th=0.98:pix_th=0.04",
                   "-fps_mode", "passthrough", "-enc_time_base:v", video["time_base"],
                   "-c:v", "wrapped_avframe", "-f", "framecrc", "pipe:1", *sound)
    rows = [r.split(b",", 4) for r in raw.splitlines() if r.startswith(b"0,")]
    if not rows:
        raise ValueError("no video frames decoded")
    tick = float(Fraction(re.search(rb"#tb 0: (\d+/\d+)", raw)[1].decode()))
    w, h = map(int, re.search(rb"#dimensions 0: (\d+)x(\d+)", raw).groups())
    pts = [int(r[2]) for r in rows]
    if any(y < x for x, y in zip(pts, pts[1:])):
        raise ValueError("decoded frame timestamps out of order")
    times = [round((p - pts[0]) * tick, 8) for p in pts]
    last = int(rows[-1][3]) * tick
    if last <= 0:
        last = times[-1] - times[-2] if len(times) > 1 else float(video.get("duration", 0))
    duration = round(times[-1] + last, 6)
    if duration <= 0:
        raise ValueError("no measurable video duration")
    result["video"] = dict(width=w, height=h, frames=len(rows), duration_s=duration)
    if audio:
        peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", log)
        if peak and peak[1] != "-inf":
            result["audio"]["peak_dbfs"] = float(peak[1])
    blacks = re.findall(r"black_start:([\d.eE+-]+) black_end:([\d.eE+-]+)", log)
    result["black_segments_s"] = [[round(float(t) - pts[0] * tick, 4) for t in pair]
                                  for pair in blacks]
    if blacks:
        result["warnings"].append(f"review {len(blacks)} dark interval(s), including fades")
    return src, times


def contacts(src, times, cuts, result, out):
    from PIL import Image, ImageDraw

    v = result["video"]
    ratio = v["width"] / v["height"]
    w = max(160, min(420, round(408 * ratio)))
    h = max(96, min(408, round(420 / ratio)))
    edges = [0.0, *cuts, v["duration_s"]]
    ids = []
    for a, b in zip(edges, edges[1:]):
        lo, hi = bisect_left(times, a), bisect_left(times, b) - 1
        if lo > hi:
            raise ValueError(f"no frame in cut interval {a:g}-{b:g}s")
        d = min(.12, (b - a) / 4)
        ids += [min(hi, max(lo, bisect_left(times, t))) for t in (a + d, (a + b) / 2, b - d)]
    unique = sorted(set(ids))
    select = "+".join(f"eq(n,{i})" for i in unique)
    vf = (f"select='{select}',scale={w}:{h}:force_original_aspect_ratio=decrease,"
          f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,format=rgb24")
    raw, _ = run(*src, "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1")
    stride = w * h * 3
    if len(raw) != stride * len(unique):
        raise ValueError("incomplete contact sheet decode")
    indexes = dict(zip(unique, range(len(unique))))
    sheet = Image.new("RGB", (3 * w, (h + 23) * (len(edges) - 1)), "#11161c")
    draw = ImageDraw.Draw(sheet)
    for i, idx in enumerate(ids):
        px = indexes[idx] * stride
        x, y = i % 3 * w, i // 3 * (h + 23)
        sheet.paste(Image.frombytes("RGB", (w, h), raw[px:px + stride]), (x, y))
        label = ("IN", "MID", "OUT")[i % 3]
        draw.text((x + 7, y + h + 4), f"{i // 3 + 1:02}  {label}  {times[idx]:.3f}s", fill="white")
    sheet.save(out / "contact.jpg", quality=92)
    result["contact_sheet"] = "contact.jpg"
    result["samples_s"] = [[round(times[j], 5) for j in ids[i:i + 3]]
                           for i in range(0, len(ids), 3)]


def check(args, result):
    if not args.video.is_file():
        raise ValueError("input video not found")
    src, times = decode(str(args.video.resolve()), result)
    errors, v = result["errors"], result["video"]
    for key in ("width", "height"):
        target = getattr(args, key)
        if target and v[key] != target:
            errors.append(f"{key}: {v[key]} != {target}")
    if args.duration and abs(v["duration_s"] - args.duration) > args.tolerance + 1e-7:
        errors.append(f"duration: {v['duration_s']}s vs {args.duration}s")
    audio = result["audio"]
    if args.require_audio and not audio["present"]:
        errors.append("missing audio track")
    if audio["present"] and audio.get("peak_dbfs", -100) <= -80:
        (errors if args.require_audio else result["warnings"]).append("silent or empty audio")
    if args.cuts and args.cuts[-1] >= v["duration_s"]:
        raise ValueError("cut outside decoded video")
    contacts(src, times, args.cuts, result, args.out_dir)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("video", type=Path)
    p.add_argument("--duration", type=float, help="expected seconds")
    p.add_argument("--tolerance", type=float, default=.10, help="allowed duration error in seconds")
    p.add_argument("--width", type=int)
    p.add_argument("--height", type=int)
    p.add_argument("--require-audio", action="store_true")
    p.add_argument("--cuts", default="", help="comma-separated internal edit points in seconds")
    p.add_argument("--out-dir", type=Path, required=True)
    args = p.parse_args()
    try:
        args.cuts = sorted(set(float(t) for t in args.cuts.split(","))) if args.cuts else []
    except ValueError:
        p.error("--cuts must contain comma-separated seconds")
    values = [args.duration, args.width, args.height, *args.cuts]
    if any(v is not None and (v <= 0 or not math.isfinite(v)) for v in values):
        p.error("expected sizes, duration and cut points must be positive")
    if not math.isfinite(args.tolerance) or args.tolerance < 0:
        p.error("--tolerance must be finite and nonnegative")
    if args.video.resolve() in [(args.out_dir / f).resolve() for f in ("contact.jpg", "report.json")]:
        p.error("output would overwrite input")
    result = {"input": args.video.name, "target": {k: v for k, v in vars(args).items()
              if k not in ("video", "out_dir")}, "errors": [], "warnings": []}
    code = 0
    try:
        args.out_dir.mkdir(exist_ok=True, parents=True)
        check(args, result)
    except (ImportError, OSError) as e:
        code = 2
        result["errors"].append(str(e))
    except (ValueError, KeyError, ArithmeticError, TypeError) as e:
        result["errors"].append(str(e).replace(str(args.video.resolve()), args.video.name))
    result["ok"] = not result["errors"]
    try:
        (args.out_dir / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")
    except OSError as e:
        code, result["ok"] = 2, False
        result["errors"].append(str(e))
    print(json.dumps(result))
    return code or int(not result["ok"])


if __name__ == "__main__":
    sys.exit(main())
