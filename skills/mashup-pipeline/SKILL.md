# 混剪流水线（编排层）

把"剪辑单 JSON"变成成片。这是把打标、花字、BGM、配音四件套串起来的中间层——之前每出一条片都要手写脚本，现在一条命令。

## 两个脚本

| 脚本 | 作用 |
|---|---|
| `assemble.py` | 吃剪辑单 → 切段/拼接/烧字幕/混音 → 成片 |
| `project.py` | 项目状态落盘（project.json），长任务断点续跑 |

## 剪辑单 schema

```json
{
  "name": "工厂背书_25s",
  "meta": "<素材批次目录>/video_meta.csv",
  "target": {"w":1080,"h":1920,"fps":25,"crf":20},
  "clips": [
    {"file_id": 193, "in": 0.0, "out": 2.5, "zoom": 1.0, "speed": 1.0}
  ],
  "subs": [
    {"start": 0.1, "end": 2.4, "text": "乳胶鞋垫**源头工厂**", "style": "Sub"}
  ],
  "bgm":   {"file": "track.flac", "volume": 0.42, "fade_in": 0.8, "fade_out": 1.9},
  "voice": {"file": "vo.wav", "delay": 0.5, "volume": 1.5},
  "out": "final.mp4"
}
```

### 关键语义（踩过坑）

- **`in` / `out` 是绝对时间，不是时长**。要 2 秒从第 3 秒开始，写 `in:3, out:5`。写成 `in:3, out:2` 会得到负时长。
- `zoom > 1.0` 会先放大再裁中心，用来从全景素材里"取特写"，制造景别变化。
- `speed` 是倍速，1.7 表示加速 1.7 倍（视频 `setpts` + 音频 `atempo` 同步）。
- `meta` 指向该批次的 `video_meta.csv`，脚本靠它把 `file_id` 映射回文件名。
- `subs` 里 `**关键词**` 会变黄高亮；`style` 取 `Sub / Hook / Tag / CTA`。

## 用法

```bash
python scripts/assemble.py --sheet sheet.json
python scripts/assemble.py --sheet sheet.json --out 新片.mp4 --keep-temp
```

流程：切段归一化 → 拼接 → 烧字幕 → 混音 → 响度归一（-15 LUFS）。

## 项目状态

```bash
python scripts/project.py init --dir 项目A --name 工厂背书 --src "<素材库根目录>"
python scripts/project.py set  --dir 项目A --key intent.platform --value 视频号
python scripts/project.py stage --dir 项目A --stage scan --status done
python scripts/project.py output --dir 项目A --path out/final.mp4
python scripts/project.py show --dir 项目A
```

阶段固定 6 个：`scan → tag → plan → assign → render → verify`。
重启后读 `project.json` 就知道做到哪一步，不依赖会话记忆。

## 已验证的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 成片比预期短 | 把 `dur` 当 `out` 填 | `out = in + dur`，脚本会打印每段"请求 vs 实得" |
| `Invalid file index` | 输入索引按参数个数算 | 脚本已改为独立计数器 |
| `NameError: burned` | 输出路径变量未定义 | 已修 |
| 烧字幕失败 | 盘符冒号破坏滤镜串 | 脚本在临时目录内用相对路径 `ass=subs.ass` |
| 字幕重复 | Tag 和首帧 Sub 文案相同 | 剪辑单里二选一，别都放 |
| 素材不够长 | `in+时长 > 源时长` | 脚本自动缩短并打印警告 |

## 回归验证（改脚本后必跑）

工厂背书 25 秒是基准：

```
预期 25.0s / 实测 25.15s / 18.2MB / 8 段 / 9 条字幕
```

用 `build/cred3/sheet.json` 跑一遍，对得上就没坏。

## 尚未实现（脚本不存在，勿调用）

- 批量分配（assign）：按池分配素材、防撞片
- 自动校验（verify）：时长/分辨率/黑帧/音量
- pool 结构：`scan_index.py` 还不识别 `pool_*` 目录

**当前定位**：单条成片已可一键复现；批量分配尚未实现。

## 水印处理（delogo / 模糊块）

剪辑单支持 `"delogo": {"x":..,"y":..,"w":..,"h":..}`，可用全局或逐段覆盖（`clips[i].delogo`，写 `null` 表示该段不处理）。

- 坐标以**输出画布**（1080×1920）为基准，内部按 `zoom` 自动换算：`x*z - W*(z-1)/2`。
- 实测 `delogo` 在纹理区域会拉出**横向条纹**，比模糊更难看；脚本已改为 **crop→boxblur→overlay** 的模糊块，观感更接近"刻意打码"。

### 踩过的坑（DJI 素材）

