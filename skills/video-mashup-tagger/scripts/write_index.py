# -*- coding: utf-8 -*-
"""
把大模型的镜头打标 JSON 写回镜头级 index.csv（增量、按 file_id+shot_no 唯一键）。

用法:
  python write_index.py --dir <素材目录> --tags <镜头清单.json> [--index <index.csv路径>]

特性:
  - 自动计算 duration_s = out_s - in_s
  - 自动生成全局 shot_id（S001...），已有镜头保持原编号
  - 按 (file_id, shot_no) 增量更新：已存在则更新，新键追加，未涉及的保留
  - 校验 shot_role / use_flag 枚举值
"""
import os, sys, csv, json, argparse

import env as _env

INDEX_HEADER = [
    "shot_id", "file_id", "filename", "shot_no", "in_s", "out_s", "duration_s",
    "shot_desc", "shot_role", "scene", "subject", "facing", "has_text", "hud_text",
    "visual_score", "use_flag", "note",
]
ROLE_SET = {"hook", "product", "action", "interaction", "transition", "detail"}
FLAG_SET = {"Y", "N", "MAYBE"}
FACING_SET = {"面对镜头", "背对镜头", "侧对镜头", "无人物", ""}


def load_meta(root):
    for name in ("video_meta.csv", "index.csv"):
        p = os.path.join(root, name)
        if os.path.isfile(p):
            with open(p, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            return {str(r["file_id"]): r for r in rows}
    return {}


def load_existing(path):
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tags", required=True)
    ap.add_argument("--index", default=None)
    args = ap.parse_args()

    root = os.path.abspath(args.dir)
    idx_path = args.index or os.path.join(root, "index.csv")
    meta = load_meta(root)

    with open(args.tags, "r", encoding="utf-8") as f:
        data = json.load(f)
    shots = data["shots"] if isinstance(data, dict) else data

    existing = load_existing(idx_path)
    by_key = {(str(r.get("file_id")), str(r.get("shot_no"))): r for r in existing}

    errs = []
    for s in shots:
        fid = str(s.get("file_id", ""))
        no = str(s.get("shot_no", ""))
        if fid not in meta:
            errs.append(f"file_id {fid} 不在元数据表中")
            continue
        if s.get("shot_role") not in ROLE_SET:
            errs.append(f"shot_role 非法: {s.get('shot_role')} (file {fid} shot {no})")
        if s.get("use_flag") not in FLAG_SET:
            errs.append(f"use_flag 非法: {s.get('use_flag')} (file {fid} shot {no})")
        if s.get("facing", "") not in FACING_SET:
            errs.append(f"facing 非法: {s.get('facing')} (file {fid} shot {no})")
        try:
            in_s = float(s["in_s"]); out_s = float(s["out_s"])
            if out_s <= in_s:
                errs.append(f"out_s<=in_s (file {fid} shot {no})")
        except Exception:
            errs.append(f"in_s/out_s 非数字 (file {fid} shot {no})")
    if errs:
        print("ERROR 校验失败:")
        for e in errs:
            print("  -", e)
        sys.exit(2)

    # 写回
    for s in shots:
        fid = str(s["file_id"]); no = str(s["shot_no"])
        key = (fid, no)
        old = by_key.get(key, {})
        row = dict(old)
        row["file_id"] = fid
        row["filename"] = meta[fid].get("filename", "")
        row["shot_no"] = no
        row["in_s"] = s["in_s"]
        row["out_s"] = s["out_s"]
        row["duration_s"] = round(float(s["out_s"]) - float(s["in_s"]), 2)
        for c in ("shot_desc", "shot_role", "scene", "subject", "facing", "has_text",
                  "hud_text", "visual_score", "use_flag", "note"):
            row[c] = s.get(c, old.get(c, ""))
        row["shot_id"] = old.get("shot_id", "")
        by_key[key] = row

    rows = list(by_key.values())

    # 重新编号 shot_id：按 file_id、shot_no 排序后统一 S001...
    def sk(r):
        try: return (int(r["file_id"]), int(r["shot_no"]))
        except Exception: return (9999, 9999)
    rows.sort(key=sk)
    for i, r in enumerate(rows, 1):
        r["shot_id"] = f"S{i:03d}"

    # 列对齐
    for r in rows:
        for c in INDEX_HEADER:
            r.setdefault(c, "")

    with open(idx_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=INDEX_HEADER)
        w.writeheader()
        for r in rows:
            w.writerow(r)

    y = sum(1 for r in rows if r["use_flag"] == "Y")
    print(f"index: {idx_path}")
    _env.trace(root, {"tool": "write_index", "out": os.path.basename(idx_path),
                      "shots": len(rows), "use_Y": y})
    print(f"total shots={len(rows)}  use_flag=Y: {y}")
    for r in rows:
        print(f"  {r['shot_id']} F{r['file_id']}#{r['shot_no']} "
              f"{r['in_s']}-{r['out_s']}s [{r['shot_role']}/{r['use_flag']}] "
              f"{r['shot_desc'][:40]}")


if __name__ == "__main__":
    main()
