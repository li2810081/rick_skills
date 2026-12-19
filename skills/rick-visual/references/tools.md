# 制作工具

用已有通道。图片沿用已配置的图像工具（如 baoyu-image-gen），视频、音频及画布可用已配置的即梦。先查宿主能力和实际可用性。没有对应通道时继续能做的本地工作，交代缺口。不要擅自换网关、上传私人材料或把文字方案当作成品。

以下示例从技能目录执行。Python 3.10+，本地剪辑和审片需 PATH 中的 FFmpeg、ffprobe，含 libx264 与 AAC。审片用 Pillow，像素核对另用 NumPy。用新输出目录保留原始素材。只使用可信本地文件。

## 素材多时建立索引

```text
python scripts/scan_index.py --dir clips --csv job/video_meta.csv
python scripts/check_video.py clips/a.mp4 --cuts 1,2 --out-dir job/a
python scripts/write_video_index.py --dir job --tags job/tags.json
```

先建 job 目录。第一步读取 clips 当前层的 MP4。复扫关注新增、变更和失踪编号。文件同名替换要重新看图和打标。怀疑缓存过期时加 --force。第二步的切点换成真实秒数，未知时先省略。打标前打开联系表，短促动作回看原片。

第三步适用于原始素材，一条素材一行。tags.json 示例里的编号、文件名、秒数和描述要按实物替换。

```json
{"videos":[{"file_id":1,"filename":"a.mp4","product_in":0.2,"product_out":1.8,"action":"指向鞋内","use_flag":"Y","note":"仅能展示位置"}]}
```

按 ID 合并到 job/index.csv，同 ID **整行替换**，提交更新时带齐要保留的字段。标签写入串行执行。剪好的成片另存逐镜表，避免混用。缺失或内容已换的文件不能直接用旧标签选镜。

## 剪辑单

clip.json 内路径相对于剪辑单。以下样例需要两条各至少 2 秒的素材、一条至少 2.5 秒的备选素材和 4 秒音乐。无音乐时删除 audio。

```json
{
  "width": 1080, "height": 1920, "fps": 30, "duration": 4,
  "shots": [
    {"id":"open","src":"a.mp4","in":0,"out":2,"role":"提出疑问"},
    {"id":"detail","src":"b.mp4","in":0,"out":2,"role":"给出证据"}
  ],
  "audio": [{"src":"music.wav","shot":"open","duration":4,"gain":0.3}],
  "variants": {"B":{"shot":"open","src":"alt.mp4","in":0.5}}
}
```

```text
python scripts/cut.py clip.json
python scripts/cut.py clip.json --out review/A.mp4
python scripts/cut.py clip.json --variant B --out review/B.mp4
python scripts/check_video.py review/B.mp4 --duration 4 --width 1080 --height 1920 --require-audio --cuts 2 --out-dir review/B
```

首条只校验计划与本地媒体，输出每镜位置、帧数和 cuts。指定 --out 才编码，拒绝覆盖。按整数帧率将每段时长就近取整至一帧。画面为居中填满裁切，优先用同画幅素材。默认原声关闭，镜头加 "sound":1 时取该片原声。额外音轨按 shot 对齐，offset 为相对该镜头的延迟，in 为音源起点，duration 为取用长度，单位均为秒。gain 为线性倍数。不要让音频越过片尾。用返回的 cuts 审每一版。

适用于短片粗剪和简单硬切。替换镜头时，沿用时长，源文件和入点至少改变一项。需要转场、跟踪、调色、字幕或变速时选现有精剪工具，再按 [成片审查](review-video.md) 复核最终文件。像素锁区另见 [改图](edit.md)。

## 已有项目

- 使用 video-mashup-tagger 的项目可复用 video_meta.csv。逐镜索引与本工具的单条视频索引分开存放。
- 已有 mashup-pipeline 剪辑单用其 assemble.py --sheet 原单路径 --dry-run 核对。两套 JSON 不混用。以导出文件检查字幕与原声。
- 已有 video-bgm-local 可以继续用它生成经授权的配音与音乐。先核实服务和音色，再把本地结果放入音轨。不要预设自动闪避已经生效。

本套件不捆绑生成服务。离线回归用 `python -B -m unittest discover -s tests`。
