# -*- coding: utf-8 -*-
"""素材技术打分：曝光 / 清晰度 / 稳定性，输出 A/B/C 分级

不依赖 numpy/PIL：用 ffmpeg 把片段缩成 64×114 灰度 raw，纯 Python 算指标。

用法:
  python score_shots.py --dir "<批次目录>" [-o scores.csv] [--fps 2]
  python score_shots.py --list files.txt

指标定义:
  亮度      所有采样帧的平均灰度（0-255），理想 70-170
  过曝比    >=245 的像素占比，>25% 直接剔除
  欠曝比    <=12 的像素占比
  清晰度    4邻域拉普拉斯绝对值的均值，越高越锐（相对同批比较）
  运动量    相邻采样帧的平均绝对差，过低=死帧，过高=晃动
"""
import os, sys, csv, glob, json, argparse, subprocess, statistics

import env as _env
FF = _env.ffmpeg()
FP = _env.ffprobe()
GW, GH = 64, 114
NPX = GW * GH


def dur_of(p):
    r = subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def sample_frames(p, fps=2.0, maxf=12):
    """返回 [bytes, ...]，每帧 GW*GH 灰度"""
    cmd = [FF, "-v", "error", "-i", p, "-vf", f"fps={fps},scale={GW}:{GH}", "-pix_fmt", "gray",
           "-f", "rawvideo", "-"]
    r = subprocess.run(cmd, capture_output=True)
    buf = r.stdout
    frames = []
    for i in range(0, len(buf) - NPX + 1, NPX):
        frames.append(buf[i:i + NPX])
        if len(frames) >= maxf:
            break
    return frames


def frame_stats(fr):
    total = sum(fr)
    mean = total / NPX
    over = sum(1 for b in fr if b >= 245) / NPX
    under = sum(1 for b in fr if b <= 12) / NPX
    # 拉普拉斯 4 邻域
    acc = 0
    n = 0
    for y in range(1, GH - 1):
        row = y * GW
        prev = row - GW
        nxt = row + GW
        for x in range(1, GW - 1):
            c = fr[row + x]
            v = 4 * c - fr[prev + x] - fr[nxt + x] - fr[row + x - 1] - fr[row + x + 1]
            acc += v if v >= 0 else -v
            n += 1
    return mean, over, under, acc / max(1, n)


def motion_of(frames):
    if len(frames) < 2:
        return 0.0
    diffs = []
    for a, b in zip(frames, frames[1:]):
        s = 0
        for i in range(0, NPX, 7):      # 抽样算，快 7 倍
            d = a[i] - b[i]
            s += d if d >= 0 else -d
        diffs.append(s / (NPX / 7))
    return statistics.mean(diffs)


def score_one(p, fps):
    d = dur_of(p)
    frames = sample_frames(p, fps)
    if not frames:
        return None
    st = [frame_stats(f) for f in frames]
    bright = statistics.mean(s[0] for s in st)
    over = statistics.mean(s[1] for s in st)
    under = statistics.mean(s[2] for s in st)
    sharp = statistics.mean(s[3] for s in st)
    motion = motion_of(frames)
    return {"duration": round(d, 2), "brightness": round(bright, 1),
            "over_pct": round(over * 100, 1), "under_pct": round(under * 100, 1),
            "sharpness": round(sharp, 2), "motion": round(motion, 2), "frames": len(frames)}


def grade(rows):
    """批内相对打分 + A/B/C 分级"""
    sharps = [r["sharpness"] for r in rows]
    p90 = sorted(sharps)[int(len(sharps) * 0.9) - 1] if len(sharps) > 3 else max(sharps)
    p10 = sorted(sharps)[max(0, int(len(sharps) * 0.1))]
    for r in rows:
        # 清晰度 0-100
        r["s_sharp"] = 100 if p90 <= p10 else max(0, min(100, (r["sharpness"] - p10) / (p90 - p10) * 100))
        # 曝光 0-100：理想 70-170
        b = r["brightness"]
        if 70 <= b <= 170:
            r["s_exp"] = 100
        elif b < 70:
            r["s_exp"] = max(0, b / 70 * 100)
        else:
            r["s_exp"] = max(0, 100 - (b - 170) / 0.85)
        r["s_exp"] = round(r["s_exp"] - r["over_pct"] * 2 - r["under_pct"] * 1.5, 1)
        # 稳定 0-100：运动量 3-25 最佳（有动作但不糊）
        m = r["motion"]
        if 3 <= m <= 25:
            r["s_stab"] = 100
        elif m < 3:
            r["s_stab"] = 55 + m / 3 * 45          # 静止：不扣死，但不如有动作
        else:
            r["s_stab"] = max(0, 100 - (m - 25) * 3)
        total = r["s_sharp"] * 0.40 + r["s_exp"] * 0.30 + r["s_stab"] * 0.30
        r["score"] = round(total, 1)

        reasons = []
        if r["over_pct"] > 25:
            reasons.append(f"过曝{r['over_pct']}%")
        if r["brightness"] < 35:
            reasons.append(f"过暗{r['brightness']}")
        if r["duration"] < 0.6:
            reasons.append("过短")
        if r["sharpness"] < p10 * 0.6:
            reasons.append("明显虚焦")
        if r["motion"] > 45:
            reasons.append("晃动剧烈")
        if reasons:
            r["grade"], r["why"] = "C", "、".join(reasons)
        elif r["score"] >= 72:
            r["grade"], r["why"] = "A", "清晰、曝光正常"
        else:
            r["grade"], r["why"] = "B", "可用但指标一般"
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--list")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--fps", type=float, default=2.0)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    if a.list:
        files = [l.strip() for l in open(a.list, encoding="utf-8") if l.strip()]
    elif a.dir:
        files = sorted(glob.glob(os.path.join(a.dir, "*.mp4")))
    else:
        sys.exit("需要 --dir 或 --list")
    if a.limit:
        files = files[:a.limit]

    rows, bad = [], []
    for i, f in enumerate(files, 1):
        try:
            s = score_one(f, a.fps)
            if s:
                s["file"] = os.path.basename(f)
                s["path"] = f
                rows.append(s)
        except Exception as e:
            bad.append((os.path.basename(f), str(e)[:60]))
        if i % 10 == 0:
            print(f"  已评 {i}/{len(files)}")

    if not rows:
        sys.exit("没有可评素材")
    rows = grade(rows)
    rows.sort(key=lambda r: -r["score"])

    out = a.out or os.path.join(a.dir if a.dir else os.getcwd(), "shot_scores.csv")
    cols = ["file", "grade", "score", "duration", "brightness", "over_pct", "under_pct",
            "sharpness", "motion", "s_sharp", "s_exp", "s_stab", "why", "path"]
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)

    n = {g: sum(1 for r in rows if r["grade"] == g) for g in "ABC"}
    print(f"\n评 {len(rows)} 条  A={n['A']}  B={n['B']}  C={n['C']}  失败={len(bad)}")
    print(f'{"档":<3}{"分":>6}{"时长":>7}{"亮度":>7}{"清晰":>8}{"运动":>7}  备注')
    for r in rows[:12]:
        print(f'{r["grade"]:<3}{r["score"]:>6}{r["duration"]:>7}{r["brightness"]:>7}'
              f'{r["sharpness"]:>8}{r["motion"]:>7}  {r["why"]}')
    print(f"\nCSV -> {out}")


if __name__ == "__main__":
    main()
