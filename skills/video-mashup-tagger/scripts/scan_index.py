# -*- coding: utf-8 -*-
"""
增量扫描视频素材目录，维护视频级技术元数据 video_meta.csv。

核心特性（解决"不想每次 ffmpeg 切帧重扫"）：
  1. 每个视频的 size + mtime 作为指纹写入 CSV。下次运行若指纹未变，直接跳过 ffprobe。
  2. 新增文件才扫描；已存在文件只做指纹比对，不重复解码关键帧。
  3. 文件被删除/改名时，对应行标记为 missing=1，不直接删除。

产物定位：
  - video_meta.csv = 视频级技术参数（本脚本产出，自动生成，勿手改）
  - index.csv      = 镜头级打标表（大模型看拼帧后填，一行一个镜头，混剪时 AI 读它挑镜头）

用法:
  python scan_index.py --dir <素材目录> [--csv <输出路径>] [--force] [--ffprobe <路径>]

  --dir      必填，视频素材目录
  --csv      可选，元数据输出路径，默认 <dir>/video_meta.csv
  --force    可选，忽略指纹强制全量重扫（换 ffprobe 版本/怀疑数据陈旧时用）
"""
import os, sys, json, csv, argparse, subprocess

import env as _env
DEFAULT_FFPROBE_CANDIDATES = [_env.ffprobe()]

# 自动采集列
AUTO_COLS = [
    "file_id", "filename", "duration_s", "width", "height", "orientation",
    "fps", "codec", "pix_fmt", "bitrate_kbps", "size_mb", "rotation",
    "has_audio", "audio_info", "keyframe_count", "keyframe_times_s",
]
# 内部指纹列
STATE_COLS = ["_size_bytes", "_mtime_ns", "_scanner", "missing"]

HEADER = AUTO_COLS + STATE_COLS


def find_ffprobe(explicit):
    if explicit:
        return explicit
    for c in DEFAULT_FFPROBE_CANDIDATES:
        if os.path.isfile(c) or c == "ffprobe":
            return c
    return "ffprobe"


