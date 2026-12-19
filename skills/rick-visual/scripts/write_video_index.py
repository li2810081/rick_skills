# -*- coding: utf-8 -*-
"""
写回"原始素材级"索引 index.csv —— 一条视频一个记录。

适用：原始拍摄素材（同机位连续拍摄），只需知道"哪段能用、什么动作、什么景别机位"。
不适用：别人剪好的成片（需要另建逐镜头拆解表）。

用法:
  python write_video_index.py --dir <素材目录> --tags <video_tags.json>

已有索引按 file_id 合并。本批同编号标签整行更新，未提交的记录保留。
同一编号指向不同文件名时终止写入，请先核对 video_meta.csv 和索引。

字段: file_id filename duration_s product_in product_out product_dur action
      shot_size camera_type camera_move facing waste_ranges hud_text
      visual_score use_flag note
"""
import argparse
import csv
import json
import math
import os
import sys
import tempfile

HEADER = [
    "file_id", "filename", "duration_s", "product_in", "product_out", "product_dur",
    "action", "shot_size", "camera_type", "camera_move", "facing",
    "waste_ranges", "hud_text", "visual_score", "use_flag", "note",
]
SHOT_SIZE_SET = {"大特写", "特写", "近景", "中景", "中近景", "全景", "远景", ""}
CAM_TYPE_SET = {"手持", "固定", "稳定器", "云台", ""}
CAM_MOVE_SET = {"固定", "推近", "拉远", "横摇", "跟随", "俯仰", "晃动", "固定(轻微晃动)", ""}
FLAG_SET = {"Y", "N", "MAYBE"}
ALLOWED = {"shot_size": SHOT_SIZE_SET, "camera_type": CAM_TYPE_SET,
           "camera_move": CAM_MOVE_SET, "use_flag": FLAG_SET}


def read_table(path, *, is_index=False):
    rows = {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        fields = reader.fieldnames or []
        if is_index and fields != HEADER:
            raise ValueError(f"{path} 的索引表头与预期不符")
        if len(set(fields)) != len(fields) or not {"file_id", "filename", "duration_s"} <= set(fields):
            raise ValueError(f"{path} 表头重复或缺列")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path} 第 {reader.line_num} 行列数不符")
            fid = row["file_id"]
            if not fid.isdecimal() or not row["filename"].strip():
                raise ValueError(f"{path} 第 {reader.line_num} 行 file_id 或 filename 非法")
            if fid in rows:
                raise ValueError(f"{path} 重复 file_id {fid}")
            rows[fid] = row
    return rows


def write_atomic(path, rows):
    # 临时文件和目标在同一目录，关闭后再替换，兼容 Windows。
    tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                      dir=os.path.dirname(os.path.abspath(path)), delete=False)
    try:
        with tmp:
            writer = csv.DictWriter(tmp, fieldnames=HEADER)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp.name, path)
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tags", required=True)
    ap.add_argument("--index", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    idx_path = args.index or os.path.join(root, "index.csv")
    meta_path = os.path.join(root, "video_meta.csv")
    if not os.path.isfile(meta_path):
        sys.exit(f"ERROR: {meta_path} not found")
    try:
        meta = read_table(meta_path)
        try:
            merged = read_table(idx_path, is_index=True)
        except FileNotFoundError:
            merged = {}
        with open(args.tags, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError, csv.Error) as exc:
        ap.error(str(exc))
    items = data["videos"] if isinstance(data, dict) and "videos" in data else data
    if not isinstance(items, list) or any(not isinstance(v, dict) for v in items):
        ap.error("标签应为数组或包含 videos 数组的对象")

    errs = []
    for fid, previous in merged.items():
        if fid in meta and previous["filename"] != meta[fid]["filename"]:
            errs.append(f"file_id {fid} 文件名冲突: {previous['filename']} / {meta[fid]['filename']}")
    seen = set()
    for v in items:
        fid = str(v.get("file_id", ""))
        if fid in seen:
            errs.append(f"本批重复 file_id {fid}")
            continue
        seen.add(fid)
        if fid not in meta:
            errs.append(f"file_id {fid} 不存在于 video_meta.csv")
            continue
        if meta[fid].get("missing") == "1":
            errs.append(f"file_id {fid} 素材已缺失")
            continue
        if "filename" in v and v["filename"] != meta[fid]["filename"]:
            errs.append(f"file_id {fid} 标签文件名与 video_meta.csv 不符")
        for field, choices in ALLOWED.items():
            value = v.get(field, "")
            if not isinstance(value, str) or value not in choices:
                errs.append(f"{field} 非法: {value} (file {fid})")
        try:
            if isinstance(v["product_in"], bool) or isinstance(v["product_out"], bool):
                raise ValueError
            dur = float(meta[fid]["duration_s"])
            pin, pout = float(v["product_in"]), float(v["product_out"])
        except (KeyError, ValueError, TypeError, OverflowError):
            errs.append(f"product_in/out 或 duration_s 缺失或非数字 (file {fid})")
            continue
        if not math.isfinite(dur) or not 0 <= pin < pout <= dur:
            errs.append(f"要求 0 <= product_in < product_out <= duration_s (file {fid})")
            continue
        merged[fid] = {
            **{field: v.get(field, "") for field in HEADER},
            "file_id": fid,
            "filename": meta[fid]["filename"],
            "duration_s": dur,
            "product_dur": round(pout - pin, 2),
        }
    if errs:
        print("ERROR 校验失败:")
        for e in errs:
            print("  -", e)
        sys.exit(2)

    rows = sorted(merged.values(), key=lambda r: int(r["file_id"]))
    try:
        write_atomic(idx_path, rows)
    except (OSError, ValueError, csv.Error) as exc:
        ap.error(f"索引写入失败: {exc}")

    print(f"index: {idx_path}")
    print(f"videos={len(rows)}  use_flag=Y: {sum(1 for r in rows if r['use_flag']=='Y')}")
    print(f"{'ID':>4} {'时长':>7} {'可用区间':>14} {'时长':>6} {'景别':>5} {'机位/运动':>12} {'采用':>4}")
    for r in rows:
        print(f"{r['file_id']:>4} {r['duration_s']:>7} "
              f"{str(r['product_in'])+'-'+str(r['product_out']):>14} {r['product_dur']:>6} "
              f"{r['shot_size']:>5} {(r['camera_type']+'/'+r['camera_move']):>12} {r['use_flag']:>4}")


if __name__ == "__main__":
    main()
