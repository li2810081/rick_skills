# -*- coding: utf-8 -*-
"""项目状态持久化：断点续跑，不依赖会话记忆

用法:
  python project.py init  --dir <项目目录> --name <项目名> [--src <素材库>]
  python project.py set   --dir <项目目录> --key target.platform --value 视频号
  python project.py show  --dir <项目目录>
  python project.py stage --dir <项目目录> --stage scan --status done

project.json 结构:
{
  "name": "...", "src": "...", "created": "...", "updated": "...",
  "intent": {"platform": "", "duration": null, "ratio": "9:16", "count": 1, "style": "", "bgm_src": ""},
  "plan":   {"slots": [], "gaps": []},
  "stages": {"scan": "pending", "tag": "pending", "plan": "pending",
             "assign": "pending", "render": "pending", "verify": "pending"},
  "outputs": [], "notes": []
}
"""
import os, sys, json, argparse, datetime

STAGES = ["scan", "tag", "plan", "assign", "render", "verify"]


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def path_of(d):
    return os.path.join(d, "project.json")


def load(d):
    p = path_of(d)
    if not os.path.isfile(p):
        sys.exit(f"没有 project.json：{p}\n先跑 project.py init")
    return json.load(open(p, encoding="utf-8"))


def save(d, obj):
    obj["updated"] = now()
    json.dump(obj, open(path_of(d), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def cmd_init(a):
    os.makedirs(a.dir, exist_ok=True)
    p = path_of(a.dir)
    if os.path.isfile(p) and not a.force:
        sys.exit(f"已存在 {p}，加 --force 覆盖")
    obj = {
        "name": a.name or os.path.basename(os.path.abspath(a.dir)),
        "src": a.src or "",
        "created": now(), "updated": now(),
        "intent": {"platform": "", "duration": None, "ratio": "9:16",
                   "count": 1, "style": "", "bgm_src": ""},
        "plan": {"slots": [], "gaps": []},
        "stages": {k: "pending" for k in STAGES},
        "outputs": [], "notes": [],
    }
    save(a.dir, obj)
    print(f"init {p}")


def cmd_set(a):
    obj = load(a.dir)
    keys = a.key.split(".")
    cur = obj
    for k in keys[:-1]:
        cur = cur.setdefault(k, {})
    val = a.value
    if val.lower() in ("true", "false"):
        val = val.lower() == "true"
    else:
        try:
            val = int(val) if val.isdigit() else (float(val) if val.replace(".", "", 1).isdigit() else val)
        except Exception:
            pass
    cur[keys[-1]] = val
    save(a.dir, obj)
    print(f"{a.key} = {val}")


def cmd_stage(a):
    obj = load(a.dir)
    if a.stage not in STAGES:
        sys.exit(f"stage 必须是 {STAGES}")
    obj["stages"][a.stage] = a.status
    save(a.dir, obj)
    print(f"{a.stage} -> {a.status}")


def cmd_add_output(a):
    obj = load(a.dir)
    obj.setdefault("outputs", []).append({"path": a.path, "at": now()})
    save(a.dir, obj)
    print(f"+ {a.path}")


def cmd_show(a):
    obj = load(a.dir)
    print(f'项目 {obj["name"]}   源: {obj.get("src") or "-"}')
    print(f'更新 {obj.get("updated")}')
    it = obj.get("intent", {})
    print(f'目标: 平台={it.get("platform") or "-"}  时长={it.get("duration") or "-"}  '
          f'比例={it.get("ratio")}  条数={it.get("count")}  风格={it.get("style") or "-"}')
    print("阶段:")
    for k in STAGES:
        print(f'  {k:<8}{obj["stages"].get(k, "pending")}')
    gaps = obj.get("plan", {}).get("gaps") or []
    if gaps:
        print("缺口:")
        for g in gaps:
            print(f'  - {g}')
    outs = obj.get("outputs") or []
    if outs:
        print(f'产出 {len(outs)} 个:')
        for o in outs[-5:]:
            print(f'  {o["path"]}')


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("init"); p1.add_argument("--dir", required=True); p1.add_argument("--name")
    p1.add_argument("--src"); p1.add_argument("--force", action="store_true"); p1.set_defaults(fn=cmd_init)

    p2 = sub.add_parser("set"); p2.add_argument("--dir", required=True)
    p2.add_argument("--key", required=True); p2.add_argument("--value", required=True); p2.set_defaults(fn=cmd_set)

    p3 = sub.add_parser("stage"); p3.add_argument("--dir", required=True)
    p3.add_argument("--stage", required=True); p3.add_argument("--status", required=True); p3.set_defaults(fn=cmd_stage)

    p4 = sub.add_parser("output"); p4.add_argument("--dir", required=True)
    p4.add_argument("--path", required=True); p4.set_defaults(fn=cmd_add_output)

    p5 = sub.add_parser("show"); p5.add_argument("--dir", required=True); p5.set_defaults(fn=cmd_show)

    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
