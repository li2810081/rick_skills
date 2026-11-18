# -*- coding: utf-8 -*-
"""本地 ComfyUI 生成 BGM（MiniMax Music 3）

用法:
  python gen_bgm.py --caption "描述" --seconds 30 --out "<输出目录>/x.flac"
  python gen_bgm.py --caption "..." --seconds 25 --seed 123 --steps 30 --out out.mp3

依赖: 本机 ComfyUI (默认 127.0.0.1:8188)，模型:
  models/diffusion_models/minimax_music3_dit_int8_convrot.safetensors
  models/text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors
  models/vae/minimax_music3_dav.safetensors
"""
import os, sys, json, time, uuid, shutil, argparse, urllib.request, urllib.parse

import env as _env
COMFY = _env.comfy_url()
UNET = "minimax_music3_dit_int8_convrot.safetensors"
CLIP = "minimax_music3_text_encoder_pruned_int8_convrot.safetensors"
VAE = "minimax_music3_dav.safetensors"


def post(url, obj, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def get(url, timeout=30):
    return json.load(urllib.request.urlopen(url, timeout=timeout))


def build(caption, seconds, seed, steps, cfg, prefix):
    return {
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": UNET, "weight_dtype": "default"}},
        "5": {"class_type": "CLIPLoader", "inputs": {"clip_name": CLIP, "type": "minimax"}},
        "6": {"class_type": "VAELoader", "inputs": {"vae_name": VAE}},
        "7": {"class_type": "MiniMaxMusic3TextEncode", "inputs": {
            "clip": ["5", 0], "caption": caption, "lyrics": "", "seed": seed,
            "max_duration": float(seconds), "cfg_scale": 1.5, "top_k": 50}},
        "8": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["7", 0]}},
        "9": {"class_type": "EmptyMiniMaxMusic3LatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}},
        "10": {"class_type": "KSampler", "inputs": {
            "model": ["4", 0], "seed": seed, "steps": steps, "cfg": cfg,
            "sampler_name": "euler", "scheduler": "simple",
            "positive": ["7", 0], "negative": ["8", 0], "latent_image": ["9", 0], "denoise": 1.0}},
        "11": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["6", 0]}},
        "12": {"class_type": "SaveAudio", "inputs": {"audio": ["11", 0], "filename_prefix": prefix}},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--caption", required=True, help="音乐描述（英文效果更稳）")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--steps", type=int, default=30)
    ap.add_argument("--cfg", type=float, default=1.7)
    ap.add_argument("--prefix", default="audio/bgm_local")
    ap.add_argument("--out", required=True, help="输出文件路径（.flac/.mp3/.wav）")
    ap.add_argument("--comfy", default=COMFY)
    ap.add_argument("--timeout", type=int, default=1200, help="最多等待秒数")
    a = ap.parse_args()

    seed = a.seed if a.seed is not None else int(uuid.uuid4().int % (2**31))
    try:
        pre = get(f"{a.comfy}/queue")
        if pre.get("queue_running"):
            print(f"注意: ComfyUI 有 {len(pre['queue_running'])} 个任务在跑，本次将排队")
    except Exception as e:
        sys.exit(f"无法连接 ComfyUI {a.comfy}: {e}")

    body = {"prompt": build(a.caption, a.seconds, seed, a.steps, a.cfg, a.prefix),
            "client_id": str(uuid.uuid4())}
    pid = post(f"{a.comfy}/prompt", body)["prompt_id"]
    print(f"queued prompt_id={pid} seed={seed} seconds={a.seconds}")

    t0 = time.time()
    while time.time() - t0 < a.timeout:
        try:
            h = get(f"{a.comfy}/history/{pid}")
        except Exception:
            h = {}
        if h and pid in h:
            rec = h[pid]
            if rec.get("status", {}).get("status_str") == "error":
                sys.exit(f"生成失败: {json.dumps(rec.get('status'), ensure_ascii=False)[:300]}")
            for _, out in (rec.get("outputs") or {}).items():
                for item in (out.get("audio") or []):
                    sub = item.get("subfolder", "")
                    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
                    # 优先走 HTTP 取回，不依赖共享文件系统
                    url = (f"{a.comfy}/view?filename={urllib.parse.quote(item['filename'])}"
                           f"&subfolder={urllib.parse.quote(sub)}&type=output")
                    try:
                        with urllib.request.urlopen(url, timeout=120) as r, open(a.out, "wb") as f:
                            shutil.copyfileobj(r, f)
                    except Exception:
                        local = os.environ.get("COMFY_OUTPUT")
                        if not local:
                            sys.exit("HTTP 取回失败，且未设置 COMFY_OUTPUT（本地 output 目录）")
                        src = os.path.join(local, sub, item["filename"])
                        if not os.path.isfile(src):
                            sys.exit(f"HTTP 与本地均取不到产物: {url}")
                        shutil.copy2(src, a.out)
                    print(f"OK {a.out}  ({os.path.getsize(a.out)/1048576:.2f} MB)  耗时 {time.time()-t0:.0f}s")
                    return
            sys.exit("生成完成但未找到音频产物")
        time.sleep(5)
    sys.exit(f"超时 {a.timeout}s 未完成，任务仍在 ComfyUI 队列: {pid}")


if __name__ == "__main__":
    main()
