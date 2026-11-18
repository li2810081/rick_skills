# -*- coding: utf-8 -*-
"""按配音停顿自动生成字幕时间轴

思路：silencedetect 找出所有语音块，把文案按标点切句后，按「字数占比」分配到
连续的语音块上，使每句的起止都落在真实说话区间内。

用法:
  python align_subs.py --voice vo.wav --text "第一句。第二句，第三句。" \
      [--delay 0.3] [--noise -32] [--mindur 0.12] [--style Sub] [-o subs.json]

输出: [{"start":..,"end":..,"text":..,"style":"Sub"}, ...]  时间已含 delay
"""
import re, sys, json, argparse, subprocess

import env as _env
FF = _env.ffmpeg()


def speech_blocks(path, noise, mindur):
    r = subprocess.run([FF, "-hide_banner", "-i", path,
                        "-af", f"silencedetect=noise={noise}dB:d={mindur}", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = r.stderr
    starts = [float(m) for m in re.findall(r"silence_start:\s*([\d.]+)", txt)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([\d.]+)", txt)]
    # 配对：silence_start / silence_end（可能首尾不成对）
    sils = []
    for s in starts:
        e = next((x for x in ends if x > s), None)
        sils.append((s, e if e is not None else s))
    # 总时长
    p = subprocess.run([_env.ffprobe(), "-v", "error",
                        "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        total = float(p.stdout.strip())
    except Exception:
        total = sils[-1][1] if sils else 0.0

    blocks, cur = [], 0.0
    for s, e in sorted(sils):
        if s > cur + 0.05:
            blocks.append((cur, s))
        cur = max(cur, e)
    if total > cur + 0.05:
        blocks.append((cur, total))
    return blocks, total


def split_phrases(text):
    """按标点切句，标点留在句尾；去掉空句"""
    parts = re.split(r"(?<=[。！？])", text)
    out = [p.strip() for p in parts if p.strip()]
    return out


def align(blocks, phrases):
    if not blocks:
        return []
    chars = [len(re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", p)) or 1 for p in phrases]
    total_chars = sum(chars)
    total_dur = sum(e - s for s, e in blocks)
    if total_chars == 0 or total_dur <= 0:
        return []

    # 把 blocks 展平成时间轴，按累计字数比例取点
    flat = []
    for s, e in blocks:
        flat.append((s, e))
    bounds = []
    acc = 0
    for c in chars:
        bounds.append((acc / total_chars, (acc + c) / total_chars))
        acc += c

    def point_at(ratio):
        target = ratio * total_dur
        run = 0.0
        for s, e in flat:
            d = e - s
            if run + d >= target:
                return s + (target - run)
            run += d
        return flat[-1][1]

    cues = []
    for (a, b), p in zip(bounds, phrases):
        cues.append({"start": round(point_at(a), 2), "end": round(point_at(b), 2), "text": p})
    # 修掉 end<=start 和重叠
    for i, c in enumerate(cues):
        if c["end"] - c["start"] < 0.12:
            c["end"] = round(c["start"] + 0.12, 2)
        if i + 1 < len(cues) and c["end"] > cues[i + 1]["start"]:
            c["end"] = round(cues[i + 1]["start"] - 0.01, 2)
    return cues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--delay", type=float, default=0.0, help="配音在视频里的起始延迟（秒）")
    ap.add_argument("--noise", default="-32")
    ap.add_argument("--mindur", type=float, default=0.12)
    ap.add_argument("--style", default="Sub")
    ap.add_argument("--merge-short", type=float, default=0.0,
                    help="小于该秒数的短句并入下一句（0=不合并）")
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()

    blocks, total = speech_blocks(a.voice, a.noise, a.mindur)
    phrases = split_phrases(a.text)
    cues = align(blocks, phrases)
    if a.merge_short > 0:
        merged = []
        for c in cues:
            if merged and (c["end"] - c["start"]) < a.merge_short:
                merged[-1]["end"] = c["end"]; merged[-1]["text"] += c["text"]
            else:
                merged.append(c)
        cues = merged
    for c in cues:
        c["start"] = round(c["start"] + a.delay, 2)
        c["end"] = round(c["end"] + a.delay, 2)
        c["style"] = a.style

    if a.out:
        json.dump(cues, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"语音块 {len(blocks)}  句 {len(phrases)}  -> {len(cues)} 条字幕  总时长 {total:.2f}s")
    for c in cues:
        print(f'  {c["start"]:>6.2f}-{c["end"]:>6.2f}  {c["text"]}')


if __name__ == "__main__":
    main()
