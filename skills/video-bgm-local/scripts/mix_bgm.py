# -*- coding: utf-8 -*-
"""把 BGM 混入视频：裁剪/循环/淡入淡出/人声闪避/响度归一

用法:
  python mix_bgm.py --video in.mp4 --bgm track.mp3 --out out.mp4
  python mix_bgm.py --video in.mp4 --bgm t.mp3 --out o.mp4 --duck --volume 0.35 --keep-original 0.9
  python mix_bgm.py --video in.mp4 --bgm t.mp3 --out o.mp4 --start 12 --no-loop

参数:
  --volume         BGM 增益（0-2，默认 0.28）
  --keep-original  原声音量（0-2，默认 0.9；0=丢弃原声）
  --duck           有人声时自动压低 BGM（sidechain 压缩）
  --start          BGM 从第几秒开始取（默认 0）
  --no-loop        BGM 不够长时不循环，直接结束
  --fade-in/--fade-out  秒（默认 0.8 / 1.5）
  --lufs           输出响度目标（默认 -16；设 0 关闭归一）
"""
import os, sys, json, argparse, subprocess

import env as _env
FF = _env.ffmpeg()
FP = _env.ffprobe()


def pget(path, entries="format=duration"):
    r = subprocess.run([FP, "-v", "error", "-show_entries", entries,
                        "-show_entries", "stream=codec_type", "-of", "json", path],
                       capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return 0.0, []
    dur = float(d.get("format", {}).get("duration", 0) or 0)
    kinds = [s.get("codec_type") for s in d.get("streams", [])]
    return dur, kinds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--bgm", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--volume", type=float, default=0.28)
    ap.add_argument("--keep-original", type=float, default=0.9)
    ap.add_argument("--duck", action="store_true")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--no-loop", action="store_true")
    ap.add_argument("--fade-in", type=float, default=0.8)
    ap.add_argument("--fade-out", type=float, default=1.5)
    ap.add_argument("--lufs", type=float, default=-16.0)
    a = ap.parse_args()

    if not os.path.isfile(a.video):
        sys.exit(f"视频不存在: {a.video}")
    if not os.path.isfile(a.bgm):
        sys.exit(f"BGM 不存在: {a.bgm}")

    vdur, vkinds = pget(a.video)
    bdur, _ = pget(a.bgm)
    if vdur <= 0:
        sys.exit("无法读取视频时长")
    has_audio = "audio" in vkinds
    print(f"视频 {vdur:.2f}s  音轨={has_audio}  BGM {bdur:.2f}s")

    if a.keep_original > 0 and not has_audio:
        print("提示: 视频无音轨，忽略 --keep-original")
        a.keep_original = 0.0

    need_loop = (bdur - a.start) < vdur and not a.no_loop
    if need_loop:
        print(f"BGM 不足，循环补足（{bdur - a.start:.1f}s < {vdur:.1f}s）")

    ins = [FF, "-y", "-v", "error", "-i", a.video]
    if need_loop:
        ins += ["-stream_loop", "-1"]
    ins += ["-i", a.bgm]

    fade_out_st = max(0.0, vdur - a.fade_out)
    bgm_chain = (
        f"[1:a]atrim={a.start}:{a.start + vdur},asetpts=PTS-STARTPTS,"
        f"aresample=48000,volume={a.volume},"
        f"afade=t=in:st=0:d={a.fade_in},afade=t=out:st={fade_out_st:.3f}:d={a.fade_out}[bg]"
    )

    parts = [bgm_chain]
    if a.duck and has_audio:
        parts.append("[0:a]aresample=48000,volume=1.0[sc]")
        parts.append("[bg][sc]sidechaincompress=threshold=0.02:ratio=9:attack=8:release=350:makeup=1[bgd]")
        bgm_label = "[bgd]"
    else:
        bgm_label = "[bg]"

    if a.keep_original > 0:
        parts.append(f"[0:a]aresample=48000,volume={a.keep_original}[orig]")
        parts.append(f"[orig]{bgm_label}amix=inputs=2:duration=longest:normalize=0,atrim=0:{vdur:.3f}[mix]")
        mix_label = "[mix]"
    else:
        mix_label = bgm_label

    if a.lufs and a.lufs < 0:
        parts.append(f"{mix_label}loudnorm=I={a.lufs}:TP=-1.5:LRA=11[aout]")
        aout = "[aout]"
    else:
        aout = mix_label

    fc = ";".join(parts)
    cmd = ins + ["-filter_complex", fc, "-map", "0:v", "-map", aout,
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", a.out]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"混音失败: {r.stderr[-500:]}")

    odur, _ = pget(a.out)
    print(f"OK {a.out}  {os.path.getsize(a.out)/1048576:.1f}MB  {odur:.2f}s")
    if abs(odur - vdur) > 0.15:
        print(f"警告: 输出时长 {odur:.2f}s 与视频 {vdur:.2f}s 偏差较大")


if __name__ == "__main__":
    main()
