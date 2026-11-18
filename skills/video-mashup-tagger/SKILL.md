---
name: video-mashup-tagger
description: 视频混剪素材的增量扫描与打标索引。当用户需要整理一批视频素材供后期混剪、生成/更新素材索引表、标记可用产品区间与废镜头、或让 AI 后期打开一张表就直接挑素材时使用。产出 video_meta.csv（技术参数+关键帧缓存，增量扫描不重复切帧）与 index.csv（一条视频一个记录：可用区间/动作/景别/机位运动/废镜头范围）。触发词：混剪素材、素材打标、整理视频素材、index.csv、挑镜头、可用区间、废镜头。
agent_created: true
---

# 混剪素材打标（Video Mashup Tagger）

## Overview

把一批视频素材变成"AI 打开就能挑"的索引，核心目的是**避免每次混剪都重新看一遍素材**。

## 先分清两种口径（最重要）

| 素材类型 | 打标粒度 | 用什么 |
|---|---|---|
| **原始素材**（同机位连续拍摄，如本仓"潜水乳胶"批次） | **一条视频一个记录**：可用产品区间 + 动作 + 景别 + 机位运动 + 废镜头范围 | Mode A（默认） |
| **成片**（别人剪辑好的、有多镜头切换） | 一个镜头一个记录：逐镜头 in/out + 描述 | Mode B |

**默认走 Mode A。** 原始素材同机位一镜到底，拆成 5 个"镜头"会把废镜头也算进可用段，反而误导混剪。只有确认素材是成片、存在真实剪辑切点时才用 Mode B。

## Workflow — Mode A：原始素材（默认）

### Step 1 — 增量扫描

```bash
python scripts/scan_index.py --dir <素材目录>
```

产出 `video_meta.csv`：时长/分辨率/fps/编码/音轨 + **关键帧时间戳缓存** + size+mtime 指纹。
幂等：未变更文件第二次运行 `scanned=0 reused=N`，**0 次解码**。

### Step 1.5 — 查重（批次内必做）

同一批素材常有多条"同镜重导出"（文件名时间戳相同、时长相同、字节不同）。用 filename 里的 `YYYYMMDD_HHMMSS` 分组，再对候选组跑 SSIM：

```bash
ffmpeg -hide_banner -i A.mp4 -i B.mp4 -lavfi "[0:v][1:v]ssim" -f null -
```

`All > 0.99` 视为重复。重复条 `use_flag=N`，`note` 写"与IDxx完全重复(SSIM=x)，用IDxx"。
**实测案例**：55 条素材中有 14 条是重复导出（25%），不查重会让混剪白看四分之一。

### Step 2 — 批量拼帧（一次看多条）

```bash
python scripts/extract_batch.py --dir <素材目录> --per-sheet 5 --frames 7
```

- 每张图 5 条视频，每条均匀 7 帧（≈4–5 秒/帧），帧上标真实秒数。
- **700 条只需 140 张图**——这是控制成本的关键，不要一条一张。

### Step 3 — 看批量图定"可用区间"

对每条视频判断：
1. **哪几秒在主动展示产品**（拉伸/举示/正对镜头），哪些只是拿着不动、准备、收尾。
2. **废镜头区间必须显式写出**（如 `0-12;22-25.24`）——AI 靠它直接跳过。
3. **景别**：大特写/特写/近景/中景/全景/远景。
4. **拍摄方式**：手持/固定/稳定器。
5. **镜头运动**：固定/推近/拉远/横摇/跟随/俯仰/晃动。

### Step 3.5 — 边界精修（只对需要的做）

批量图只能定位到 ±4s。需要精确 in/out 时，只对候选区间跑 1fps 细查条：

```bash
ffmpeg -ss <起> -t <长> -i <视频> -vf "fps=1,...,tile=6x4" -frames:v 1 out.jpg
```

注意：`-ss` 放在 `-i` 前会把时间戳归零，标签是相对秒（实际 = 起始秒 + 标签）。

原则：**不必给 700 条都做精修**，只对确定要用的做。

### Step 4 — 写回

```bash
python scripts/write_video_index.py --dir <素材目录> --tags <video_tags.json>
```

产出 `index.csv`，16 列，一条视频一行。字段定义见 `references/schema.md`。

### Step 5 — 抽检

随机抽 3 条，用 `ffmpeg -ss <product_in 前后> -frames:v 1` 抽帧核对"可用区间是否真的在展示产品"。命中率不足 100% 就改，别报"完成"。

## Workflow — Mode B：成片拆解

仅当素材是成片、存在真实剪辑点时使用。

```bash
# 1) 先做场景检测，确认是否真有切点
ffmpeg -hide_banner -i <视频> -vf "select='gt(scene,0.25)',metadata=print" -f null -
# 无输出 = 单一长镜头，回 Mode A

# 2) 有切点再逐镜头拆
python scripts/extract_contact.py --dir <素材目录>
python scripts/write_index.py --dir <素材目录> --tags <shot_tags.json>
```

同模板判重必须先跑 SSIM：`ffmpeg -i A -i B -lavfi ssim -f null -`，>0.95 才算同 take，可复用描述。

## 成本参考（两批实测）

| 环节 | 实测耗时 |
|---|---|
| `scan_index.py` 扫描 | ≈2.2 秒/条（4K 15s 素材，55 条用 2 分 01 秒） |
| 批量拼帧（6 条/张 · 7 帧） | ≈1.9 秒/条（55 条用 1 分 47 秒） |
| SSIM 查重（仅候选组） | ≈2–3 分钟/批 |
| 大模型看图 | ≈40–50 秒/张（每张 6 条 → 约 8 秒/条） |

