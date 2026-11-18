# -*- coding: utf-8 -*-
"""
全片按秒抽帧，生成"网格拼帧图"，供大模型识别镜头边界与内容。

设计要点（对应混剪打标场景）：
  - 每个视频一张独立网格图 grids/grid_IDxx.jpg，从左到右、从上到下 = 时间轴
  - 每帧左上角打 IDxx（黄色），右上角打 t=Ns（白色），秒数即采样时刻
  - 大模型看图：连续相似帧=同一镜头；画面突变处=镜头切点；读 t 得 in/out 秒数
  - overview.jpg = 所有视频网格图垂直拼接（快速总览）

仅依赖 ffmpeg（不依赖 Pillow）。

用法:
  python extract_contact.py --dir <素材目录> [--csv <video_meta.csv>] \
      [--out <输出目录>] [--interval 1.0] [--cols 8] [--cell-w 180] [--cell-h 320] \
      [--only 1,2]

  --interval  抽帧间隔秒，默认 1.0
  --cols      每行帧数，默认 8
  --only      只处理指定 file_id，逗号分隔（小样先行用）
"""
import os, sys, csv, math, argparse, subprocess

import env as _env
DEFAULT_FFMPEG = _env.ffmpeg()
DEFAULT_FONT = _env.font_file() or ""


def find_ffmpeg(explicit):
    if explicit and os.path.isfile(explicit):
        return explicit
    if os.path.isfile(DEFAULT_FFMPEG):
        return DEFAULT_FFMPEG
    return "ffmpeg"


def esc_font(path):
    return path.replace("\\", "/").replace(":", "\\:")


def load_rows(csv_path):
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return [r for r in rows if str(r.get("missing", "0")) != "1"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--csv", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--cols", type=int, default=8)
    ap.add_argument("--cell-w", type=int, default=180)
    ap.add_argument("--cell-h", type=int, default=320)
    ap.add_argument("--font", default=DEFAULT_FONT)
    ap.add_argument("--ffmpeg", default=None)
    ap.add_argument("--only", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    meta = args.csv or os.path.join(root, "video_meta.csv")
    out = args.out or os.path.join(root, "_contact")
    if not os.path.isfile(meta):
        alt = os.path.join(root, "index.csv")
        if os.path.isfile(alt):
            meta = alt
        else:
            print(f"ERROR: meta csv not found: {meta}")
            sys.exit(2)

    ffmpeg = find_ffmpeg(args.ffmpeg)
    grids_dir = os.path.join(out, "grids")
    os.makedirs(grids_dir, exist_ok=True)

    rows = load_rows(meta)
    if args.only:
        want = {int(x) for x in args.only.split(",") if x.strip()}
        rows = [r for r in rows if int(r["file_id"]) in want]
    font = esc_font(args.font)

    grids = []
    for r in rows:
        fid = str(r["file_id"]).zfill(2)
        label = f"ID{fid}"
        fn = r["filename"]
        src = os.path.join(root, fn)
        if not os.path.isfile(src):
            print(f"  !! missing file: {fn}")
            continue
        dur = float(r.get("duration_s") or 0) or 30.0
        n_frames = max(1, int(math.ceil(dur / args.interval)))
        rows_n = math.ceil(n_frames / args.cols)
        filled = rows_n * args.cols
        grid_path = os.path.join(grids_dir, f"grid_{fid}.jpg")

        vf = (
            f"fps={1.0/args.interval},"
            f"scale={args.cell_w-2}:{args.cell_h-2}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={args.cell_w}:{args.cell_h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"drawtext=fontfile='{font}':text='{label}':fontsize=20:fontcolor=yellow:"
            f"box=1:boxcolor=black@0.75:boxborderw=3:x=5:y=5,"
            f"drawtext=fontfile='{font}':text='t=%{{n}}s':fontsize=19:fontcolor=white:"
            f"box=1:boxcolor=black@0.75:boxborderw=3:x=5:y=h-th-5,"
            f"tpad=stop_mode=add:stop_duration={max(0,(filled-n_frames))/ (1.0/args.interval):.3f},"
            f"tile={args.cols}x{rows_n}:margin=2:padding=2:color=gray"
        )
        cmd = [ffmpeg, "-y", "-v", "error", "-i", src,
               "-vf", vf, "-frames:v", "1", "-q:v", "2", grid_path]
        rr = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rr.returncode != 0 or not os.path.isfile(grid_path):
            print(f"  !! extract failed: {fn}\n     {rr.stderr.strip()[:260]}")
            continue
        grids.append(grid_path)
        print(f"  grid ID{fid}: {fn}  ({n_frames}帧/{dur}s -> {args.cols}x{rows_n})")

    if not grids:
        print("ERROR: no grids generated")
        sys.exit(3)

    # 各网格宽度相同（cols*cell_w），可垂直拼接
    overview = os.path.join(out, "overview.jpg")
    if len(grids) == 1:
        import shutil
        shutil.copyfile(grids[0], overview)
    else:
        cmd = [ffmpeg, "-y", "-v", "error"]
        for g in grids:
            cmd += ["-i", g]
        fc = "".join(f"[{i}:v]" for i in range(len(grids)))
        fc += f"vstack=inputs={len(grids)}[out]"
        cmd += ["-filter_complex", fc, "-map", "[out]", "-q:v", "2", overview]
        rr = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if rr.returncode != 0:
            print(f"WARN: vstack failed, grids still saved individually: {rr.stderr.strip()[:200]}")

    print(f"\noverview: {overview}")
    print(f"grids dir: {grids_dir}")
    print(f"interval={args.interval}s cols={args.cols} videos={len(grids)}")
    print("读图法：每帧左上ID、右上t=Ns；连续相似帧=同一镜头，画面突变=切点，t=in/out秒。")


if __name__ == "__main__":
    main()
