# -*- coding: utf-8 -*-
"""剪辑单 → 成片

输入: sheet.json
{
  "name": "工厂背书_25s",
  "meta": "<批次目录>/video_meta.csv",            // file_id -> filename
  "target": {"w":1080,"h":1920,"fps":25,"crf":20},
  "clips": [{"file_id":193,"in":0,"out":2.5,"zoom":1.0,"speed":1.0}],
  "subs": [{"start":0.1,"end":2.4,"text":"乳胶鞋垫**源头工厂**","style":"Sub"}],
  "bgm": {"file":"...mp3","volume":0.30,"duck":false,"fade_in":0.8,"fade_out":1.5},
  "voice": {"file":"...wav","delay":0.5,"volume":1.5},
  "out": "final.mp4"
}

用法: python assemble.py --sheet sheet.json [--out x.mp4] [--dry-run]

流程: 切段归一化 → 拼接 → 烧字幕 → 混音 → 响度归一
"""
import os, sys, json, csv, argparse, subprocess, tempfile, shutil

import env as _env
FF = _env.ffmpeg()
FP = _env.ffprobe()
FONT = _env.font_family()

STYLES = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},{sub},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,1,0,1,5,2,2,70,70,{mvsub},1
Style: Hook,{font},{hook},&H0000DCFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,2,-2,1,9,5,8,60,60,250,1
Style: Tag,{font},{tag},&H00000000,&H00FFFFFF,&H0000DCFF,&H00000000,-1,0,0,0,100,100,1,0,3,14,0,7,48,48,96,1
Style: CTA,{font},{cta},&H00FFFFFF,&H00FFFFFF,&H003C14FF,&H00000000,-1,0,0,0,100,100,2,0,3,22,0,2,60,60,384,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ts(t):
    h, rem = divmod(max(0.0, t), 3600); m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"{what} 失败:\n{r.stderr[-800:]}")
    return r



def load_waste(index_path):
    """读 index.csv，返回 {file_id: [(s,e), ...]} 废段列表"""
    if not index_path or not os.path.isfile(index_path):
        return {}
    out = {}
    for r in csv.DictReader(open(index_path, encoding="utf-8-sig")):
        fid = str(r.get("file_id", "")).strip()
        if not fid:
            continue
        dur = float(r.get("duration_s") or 0)
        waste = []
        for seg in (r.get("waste_ranges") or "").split(";"):
            seg = seg.strip()
            if not seg:
                continue
            try:
                a, b = [float(v) for v in seg.split("-")]
            except ValueError:
                continue
            if b - a > 0.05:
                waste.append((max(0.0, a), min(dur, b) if dur else b))
        out[fid] = sorted(waste)
    return out


def free_intervals(dur, waste):
    """[0,dur] 减去废段后的可用区间"""
    if not waste:
        return [(0.0, dur)]
    merged = []
    for a, b in sorted(waste):
        if merged and a <= merged[-1][1] + 0.02:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    free, cur = [], 0.0
    for a, b in merged:
        if a - cur > 0.05:
            free.append((cur, a))
        cur = max(cur, b)
    if dur - cur > 0.05:
        free.append((cur, dur))
    return free


def clamp_to_free(in_t, out_t, free):
    """把请求区间夹到重叠最大的可用区间内"""
    if not free:
        return None, "无可用区间"
    best, best_ov = None, 0.0
    for fs, fe in free:
        ov = min(out_t, fe) - max(in_t, fs)
        if ov > best_ov:
            best_ov, best = ov, (max(in_t, fs), min(out_t, fe))
    if not best or best_ov < 0.3:
        return None, f"与可用区间重叠仅 {best_ov:.2f}s"
    return best, ""