1. **水印位置不固定**。同一批 DJI 素材，`dji OSMO` 与山形 `Adventure` logo 的尺寸和位置会随镜头变化（像 App 内叠加层），固定坐标盖不全。
2. **特写镜头水印压脸**。生硬模糊会变成"打码脸"，比留着水印更难接受。对策：优先换镜头，或用更大 zoom 把水印挤出画面（需 z≈1.67，代价太大）。
3. 先抽**全画幅**帧定位（不要只裁一角目测），否则容易误判位置——我因此返工了三轮。


## BGM 选曲：一条片子一首，且必须是电商语汇

### 视频配乐的两种语言（别混用）

| | 影视/广告片语言 | 电商短视频语言 |
|---|---|---|
| 配器 | 弦乐铺底、心跳低鼓、金属噪音、无人机感 | 打击乐、放克、拍手、架子鼓、贝斯、电子鼓、合成器 |
| 情绪 | 压抑、史诗、紧张、工业 | 轻快、活力、时尚、促销、可信 |
| 开篇 | 前奏铺垫 10~20 秒 | **前 5 秒内必须有强节奏点** |
| BPM | 自由 | 卡点类 120–140；口播类 100–110 |

**实测踩坑**：曾用"心跳低鼓+压抑"配痛点片、"金属敲击+工业噪音"配工厂片——那是纪录片语言，电商场景完全不搭。客户一句话点破。

### 按内容类型选

| 内容类型 | BPM | 配器 | 参考描述 |
|---|---|---|---|
| **口播/痛点/科普**（有人声）| 100–110 | 极简叙事钢琴 + 轻底鼓 + 轻拍手 | `minimal narrative piano with soft kick and light handclaps, clean steady groove from the first second, instrumental only, wide space for male voiceover` |
| **产品展示/卖点** | 118–126 | 明亮拨弦合成器 + 四踩底鼓 + 拍手 | `upbeat product promo pop, bright plucked synth arpeggio, four-on-the-floor kick, claps, energetic and trustworthy` |
| **快剪/卡点**（≤15s）| 126–132 | 放克鼓组 + 指响 + 弹跳贝斯 | `funk drum loop with handclaps and finger snaps, bouncy bass, punchy from the very first beat` |
| **工厂/实力/背书** | 116–122 | 有力鼓组 + 明亮铜管 + 上扬 Pad | `confident corporate percussion, driving kick and toms, bright brass stabs, uplifting synth pad, large scale` |

### 硬规则

1. **纯音乐，no vocals**。有歌词会抢口播注意力。
2. **BGM 时长 ≥ 视频时长 + 3~5 秒**。等长会被淡出吃光尾段（实测掉到 -50dB）。
3. 音量：有配音 0.45~0.50；纯字幕片 0.55。
4. 成片验收：人声段约 -18dB，尾部 BGM 应落在 -27 ~ -33dB，低于 -35dB 偏轻。
5. 自查"开篇是否有节奏"：取前 5 秒，按 0.1 秒窗算 RMS，**能量跳变次数 ≥ 8** 说明有鼓点；低于 5 说明前奏太长，电商不能用。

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

## 自动避废段（auto_trim）

`index.csv` 里的 `waste_ranges` 记录了首尾废段（无产品、空镜、抖动、过曝），开 `auto_trim` 后脚本会**自动把请求区间夹到可用段内**。

```json
{
  "index": "<批次目录>/index.csv",
  "auto_trim": true,
  "clips": [{"file_id": 30, "in": 2.0, "out": 6.0}]
}
```

不写 `index` 时默认取 `meta` 同目录的 `index.csv`。

### 行为

- 把 `[in,out]` 与"全片减去废段"后的可用区间求交集，取重叠最大的那段
- 重叠不足 0.3 秒直接报错，不静默出片
- 有调整就打印 `避废: 2.00-6.00 -> 4.00-6.00（腰 +2.00s / +0.00s）`

### 实测（鞋型适配 55 条批次）

| 段 | 请求 | 废段 | 实际裁到 |
|---|---|---|---|
| id30 | 2.0–6.0 | `0-4`、`12.48-14.48` | **4.0–6.0**（裁首 2s）|
| id12 | 6.0–9.0 | `0-3`、`7-15.44` | **6.0–7.0**（裁尾 2s）|

### 边界（重要）

| 能做到 | 做不到 |
|---|---|
| 首尾整段废镜头 | 段**中间**的瞬时虚焦、遮挡、眨眼 |
| 有 `index.csv` 的批次 | 没打标的批次（无数据，等于不生效）|
| 按产品区间切 | 自动判断"这段内容够不够好" |

**不写 `auto_trim` 时行为完全不变**，老的剪辑单不受影响。