**实测总耗时**：
- 55 条（4K/15s，含查重+10 张图）：**约 15 分钟** → 约 16 秒/条
- 9 条（1080p/30s，含重建与抽检）：约 20 分钟 → 约 2 分钟/条（含纠错重做）

**推算 700 条**：
- Mode A 初筛（含查重）：**约 3 小时**（7 张图/100 条规模，可分 3–4 批）
- 再加逐条精修区间：+3–5 小时
- Mode B 逐镜头拆解：**8–15 小时**

早前"700 条 1–1.5 小时"的估算偏低，遗漏了查重与逐图判断的推理成本，以本表为准。

## scripts/

| 脚本 | 用途 |
|---|---|
| `scan_index.py` | 增量扫描 → video_meta.csv（含关键帧缓存与指纹） |
| `extract_batch.py` | 批量拼帧，多条视频一张图（Mode A 主力） |
| `extract_contact.py` | 单条全片 1fps 网格（Mode A 精修 / Mode B） |
| `write_video_index.py` | 原始素材级 index.csv（Mode A） |
| `write_index.py` | 镜头级 index.csv（Mode B） |

## 铁律

1. **先判断素材类型再决定粒度。** 原始素材不要拆镜头。
2. **废镜头必须显式标注。** 不标废镜头 = AI 还得自己判断，等于没解决重看问题。
3. **产品识别先看路径。** 从目录名提取产品线索（如"潜水 乳胶差异化前三秒"→乳胶鞋垫/水下），禁止凭外形猜；水下色偏会让颜色判断出错，抽帧确认。
4. **产品名必须具体。** 写"白色乳胶鞋垫横向拉伸"，不写"展示产品"。
5. **不逐条看画面不写描述**，写了要抽检命中率并如实报告。

## 实战踩坑（2026-11-17/18 实测，待修）

以下四条是批量跑三个型号 + 工厂素材时真实撞到的，**脚本尚未修**，用前先自查：

| # | 现象 | 原因 | 临时绕法 | 该修成 |
|---|---|---|---|---|
| 1 | `extract_batch.py --only` 返回 0 张图 | 该批次没有 `video_meta.csv`，或 file_id 与 meta 对不上 | 先跑 `scan_index.py` 生成 meta | 无 meta 时退化到按文件名序号取 |
| 2 | 拼 12 行竖图时 ffmpeg 崩（0xC0000374）| `vstack` 输入行数过多触发堆破坏 | 改 `hstack` 横向拼，或分 2 张各 6 行 | 超过 8 行自动分批 |
| 3 | 只支持单目录扫描 | 未识别 `pool_*` 目录结构 | 逐目录手工跑 | 递归识别池，按池各出一份 index.csv |
| 4 | 708 条只能抽 56 条看 | 没有"全量粗扫 + 抽样精标"两段式 | 手工 `--only` 指定 | 加 `--sample N` 自动等距抽样 |

**最重要的一条**：`--only` 依赖的 file_id 是 `video_meta.csv` 里的行号，**不是文件名**。换批次必须重新确认 ID 映射，否则抽出来的是别的视频。

### 与其他技能的衔接

- 打标产出 `index.csv`（可用区间/景别/动作/visual_score/use_flag）供 `mashup-pipeline` 的剪辑单引用 `file_id`
- 目录级复用：同一批次只需标一次，跨项目直接读
- 注意：`video_meta.csv` 是技术参数（时长/分辨率），`index.csv` 是内容标注，两者**都必须有**才能挑素材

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

## 留痕（默认行为，不需要用户要求）

**只要碰过素材目录，就必须在那里留下痕迹。** 这是硬规则，不是可选项。

### 落盘位置

| 动作 | 产物 | 位置 |
|---|---|---|
| 扫描 | `video_meta.csv` | 素材目录根 |
| 打标 | `index.csv` | 素材目录根 |
| 抽帧 | `_contact/sheets/*.jpg` | 素材目录（默认）|
| 以上任一 | `_mashup_trace.jsonl` | 素材目录根（追加）|

### 留痕格式（JSONL，一行一条）

```json
{"ts": "2026-11-18 15:03:04", "tool": "extract_batch", "videos": 4, "sheets": 1, "frames": 3, "out": "<产物路径>", "out_inside_dir": false}
{"ts": "2026-11-18 15:03:08", "tool": "scan_index", "out": "video_meta.csv", "total": 5, "added": 0, "reused": 5, "missing": 0}
```

**关键字段 `out_inside_dir`**：产物被挪到素材目录外时会写 `false` 并附绝对路径。这样下次打开目录仍能知道图去哪了——不留"标完了但图找不到"的悬案。

### 三个脚本已内置

`scan_index.py` / `extract_batch.py` / `write_index.py` 都会自动追加记录，失败不阻断主流程（NAS 只读时不至于整个任务挂掉）。

### 给使用者的约束

- **不要用 `--out` 把产物挪出素材目录**，除非用户明确要求。默认输出本来就在目录内。
- 挪出去也必须留记录（脚本自动做），不能静默。
- 判断"这个目录处理过没有"：先看有没有 `_mashup_trace.jsonl`，再看 `video_meta.csv` / `index.csv` 是否存在。
