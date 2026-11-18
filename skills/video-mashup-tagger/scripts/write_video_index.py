# -*- coding: utf-8 -*-
"""
写回"原始素材级"索引 index.csv —— 一条视频一个记录。

适用：原始拍摄素材（同机位连续拍摄），只需知道"哪段能用、什么动作、什么景别机位"。
不适用：别人剪好的成片（那种才需要逐镜头拆解，用 write_index.py）。

用法:
  python write_video_index.py --dir <素材目录> --tags <video_tags.json>

字段: file_id filename duration_s product_in product_out product_dur action
      shot_size camera_type camera_move facing waste_ranges hud_text
      visual_score use_flag note
"""
import os, sys, csv, json, argparse

HEADER = [
    "file_id", "filename", "duration_s", "product_in", "product_out", "product_dur",
    "action", "shot_size", "camera_type", "camera_move", "facing",
    "waste_ranges", "hud_text", "visual_score", "use_flag", "note",
]
SHOT_SIZE_SET = {"大特写", "特写", "近景", "中景", "中近景", "全景", "远景", ""}
CAM_TYPE_SET = {"手持", "固定", "稳定器", "云台", ""}
CAM_MOVE_SET = {"固定", "推近", "拉远", "横摇", "跟随", "俯仰", "晃动", "固定(轻微晃动)", ""}
FLAG_SET = {"Y", "N", "MAYBE"}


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
    with open(meta_path, encoding="utf-8-sig", newline="") as f:
        meta = {str(r["file_id"]): r for r in csv.DictReader(f)}

    with open(args.tags, encoding="utf-8") as f:
        data = json.load(f)
    items = data["videos"] if isinstance(data, dict) and "videos" in data else data

    errs = []
    for v in items:
        fid = str(v.get("file_id", ""))
        if fid not in meta:
            errs.append(f"file_id {fid} 不存在于 video_meta.csv")
            continue
        if v.get("shot_size", "") not in SHOT_SIZE_SET:
            errs.append(f"shot_size 非法: {v.get('shot_size')} (file {fid})")
        if v.get("camera_type", "") not in CAM_TYPE_SET:
            errs.append(f"camera_type 非法: {v.get('camera_type')} (file {fid})")
        if v.get("camera_move", "") not in CAM_MOVE_SET:
            errs.append(f"camera_move 非法: {v.get('camera_move')} (file {fid})")
        if v.get("use_flag", "") not in FLAG_SET:
            errs.append(f"use_flag 非法: {v.get('use_flag')} (file {fid})")
        try:
            pin, pout = float(v["product_in"]), float(v["product_out"])
            if pout <= pin:
                errs.append(f"product_out<=product_in (file {fid})")
        except Exception:
            errs.append(f"product_in/out 缺失或非数字 (file {fid})")
    if errs:
        print("ERROR 校验失败:")
        for e in errs:
            print("  -", e)
        sys.exit(2)

    rows = []
    for v in items:
        fid = str(v["file_id"])
        dur = float(meta[fid].get("duration_s") or 0)
        pin, pout = float(v["product_in"]), float(v["product_out"])
        row = {
            "file_id": fid,
            "filename": meta[fid].get("filename", ""),
            "duration_s": dur,
            "product_in": v["product_in"],
            "product_out": v["product_out"],
            "product_dur": round(pout - pin, 2),
            "action": v.get("action", ""),
            "shot_size": v.get("shot_size", ""),
            "camera_type": v.get("camera_type", ""),
            "camera_move": v.get("camera_move", ""),
            "facing": v.get("facing", ""),
            "waste_ranges": v.get("waste_ranges", ""),
            "hud_text": v.get("hud_text", ""),
            "visual_score": v.get("visual_score", ""),
            "use_flag": v.get("use_flag", ""),
            "note": v.get("note", ""),
        }
        rows.append(row)

    rows.sort(key=lambda r: int(r["file_id"]))
    with open(idx_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    print(f"index: {idx_path}")
    print(f"videos={len(rows)}  use_flag=Y: {sum(1 for r in rows if r['use_flag']=='Y')}")
    print(f"{'ID':>4} {'时长':>7} {'可用区间':>14} {'时长':>6} {'景别':>5} {'机位/运动':>12} {'采用':>4}")
    for r in rows:
        print(f"{r['file_id']:>4} {r['duration_s']:>7} "
              f"{str(r['product_in'])+'-'+str(r['product_out']):>14} {r['product_dur']:>6} "
              f"{r['shot_size']:>5} {(r['camera_type']+'/'+r['camera_move']):>12} {r['use_flag']:>4}")


if __name__ == "__main__":
    main()
