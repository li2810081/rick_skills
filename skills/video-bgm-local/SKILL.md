# 视频 BGM 本地版（曲库优先 · 本地生成兜底）

给一条视频配上合适的背景音乐。**三个来源，按成本从低到高用**，全部不依赖云端付费接口。

## 三条路，按顺序选

| 顺位 | 来源 | 成本 | 适用 |
|---|---|---|---|
| **1** | **本地曲库** `<BGM库>/mixkit/` | 0，即时 | 情绪能对上现成 10 首之一 |
| **2** | **本地生成** ComfyUI MiniMax Music 3 | 0，约 20 秒/条 | 要定制情绪/节奏/时长，或曲库没有的情绪 |
| 3 | 爱给网 `aigei-bgm` | 铜币（HQ 25/条） | 前两条都不行时的兜底，注意授权限制 |

**默认先查曲库**。能对上就别生成——省 20 秒，也不会跑偏。

## 标准流程

### 1. 写音乐卡片（必做，30 秒）

不要直接生成。先把需求写成卡片，见 `references/music-card.md`。字段：用途、情绪、曲风、节奏、乐器、情绪走向、时长、是否有口播、要避开什么。

### 2. 查曲库

```bash
python scripts/library_index.py --lib "<BGM库>/mixkit"
```

输出 10 首的情绪/时长/码率。对上就用，跳到第 4 步。

### 3. 曲库没有再生成

```bash
export COMFYUI_URL="http://<ComfyUI主机>:8188"   # 默认 127.0.0.1:8188
python scripts/gen_bgm.py \
  --caption "<按音乐卡片写的英文描述>" \
  --seconds 25 \
  --out "<BGM库>/gen/cheerful_25s.flac"
```

生成不稳定，**一次出 2-3 条不同 seed** 让用户挑。

### 4. 混入视频

```bash
python scripts/mix_bgm.py \
  --video in.mp4 --bgm track.mp3 --out out.mp4 \
  --duck --volume 0.30 --keep-original 0.85
```

| 参数 | 含义 | 默认 |
|---|---|---|
| `--volume` | BGM 增益 | 0.28 |
| `--keep-original` | 原声音量，0=丢弃 | 0.9 |
| `--duck` | 有人声时自动压低 BGM | 关 |
| `--start` | BGM 从第几秒取 | 0 |
| `--no-loop` | BGM 不足时不循环 | 循环 |
| `--fade-in/out` | 淡入淡出秒数 | 0.8 / 1.5 |
| `--lufs` | 输出响度，0=关闭归一 | -16 |

**有口播必须加 `--duck`**，否则 BGM 压人声。

### 5. 交付与复核

必须报：用了哪条（曲库还是生成）、实际时长、文件大小、混音参数。**说明我无法试听**，只能核对时长与能量曲线，音色对不对由用户定。

## 实测性能

| 项 | 数值 |
|---|---|
| 曲库索引 | 10 首，1 秒内 |
| 生成 25 秒曲 | 约 20 秒，FLAC 785kbps |
| 混音 25 秒视频 | 约 3 秒 |
| 全部成本 | 0 |

## 授权

三源的授权范围不同，交付前必须核对 `references/license.md`。要点：

- **Mixkit 曲库**：可商用（社交平台/网络广告/播客/在线点播），**禁止** CD/DVD、电视广播、电子游戏
- **本地生成**：用户自有，无第三方权利限制
- **爱给网**：未购买授权仅限个人学习交流，商用需 CC 专区或购买

## 铁律

1. **先查曲库再生成**，别默认走生成。
2. **必须先写音乐卡片**，否则 caption 一定跑偏。
3. **有口播就 `--duck`**，没有例外。
4. **交付不能说"音乐很搭"**——听不到就不评价。
5. **授权范围要主动说**，尤其爱给网的"免费≠可商用"。

## 环境依赖（换机器不用改代码）

所有脚本通过同目录的 `env.py` 解析外部依赖，**不含任何本机绝对路径**。

| 依赖 | 解析顺序 |
|---|---|
| ffmpeg / ffprobe | `--ffmpeg` 参数 → 环境变量 `FFMPEG` / `FFPROBE` → `PATH` → 常见安装目录 |
| 字幕字体 | `--font` 参数 → `SUBTITLE_FONT`（族名）/ `SUBTITLE_FONT_FILE`（文件路径）→ 按操作系统自动选 |
| ComfyUI | `--comfy` 参数 → `COMFYUI_URL` → `http://127.0.0.1:8188` |

最小要求：**目标机器装了 ffmpeg 且在 PATH 里**，其余都能自动适配。

```bash
# Windows 示例
set FFMPEG=C:////tools////ffmpeg////bin////ffmpeg.exe
set COMFYUI_URL=http://192.168.1.50:8188
# macOS / Linux 示例
export FFMPEG=/opt/homebrew/bin/ffmpeg
export SUBTITLE_FONT="PingFang SC"
```

ComfyUI 产物通过 `/view` HTTP 接口取回，**不要求共享文件系统**；`COMFY_OUTPUT` 仅作为 HTTP 失败时的兜底。

## 配音（TTS · IndexTTS2 零样本克隆）

用一段参考人声克隆音色，把文案念出来。**走 ComfyUI HTTP，不依赖共享文件系统**（参考音经 `/upload/image` 上传，产物经 `/view` 取回）。

```bash
python scripts/gen_voice.py --text "文案内容" --ref 参考音.wav --out 配音.wav
```

| 参数 | 说明 | 默认 |
|---|---|---|
| `--ref` | 参考音，3–15 秒干净人声（无人声停顿、无背景音乐） | 必填 |
| `--target-cps` | 目标语速（字/秒），合理区间 **3.5–4.5** | 4.0 |
| `--comfy` | ComfyUI 地址，亦可 `COMFYUI_URL` | 127.0.0.1:8188 |
| `--emotion` | 情感强度 | 0.7 |
| `--no-atempo` | 不调语速，原样输出 | 关 |

脚本会自己算语速：`字数 / 原始时长`，偏离目标就自动 `atempo` 校正，并在日志里报"原始 vs 调整后"。

### 取参考音的三个要点

1. **3–15 秒**，太长会被模型截断，太短音色不稳。
2. **连续说话段**，避开停顿和静音——先算逐秒能量，取 -19 ~ -24dB 的连续区间。
3. **无背景音乐**，有 BGM 会污染音色。

实测：从 15 秒口播里取 5–12 秒（7 秒连续语音），克隆效果稳定；原声语速 4.1 字/秒，目标 4.0 时无需调整，目标 3.0 时 `atempo 0.731` 精确落到 3.0。

### 与混音衔接

`assemble.py` 的 `voice` 字段直接引用生成结果：

```json
"voice": {"file": "配音.wav", "delay": 0.3, "volume": 1.6},
"original_volume": 0.0
```

**`original_volume` 必须设 0**：素材自带原声，不关会和克隆配音重叠成两个人说话。