def dur_of(p):
    r = subprocess.run([FP, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def has_audio(p):
    r = subprocess.run([FP, "-v", "error", "-select_streams", "a", "-show_entries",
                        "stream=codec_type", "-of", "csv=p=0", p], capture_output=True, text=True)
    return bool(r.stdout.strip())


def write_ass(sheet, w, h, path):
    cues = sheet.get("subs") or []
    if not cues:
        return None
    ref = h
    head = STYLES.format(w=w, h=h, font=FONT, sub=round(ref * 0.037), hook=round(ref * 0.058),
                         tag=round(ref * 0.022), cta=round(ref * 0.040), mvsub=round(h * 0.26))
    lines = []
    for c in cues:
        txt = c.get("text", "")
        txt = txt.replace("**", "\u0001")
        parts, out, open_hl = txt.split("\u0001"), "", False
        for i, seg in enumerate(parts):
            if i % 2 == 1 and seg:
                out += r"{\c&H0000DCFF&}" + seg + r"{\r}"
            else:
                out += seg
        lines.append(f'Dialogue: 1,{ts(c["start"])},{ts(c["end"])},{c.get("style","Sub")},,0,0,0,,{out}')
    open(path, "w", encoding="utf-8").write(head + "\n".join(lines) + "\n")
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep-temp", action="store_true")
    ap.add_argument("--ffmpeg", default=None, help="ffmpeg 路径，默认用 env.ffmpeg()")
    ap.add_argument("--font", default=None, help="字幕字体族名，默认按系统选")
    a = ap.parse_args()

    global FF, FONT
    if a.ffmpeg: FF = a.ffmpeg
    if a.font: FONT = a.font
    sheet = json.load(open(a.sheet, encoding="utf-8"))
    tgt = sheet.get("target", {})
    W, H = int(tgt.get("w", 1080)), int(tgt.get("h", 1920))
    FPS, CRF = int(tgt.get("fps", 25)), int(tgt.get("crf", 20))

    meta_path = sheet.get("meta")
    if not meta_path or not os.path.isfile(meta_path):
        sys.exit(f"meta 不存在: {meta_path}")
    root = os.path.dirname(meta_path)
    meta = {r["file_id"]: r for r in csv.DictReader(open(meta_path, encoding="utf-8-sig"))}

    delogo = sheet.get("delogo")
    if delogo:
        print(f"去水印区域 x={delogo['x']} y={delogo['y']} w={delogo['w']} h={delogo['h']}")
    auto_trim = bool(sheet.get("auto_trim", False))
    idx_path = sheet.get("index") or os.path.join(root, "index.csv")
    waste_map = load_waste(idx_path) if auto_trim else {}
    if auto_trim:
        print(f"自动避废段: {os.path.basename(idx_path)}  命中 {len(waste_map)} 条")

    clips = sheet.get("clips") or []
    if not clips:
        sys.exit("clips 为空")

    out = a.out or sheet.get("out") or os.path.join(os.getcwd(), "final.mp4")
    tmp = tempfile.mkdtemp(prefix="asm_")
    print(f"[1/5] 切段归一化  {len(clips)} 段  tmp={tmp}")

    segs, total = [], 0.0
    for i, c in enumerate(clips, 1):
        fid = str(c["file_id"])
        if fid not in meta:
            sys.exit(f"file_id {fid} 不在 meta 中")
        src = os.path.join(root, meta[fid]["filename"])
        if not os.path.isfile(src):
            sys.exit(f"源文件不存在: {src}")
        ss = float(c.get("in", 0)); out_t = float(c.get("out", 0))
        seg_d = max(0.04, out_t - ss)
        zoom = float(c.get("zoom", 1.0)); speed = float(c.get("speed", 1.0))
        dst = os.path.join(tmp, f"seg{i:03d}.mp4")

        avail = dur_of(src)
        if auto_trim:
            waste = waste_map.get(str(fid), [])
            free = free_intervals(avail, waste)
            clipped, why = clamp_to_free(ss, out_t, free)
            if clipped is None:
                sys.exit(f"段{i} file_id={fid} 无法避废: {why}（请求 {ss}-{out_t}，可用 {free}）")
            ns, ne = clipped
            if abs(ns - ss) > 0.05 or abs(ne - out_t) > 0.05:
                print(f"  段{i} 避废: {ss:.2f}-{out_t:.2f} -> {ns:.2f}-{ne:.2f}"
                      f"（腰 {ns-ss:+.2f}s / {ne-out_t:+.2f}s）")
            ss, out_t = ns, ne
            seg_d = max(0.04, out_t - ss)

        if ss + seg_d > avail + 0.05:
            print(f"  ! 段{i} 请求 {ss}-{out_t}s 超出素材长度 {avail:.2f}s，自动缩短")
            seg_d = max(0.04, avail - ss)

        if zoom > 1.0:
            vf = f"scale={int(W*zoom)}:{int(H*zoom)}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}"
        else:
            vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}"
        af = "aresample=48000"
        dl = c["delogo"] if "delogo" in c else delogo
        blur_box = None
        if dl:
            # 水印坐标按 zoom 换算：放大 z 倍后再居中裁切，原点偏移 W*(z-1)/2
            z = zoom if zoom > 1.0 else 1.0
            dx = int(round(dl["x"] * z - W * (z - 1) / 2))
            dy = int(round(dl["y"] * z - H * (z - 1) / 2))
            dw = int(round(dl["w"] * z)); dh = int(round(dl["h"] * z))
            dx = max(2, min(W - dw - 4, dx)); dy = max(2, min(H - dh - 4, dy))
            dw = max(8, min(dw, W - dx - 4)); dh = max(8, min(dh, H - dy - 4))
            dw -= dw % 2; dh -= dh % 2
            blur_box = (dx, dy, dw, dh)
        if abs(speed - 1.0) > 1e-6:
            vf += f",setpts=PTS/{speed}"
            af += f",atempo={speed}"
        if blur_box:
            bx, by, bw, bh = blur_box
            fc = (f"[0:v]{vf},split=2[bs][rg];"
                  f"[rg]crop={bw}:{bh}:{bx}:{by},boxblur=luma_radius=20:luma_power=2[bl];"
                  f"[bs][bl]overlay={bx}:{by}[vout]")
            cmd = [FF, "-y", "-v", "error", "-ss", str(ss), "-t", str(seg_d), "-i", src,
                   "-filter_complex", fc, "-map", "[vout]", "-map", "0:a:0?", "-dn", "-write_tmcd", "0",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", str(CRF), "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", dst]
        else:
            cmd = [FF, "-y", "-v", "error", "-ss", str(ss), "-t", str(seg_d), "-i", src,
                   "-map", "0:v:0", "-map", "0:a:0?", "-dn", "-write_tmcd", "0", "-vf", vf, "-af", af,
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", str(CRF), "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", dst]
        run(cmd, f"段{i}")
        d = dur_of(dst)
        print(f"      段{i} file_id={fid} 请求{seg_d:.2f}s 实得{d:.2f}s")
        segs.append(dst); total += d
    print(f"      合计 {total:.2f}s")

    print("[2/5] 拼接")
    lst = os.path.join(tmp, "list.txt")
    open(lst, "w", encoding="utf-8").write("".join(f"file '{p.replace(chr(92),'/')}'\n" for p in segs))
    joined = os.path.join(tmp, "joined.mp4")
    run([FF, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined], "拼接")

    print("[3/5] 烧字幕")
    cur = joined
    ass = write_ass(sheet, W, H, os.path.join(tmp, "subs.ass"))
    if ass:
        burned = os.path.join(tmp, "burned.mp4")
        # 必须在 tmp 下运行，ass 用相对路径，否则 Windows 盘符冒号会破坏滤镜串
        r = subprocess.run([FF, "-y", "-v", "error", "-i", "joined.mp4",
                            "-map", "0:v:0", "-map", "0:a:0?", "-dn", "-write_tmcd", "0", "-vf", "ass=subs.ass",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(CRF),
                            "-pix_fmt", "yuv420p", "-c:a", "copy", "burned.mp4"],
                           cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            sys.exit(f"烧字幕失败:\n{r.stderr[-600:]}")
        cur = burned
    else:
        print("      无字幕，跳过")

    print(f'[4/5] 混音  原声音量={float(sheet.get("original_volume", 1.0))}')
    bgm = sheet.get("bgm") or {}
    voice = sheet.get("voice") or {}
    ins = [FF, "-y", "-v", "error", "-i", cur]
    n_in = 1
    fc = []
    if bgm.get("file") and os.path.isfile(bgm["file"]):
        ins += ["-stream_loop", "-1", "-i", bgm["file"]]
        bi = n_in; n_in += 1
        v = float(bgm.get("volume", 0.30)); fi = float(bgm.get("fade_in", 0.8)); fo = float(bgm.get("fade_out", 1.5))
        fc.append(f"[{bi}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,aresample=48000,volume={v},"
                  f"afade=t=in:st=0:d={fi},afade=t=out:st={max(0,total-fo):.3f}:d={fo}[bg]")
        have_bg = True
    else:
        have_bg = False
    if voice.get("file") and os.path.isfile(voice["file"]):
        ins += ["-i", voice["file"]]
        vi = n_in; n_in += 1
        dly = int(float(voice.get("delay", 0)) * 1000)
        vv = float(voice.get("volume", 1.5))
        fc.append(f"[{vi}:a]aresample=48000,volume={vv},adelay={dly}|{dly},apad[vo]")
        have_vo = True
    else:
        have_vo = False

    if have_bg or have_vo:
        labels = []
        ov = float(sheet.get("original_volume", 1.0))
        if ov > 0:
            fc.append(f"[0:a]aresample=48000,volume={ov}[orig]")
            labels.append("[orig]")
        if have_bg: labels.append("[bg]")
        if have_vo: labels.append("[vo]")
        fc.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
                  f"atrim=0:{total:.3f},loudnorm=I=-15:TP=-1.5:LRA=11[aout]")
        mixed = os.path.join(tmp, "mixed.mp4")
        run(ins + ["-filter_complex", ";".join(fc), "-map", "0:v:0", "-map", "[aout]", "-dn", "-write_tmcd", "0",
                   "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", mixed], "混音")
        cur = mixed
    else:
        print("      无 BGM/配音，跳过")

    print("[5/5] 输出")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    shutil.copy2(cur, out)
    print(f"OK {out}  {dur_of(out):.2f}s  {os.path.getsize(out)/1048576:.1f}MB")

    if not a.keep_temp:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
