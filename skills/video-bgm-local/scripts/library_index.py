# -*- coding: utf-8 -*-
"""扫描本地 BGM 曲库 → bgm_library.csv

曲库文件命名约定: <序号>_<情绪场景>_<曲名>.mp3
用法: python library_index.py --lib "<BGM库>/mixkit" [-o index.csv]
"""
import os, csv, glob, re, argparse, subprocess

import env as _env
FFPROBE = _env.ffprobe()
HEADER = ["file", "mood", "title", "duration_s", "bitrate_kbps", "size_mb", "license", "note"]


def probe(p):
    try:
        r = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                            "format=duration,bit_rate,size", "-of", "default=nw=1", p],
                           capture_output=True, text=True, timeout=30)
        d = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
        return (round(float(d.get("duration", 0)), 2),
                int(round(float(d.get("bit_rate", 0)) / 1000)),
                round(float(d.get("size", 0)) / 1048576, 2))
    except Exception:
        return (0, 0, 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lib", required=True)
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--license", default="Mixkit Free License")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.lib, "*.mp3")) + glob.glob(os.path.join(a.lib, "*.wav"))
                   + glob.glob(os.path.join(a.lib, "*.flac")) + glob.glob(os.path.join(a.lib, "*.m4a")))
    rows = []
    for p in files:
        base = os.path.basename(p)
        stem = re.sub(r"\.(mp3|wav|flac|m4a)$", "", base, flags=re.I)
        parts = stem.split("_")
        mood = parts[1] if len(parts) >= 3 else ""
        title = "_".join(parts[2:]) if len(parts) >= 3 else stem
        dur, br, mb = probe(p)
        rows.append({"file": base, "mood": mood, "title": title.replace("_", " "),
                     "duration_s": dur, "bitrate_kbps": br, "size_mb": mb,
                     "license": a.license, "note": ""})

    out = a.out or os.path.join(a.lib, "bgm_library.csv")
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=HEADER); w.writeheader(); w.writerows(rows)

    print(f"{len(rows)} 首 -> {out}")
    print(f'{"情绪":<10}{"曲名":<28}{"时长":>7}{"码率":>7}')
    for r in rows:
        print(f'{r["mood"]:<10}{r["title"]:<28}{r["duration_s"]:>7.0f}{r["bitrate_kbps"]:>7}')


if __name__ == "__main__":
    main()
