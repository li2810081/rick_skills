# -*- coding: utf-8 -*-
"""跨机环境解析：ffmpeg / ffprobe / 字体 / ComfyUI 地址

解析顺序（先到先得，任一命中即用）：
  ffmpeg/ffprobe : 命令行参数 → 环境变量 FFMPEG / FFPROBE → PATH → 常见安装目录
  字体           : 命令行参数 → 环境变量 SUBTITLE_FONT / SUBTITLE_FONT_FILE → 系统常见路径
  ComfyUI        : 命令行参数 → 环境变量 COMFYUI_URL → http://127.0.0.1:8188

本模块不含任何本机绝对路径，换机器无需改代码。
"""
import os, sys, shutil, platform

_IS_WIN = platform.system() == "Windows"
_EXE = ".exe" if _IS_WIN else ""

# 只列"相对模式"，通过 expanduser / 环境变量拼出来，不写死用户名
_FF_DIRS = [
    os.path.expanduser("~/.workbuddy/binaries/ffmpeg"),
    os.path.expanduser("~/bin"),
    os.path.expanduser("~/.local/bin"),
    "/usr/local/bin", "/usr/bin", "/opt/homebrew/bin", "/opt/local/bin",
    r"C:\ffmpeg\bin", r"C:\Program Files\ffmpeg\bin",
]

_WIN_FONTS = os.path.join(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or "", "Fonts")

_FONT_CANDIDATES = {
    # 系统字体目录一律由环境变量推出，不写字面量
    "Windows": [os.path.join(_WIN_FONTS, f) for f in
                ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "arialbd.ttf")],
    "Darwin": ["/System/Library/Fonts/PingFang.ttc",
               "/System/Library/Fonts/STHeiti Medium.ttc",
               "/Library/Fonts/Arial Bold.ttf"],
    "Linux": ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
              "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
              "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}

# ASS 的 Fontname 用 family 名，不是路径
_FONT_FAMILY = {"Windows": "Microsoft YaHei", "Darwin": "PingFang SC", "Linux": "Noto Sans CJK SC"}


def _find_exe(name, explicit=None, env_key=None, extra_dirs=None):
    if explicit and os.path.isfile(explicit):
        return explicit
    if env_key:
        v = os.environ.get(env_key)
        if v and os.path.isfile(v):
            return v
    w = shutil.which(name)
    if w:
        return w
    for d in (extra_dirs or _FF_DIRS):
        p = os.path.join(d, name + _EXE)
        if os.path.isfile(p):
            return p
    sys.exit(
        f"找不到 {name}。请任选其一：\n"
        f"  1) 装到 PATH\n"
        f"  2) 设置环境变量 {env_key or name.upper()} 指向可执行文件\n"
        f"  3) 命令行传 --ffmpeg / --ffprobe"
    )


def ffmpeg(explicit=None):
    return _find_exe("ffmpeg", explicit, "FFMPEG")


def ffprobe(explicit=None):
    return _find_exe("ffprobe", explicit, "FFPROBE")


def font_file(explicit=None):
    """返回字体文件绝对路径（drawtext 用 fontfile=）"""
    if explicit and os.path.isfile(explicit):
        return explicit
    env = os.environ.get("SUBTITLE_FONT_FILE") or os.environ.get("SUBTITLE_FONT")
    if env and os.path.isfile(env):
        return env
    for p in _FONT_CANDIDATES.get(platform.system(), []):
        if os.path.isfile(p):
            return p
    return None


def font_family(explicit=None):
    """返回 ASS 用的字体族名（libass 走 fontconfig 查找）"""
    if explicit:
        return explicit
    env = os.environ.get("SUBTITLE_FONT")
    if env and not os.path.sep in env and not env.endswith((".ttf", ".ttc", ".otf")):
        return env
    return _FONT_FAMILY.get(platform.system(), "Arial")


def comfy_url(explicit=None):
    return (explicit or os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")


def ff_esc(path):
    """把路径转成 ffmpeg 滤镜串里可用的形式（Windows 盘符冒号要转义）"""
    return path.replace("\\", "/").replace(":", "\\:")

TRACE_NAME = "_mashup_trace.jsonl"


def trace(target_dir, record):
    """在素材目录追加一行操作留痕（JSONL）。失败不阻断主流程。"""
    import json as _json, datetime as _dt
    try:
        os.makedirs(target_dir, exist_ok=True)
        rec = {"ts": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        rec.update(record)
        with open(os.path.join(target_dir, TRACE_NAME), "a", encoding="utf-8") as f:
            f.write(_json.dumps(rec, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False
