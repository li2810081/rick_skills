# 镜头打标 JSON 格式示例

大模型看 `grids/grid_IDxx.jpg` 后，按下面格式输出镜头清单，保存为任意 `.json` 文件（UTF-8），交给 `write_index.py`。

## 结构

```json
{
  "shots": [
    {
      "file_id": 1,
      "shot_no": 1,
      "in_s": 0,
      "out_s": 2,
      "shot_desc": "潜水员水下翻转入画，双腿高举后落向长椅，仰拍水面光斑",
      "shot_role": "hook",
      "scene": "水下长椅",
      "subject": "潜水员单人",
      "has_text": 1,
      "visual_score": 4,
      "use_flag": "Y",
      "note": ""
    },
    {
      "file_id": 1,
      "shot_no": 2,
      "in_s": 2,
      "out_s": 16,
      "shot_desc": "潜水员背对坐长椅，手持蓝色包装与白色乳胶鞋垫逐一展示",
      "shot_role": "product",
      "scene": "水下长椅",
      "subject": "潜水员单人",
      "has_text": 1,
      "visual_score": 5,
      "use_flag": "Y",
      "note": "与ID09同模板"
    }
  ]
}
```

## 字段约束（与 schema.md 一致）

- `file_id`：整数，对应 video_meta.csv。
- `shot_no`：整数，视频内从 1 递增。
- `in_s` / `out_s`：数字（秒），必须是该视频关键帧整秒。
- `shot_role`：只能取 `hook` / `product` / `action` / `interaction` / `transition` / `detail`。
- `use_flag`：`Y` / `N` / `MAYBE`。
- `visual_score`：1–5 整数。
- `has_text`：0 或 1。

## 增量写回

`write_index.py` 按 `(file_id, shot_no)` 作为唯一键：
- 已存在的键 → 更新该镜头行；
- 新键 → 追加；
- 未在 JSON 中出现的已有镜头 → 保留不动。

因此可分多次打标（如先做小样 2 个视频，再补其余），不会互相覆盖。