def run_json(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        return None
    try:
        return json.loads(r.stdout)
    except Exception:
        return None


def probe_file(ffprobe, path):
    # 容器 + 全部流，一次拿到基础元数据
    j = run_json([
        ffprobe, "-v", "error",
        "-show_entries",
        "format=duration,size,bit_rate:"
        "stream=index,codec_type,codec_name,width,height,r_frame_rate,pix_fmt,"
        "display_aspect_ratio,nb_frames,duration,sample_rate,channels:"
        "stream_tags=rotate",
        "-of", "json", path,
    ])
    if not j:
        return None
    fmt = j.get("format", {})
    streams = j.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"), {})
    au = next((s for s in streams if s.get("codec_type") == "audio"), None)

    def gf(d, k):
        try:
            return float(d.get(k))
        except Exception:
            return 0.0

    w = int(vs.get("width") or 0)
    h = int(vs.get("height") or 0)
    if w and h:
        orientation = "竖屏" if h > w else ("横屏" if w > h else "方形")
    else:
        orientation = ""

    rotation = ""
    tags = vs.get("tags") or {}
    for k in ("rotate", "rotation"):
        if k in tags:
            rotation = tags[k]
            break

    fps = vs.get("r_frame_rate", "")
    if "/" in str(fps):
        try:
            a, b = fps.split("/")
            fps = round(int(a) / int(b), 3)
        except Exception:
            pass

    # 关键帧时间戳缓存：skip_frame nokey 只解关键帧，避免全量逐帧解码
    kf = run_json([
        ffprobe, "-v", "error", "-skip_frame", "nokey",
        "-select_streams", "v:0",
        "-show_entries", "frame=best_effort_timestamp_time",
        "-of", "json", path,
    ])
    times = []
    if kf:
        for fr in kf.get("frames", []):
            try:
                times.append(round(float(fr.get("best_effort_timestamp_time", "0")), 3))
            except Exception:
                pass

    audio = ""
    if au:
        audio = f"{au.get('codec_name','')}/{au.get('sample_rate','')}/{au.get('channels','')}ch"

    return {
        "duration_s": round(gf(fmt, "duration"), 3),
        "width": w, "height": h, "orientation": orientation,
        "fps": fps,
        "codec": vs.get("codec_name", ""),
        "pix_fmt": vs.get("pix_fmt", ""),
        "bitrate_kbps": round(gf(fmt, "bit_rate") / 1000) if fmt.get("bit_rate") else "",
        "size_mb": round(gf(fmt, "size") / 1024 / 1024, 2) if fmt.get("size") else "",
        "rotation": rotation,
        "has_audio": 1 if au else 0,
        "audio_info": audio,
        "keyframe_count": len(times),
        "keyframe_times_s": "|".join(str(t) for t in times),
    }


def read_existing(csv_path):
    if not os.path.isfile(csv_path):
        return [], {}
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows, {r.get("filename", ""): r for r in rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--csv", default=None)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ffprobe", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    if not os.path.isdir(root):
        print(f"ERROR: dir not found: {root}")
        sys.exit(2)
    out = args.csv or os.path.join(root, "video_meta.csv")
    ffprobe = find_ffprobe(args.ffprobe)

    files = sorted(f for f in os.listdir(root) if f.lower().endswith(".mp4"))
    existing, idx = read_existing(out)

    # 收集当前磁盘指纹
    disk_fp = {}
    for fn in files:
        st = os.stat(os.path.join(root, fn))
        disk_fp[fn] = (st.st_size, st.st_mtime_ns)

    next_id = 1
    for r in existing:
        try:
            next_id = max(next_id, int(r.get("file_id", 0)) + 1)
        except Exception:
            pass

    rows = []
    scanned, reused, added = 0, 0, 0
    for fn in files:
        size, mtime = disk_fp[fn]
        old = idx.get(fn)
        need_scan = (
            args.force or old is None or
            str(old.get("_size_bytes", "")) != str(size) or
            str(old.get("_mtime_ns", "")) != str(mtime)
        )
        if need_scan:
            meta = probe_file(ffprobe, os.path.join(root, fn))
            if not meta:
                print(f"!! probe failed, skip: {fn}")
                continue
            row = {"file_id": old.get("file_id") if old else next_id, "filename": fn}
            row.update(meta)
            row["_size_bytes"] = size
            row["_mtime_ns"] = mtime
            row["_scanner"] = "scan_index.py"
            row["missing"] = 0
            if old is None:
                next_id += 1
                added += 1
            else:
                # 文件变了，重新编号保持原 id；id 用旧值
                pass
            scanned += 1
        else:
            row = dict(old)
            row["missing"] = 0
            reused += 1
        rows.append(row)

    # 磁盘上已不存在、但 CSV 里有的行：标记 missing，保留标注
    missing_cnt = 0
    for fn, old in idx.items():
        if fn not in disk_fp:
            old = dict(old)
            old["missing"] = 1
            rows.append(old)
            missing_cnt += 1

    # 统一列 + 按 file_id 排序
    for r in rows:
        for c in HEADER:
            r.setdefault(c, "")
    rows.sort(key=lambda r: (int(r["file_id"]) if str(r["file_id"]).isdigit() else 9999, r["filename"]))

    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print(f"index: {out}")
    _env.trace(root, {"tool": "scan_index", "out": os.path.basename(out),
                      "total": len(rows), "added": added, "reused": reused, "missing": missing_cnt})
    print(f"scanned={scanned} reused={reused} added={added} missing={missing_cnt} total={len(rows)}")
    for r in rows:
        tag = "MISSING" if str(r["missing"]) == "1" else "ok"
        print(f"  {r['file_id']:>3} {r['filename']} | {r['duration_s']}s | "
              f"{r['width']}x{r['height']} {r['orientation']} | kf={r['keyframe_count']} [{tag}]")


if __name__ == "__main__":
    main()
