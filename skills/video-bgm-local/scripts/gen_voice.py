# -*- coding: utf-8 -*-
"""IndexTTS2 零样本克隆配音（走 ComfyUI HTTP，不依赖共享文件系统）

用一段参考人声克隆音色，把文案念出来，并按目标语速自动调整。

用法:
  python gen_voice.py --text "文案" --ref 参考音.wav --out 配音.wav
  python gen_voice.py --text "..." --ref ref.wav --out v.wav --target-cps 4.0
  python gen_voice.py --text "..." --ref ref.wav --out v.wav --no-atempo

参数:
  --ref         参考音（3-15 秒干净人声），通过 ComfyUI /upload/image 上传
  --target-cps  目标语速（字/秒），默认 4.0；合理区间 3.5-4.5
  --comfy       ComfyUI 地址，默认取 COMFYUI_URL 或 127.0.0.1:8188
  --no-atempo   不调语速，原样输出

依赖: ComfyUI + IndexTTS2 自定义节点（LoadAudio / IndexTTS2Simple / IndexTTS2SaveAudio）
"""
import os, sys, json, time, uuid, argparse, subprocess, urllib.request, urllib.parse

import env as _env

TEXT_ENCODE_REQUIRED = ("IndexTTS2Simple",)


def http_json(url, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def upload_ref(comfy, path, timeout=180):
    """以 multipart/form-data 上传到 ComfyUI 的 input 目录，返回落盘文件名"""
    boundary = "----wb" + uuid.uuid4().hex
    name = os.path.basename(path)
    with open(path, "rb") as f:
        content = f.read()
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode(),
        b"Content-Type: application/octet-stream\r\n\r\n",
        content,
        f"\r\n--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue',
        f"\r\n--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="type"\r\n\r\ninput',
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(f"{comfy}/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.load(r)
    return d.get("name", name)


def probe_dur(path):
    try:
        out = subprocess.run([_env.ffprobe(), "-v", "error", "-show_entries", "format=duration",
                              "-of", "csv=p=0", path], capture_output=True, text=True)
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--ref", required=True, help="参考音文件（3-15 秒干净人声）")
    ap.add_argument("--out", required=True)
    ap.add_argument("--comfy", default=None)
    ap.add_argument("--target-cps", type=float, default=4.0)
    ap.add_argument("--emotion", type=float, default=0.7)
    ap.add_argument("--no-atempo", action="store_true")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--ffmpeg", default=None)
    a = ap.parse_args()

    comfy = _env.comfy_url(a.comfy)
    ffmpeg = _env.ffmpeg(a.ffmpeg)
    if not os.path.isfile(a.ref):
        sys.exit(f"参考音不存在: {a.ref}")

    chars = len([c for c in a.text if '\u4e00' <= c <= '\u9fff'])
    ref_name = upload_ref(comfy, a.ref)
    print(f"参考音已上传: {ref_name}")

    wf = {
        "1": {"class_type": "LoadAudio", "inputs": {"audio": ref_name}},
        "2": {"class_type": "IndexTTS2Simple", "inputs": {
            "audio": ["1", 0], "text": a.text,
            "emotion_control_weight": a.emotion, "use_fp16": True, "output_gain": 1.0}},
        "3": {"class_type": "IndexTTS2SaveAudio", "inputs": {
            "audio": ["2", 0], "name": "tts_" + uuid.uuid4().hex[:8],
            "format": "wav", "normalize_peak": True, "wav_pcm": "pcm16", "mp3_bitrate": "320k"}},
    }
    try:
        q = http_json(f"{comfy}/queue")
        busy = len(q.get("queue_running") or []) + len(q.get("queue_pending") or [])
        if busy:
            print(f"注意: ComfyUI 队列有 {busy} 个任务，本次将排队")
        r = http_json(f"{comfy}/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
    except Exception as e:
        sys.exit(f"提交失败: {e}")
    pid = r["prompt_id"]
    print(f"queued {pid}  文案 {chars} 字  目标 {a.target_cps} 字/秒")

    t0 = time.time()
    wav = None
    while time.time() - t0 < a.timeout:
        try:
            h = http_json(f"{comfy}/history/{pid}")
        except Exception:
            h = {}
        if h and pid in h:
            rec = h[pid]
            if rec.get("status", {}).get("status_str") == "error":
                sys.exit(f"生成失败: {json.dumps(rec.get('status'), ensure_ascii=False)[:300]}")
            for _, out in (rec.get("outputs") or {}).items():
                for item in (out.get("audio") or []):
                    url = (f"{comfy}/view?filename={urllib.parse.quote(item['filename'])}"
                           f"&subfolder={urllib.parse.quote(item.get('subfolder', ''))}&type=output")
                    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
                    tmp = a.out + ".raw.wav"
                    with urllib.request.urlopen(url, timeout=180) as rr, open(tmp, "wb") as f:
                        f.write(rr.read())
                    wav = tmp
                    break
                if wav:
                    break
        if wav:
            break
        time.sleep(4)

    if not wav:
        sys.exit(f"超时 {a.timeout}s，任务仍在队列: {pid}")

    raw_dur = probe_dur(wav)
    cps = chars / raw_dur if raw_dur else 0
    print(f"原始: {raw_dur:.2f}s  {cps:.1f} 字/秒")

    if a.no_atempo or not raw_dur or cps <= 0:
        os.replace(wav, a.out)
    else:
        # atempo>1 加速、<1 放慢；速度因子 = 目标语速 / 当前语速
        tempo = a.target_cps / cps
        tempo = max(0.7, min(1.45, tempo))
        if abs(tempo - 1.0) < 0.03:
            os.replace(wav, a.out)
            print("语速已接近目标，未调整")
        else:
            subprocess.run([ffmpeg, "-y", "-v", "error", "-i", wav, "-af", f"atempo={tempo:.3f}",
                            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", a.out], check=True)
            os.remove(wav)
            print(f"atempo {tempo:.3f} -> {probe_dur(a.out):.2f}s  {chars/probe_dur(a.out):.1f} 字/秒")

    print(f"OK {a.out}  {probe_dur(a.out):.2f}s  {os.path.getsize(a.out)/1048576:.2f} MB  耗时 {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
