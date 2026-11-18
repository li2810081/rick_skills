# -*- coding: utf-8 -*-
"""
批量拼帧：把多条视频的均匀抽帧压到一张图里，供大模型一次看多条。

解决的核心问题：700 条素材若每条一张图，看图次数 = 700，成本不可接受。
本脚本支持 --per-sheet 4 或 6，把 4-6 条视频拼一张，看图次数降到 1/4 ~ 1/6。

用法:
  python extract_batch.py --dir <素材目录> [--csv <video_meta.csv>]
      [--out <输出目录>] [--per-sheet 4] [--frames 6] [--cell-w 220] [--cell-h 390]

输出:
  <out>/sheets/sheet_001.jpg ...  每张含 per-sheet 行，每行 = 一条视频的 frames 帧
  每格左上标 IDxx，左下标 t=Ns
"""
import os, sys, csv, math, argparse, subprocess

import env as _env
DEFAULT_FFMPEG = _env.ffmpeg()
DEFAULT_FONT = _env.font_file() or ""


def find_ffmpeg(p):
    if p and os.path.isfile(p):
        return p
    return DEFAULT_FFMPEG if os.path.isfile(DEFAULT_FFMPEG) else "ffmpeg"


def load_rows(csv_path):
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [r for r in rows if str(r.get("missing", "0")) != "1"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--csv", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--per-sheet", type=int, default=4)
    ap.add_argument("--frames", type=int, default=6)
    ap.add_argument("--cell-w", type=int, default=220)
    ap.add_argument("--cell-h", type=int, default=390)
    ap.add_argument("--font", default=DEFAULT_FONT)
    ap.add_argument("--ffmpeg", default=None)
    ap.add_argument("--only", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    meta = args.csv or os.path.join(root, "video_meta.csv")
    out = args.out or os.path.join(root, "_contact")
    if not os.path.isfile(meta):
        sys.exit(f"ERROR: {meta} not found")

    ffmpeg = find_ffmpeg(args.ffmpeg)
    tmp = os.path.join(out, "tmp")
    sheets_dir = os.path.join(out, "sheets")
    os.makedirs(tmp, exist_ok=True)
    os.makedirs(sheets_dir, exist_ok=True)
    font = args.font.replace("\\", "/").replace(":", "\\:")

    rows = load_rows(meta)
    if args.only:
        want = {int(x) for x in args.only.split(",") if x.strip()}
        rows = [r for r in rows if int(r["file_id"]) in want]

    strips = []
    for r in rows:
        fid = str(r["file_id"]).zfill(2)
        src = os.path.join(root, r["filename"])
        if not os.path.isfile(src):
            print(f"  !! missing {r['filename']}")
            continue
        dur = float(r.get("duration_s") or 30) or 30.0
        # 均匀取 frames 帧
        fps_expr = args.frames / dur
        strip = os.path.join(tmp, f"s{fid}.jpg")
        vf = (
            f"fps={fps_expr:.6f},"
            f"scale={args.cell_w-2}:{args.cell_h-2}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={args.cell_w}:{args.cell_h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"drawtext=fontfile='{font}':text='ID{fid}':fontsize=20:fontcolor=yellow:"
            f"box=1:boxcolor=black@0.8:boxborderw=3:x=4:y=4,"
            f"drawtext=fontfile='{font}':text='t=%{{pts\\:hms}}':fontsize=18:fontcolor=white:"
            f"box=1:boxcolor=black@0.8:boxborderw=3:x=4:y=h-th-4,"
            f"tile={args.frames}x1:margin=1:padding=1:color=gray"
        )
        cmd = [ffmpeg, "-y", "-v", "error", "-i", src, "-vf", vf,
               "-frames:v", "1", "-q:v", "3", strip]
        rr = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rr.returncode != 0 or not os.path.isfile(strip):
            print(f"  !! fail {r['filename']}: {rr.stderr.strip()[:150]}", flush=True)
            continue
        strips.append((fid, strip, dur))
        print(f"  [{len(strips)}/{len(rows)}] ID{fid} {r['filename'][:36]} ok", flush=True)

    # 分组成 sheet
    n = args.per_sheet
    for i in range(0, len(strips), n):
        group = strips[i:i + n]
        sheet = os.path.join(sheets_dir, f"sheet_{i//n+1:03d}.jpg")
        if len(group) == 1:
            import shutil
            shutil.copyfile(group[0][1], sheet)
        else:
            cmd = [ffmpeg, "-y", "-v", "error"]
            for _, sp, _ in group:
                cmd += ["-i", sp]
            fc = "".join(f"[{j}:v]" for j in range(len(group)))
            fc += f"vstack=inputs={len(group)}[out]"
            cmd += ["-filter_complex", fc, "-map", "[out]", "-q:v", "2", sheet]
            subprocess.run(cmd, capture_output=True, text=True)
        ids = ",".join(g[0] for g in group)
        print(f"  {os.path.basename(sheet)} <- ID{ids}")

    print(f"\nsheets: {sheets_dir}")
    print(f"videos={len(strips)} per_sheet={n} -> {math.ceil(len(strips)/n)} 张图")
    try:
        inside = os.path.abspath(out).startswith(os.path.abspath(root))
        _env.trace(root, {"tool": "extract_batch", "videos": len(strips),
                          "sheets": math.ceil(len(strips)/n), "frames": args.frames,
                          "out": os.path.basename(out) if inside else os.path.abspath(out),
                          "out_inside_dir": bool(inside)})
    except Exception:
        pass
    print("读图法：每行=一条视频(IDxx)，从左到右时间轴，t=为第几个采样点(总帧数=视频秒数/帧数)")


if __name__ == "__main__":
    main()
