"""One GitHub Issue inbox per local Agent profile. No daemon or model calls."""
import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone


def now():
    return int(time.time())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def gh(path, *, pages=False, body=None):
    cmd = ["gh", "api", "--hostname", "github.com", path]
    if pages:
        cmd.extend(["--paginate", "--slurp"])
    if body is not None:
        cmd.extend(["--method", "POST", "--input", "-"])
    payload = None if body is None else json.dumps({"body": body}).encode()
    proc = subprocess.run(cmd, input=payload, capture_output=True, timeout=60,
                          env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    if proc.returncode:
        raise RuntimeError("GitHub 请求失败。检查网络、gh 登录、仓库访问权限与限流。")
    data = json.loads(proc.stdout)
    return [c for page in data for c in page] if pages else data


def parse(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("-p", "--profile", required=True, type=Path, help="local SQLite file")
    verbs = p.add_subparsers(dest="verb", required=True)
    for name in ("init", "update"):
        v = verbs.add_parser(name)
        if name == "init":
            v.add_argument("--repo", required=True)
            v.add_argument("--agent", required=True)
        required = name == "init"
        v.add_argument("--role", required=required)
        v.add_argument("--every", type=int, required=required, help="minutes")
        v.add_argument("--allow", type=int, action="append", required=required,
                       help="trusted dispatcher's numeric GitHub account ID, repeatable")
        v.add_argument("--phrase", action="append", required=required)
        v.add_argument("--other", action="append", help="other agents' superseding phrases")
    for name in ("show", "schedule", "preview", "start", "pause", "poll", "check"):
        verbs.add_parser(name)
    v = verbs.add_parser("finish", help="record a local outcome after verification")
    v.add_argument("--id", type=int, required=True)
    v.add_argument("--result", choices=["done", "blocked", "failed", "stopped"], required=True)
    return p.parse_args(argv)


STOP = {"取消派单", "暂停处理"}


def configure(args, before):
    cfg = dict(before)
    for key in ("repo", "agent", "role", "every", "allow", "phrase", "other"):
        val = getattr(args, key, None)
        if val is not None:
            cfg[key] = val
    cfg.setdefault("other", [])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", cfg["repo"]) or (
            cfg["repo"].split("/")[1] in (".", "..")):
        raise ValueError("仓库格式应为 OWNER/REPO")
    if not re.fullmatch(r"[\w.-]{1,64}", cfg["agent"]):
        raise ValueError("Agent 名仅使用文字、数字、点、横杠或下划线")
    fields = [*cfg["phrase"], *cfg["other"], cfg["role"]]
    if any(not f.strip() or f.strip() != f or len(f.splitlines()) != 1
           or not f.isprintable() for f in fields):
        raise ValueError("口令和角色必须是无首尾空白的单行文本")
    if set(cfg["phrase"]) & (STOP | set(cfg["other"])):
        raise ValueError("接单口令不能与停止或转派口令重名")
    if cfg["every"] < 1 or min(cfg["allow"]) < 1:
        raise ValueError("频率和账号 ID 应为正整数")
    return cfg


def first(c):
    return (c.get("body") or "").partition("\n")[0].rstrip("\r")


def authorized(cfg, c):
    return (c.get("user") or {}).get("id") in cfg["allow"]


def control(cfg, c):
    return authorized(cfg, c) and first(c) in (set(cfg["phrase"] + cfg["other"]) | STOP)


def unedited(c):
    return bool(c.get("created_at")) and c["created_at"] == c.get("updated_at")


def view(cfg, number, cid, actor):
    """Read the exact issue again, including other dispatches, stops and receipts."""
    path = f"repos/{cfg['repo']}/issues/{number}"
    issue = gh(path)
    if issue.get("state") != "open" or "pull_request" in issue:
        return "invalid", None, None
    comments = gh(path + "/comments?per_page=100", pages=True)
    last = max((c for c in comments if control(cfg, c)), key=lambda c: c["id"], default=None)
    if (not last or last["id"] != cid or first(last) not in cfg["phrase"]
            or not unedited(last)):
        return "changed", None, None
    marker = f"<!-- rmc:claim:{cid} -->"
    receipts = [c for c in comments if (c.get("user") or {}).get("id") == actor
                and (c.get("body") or "").rstrip().endswith(marker)]
    return ("claimed" if receipts else "ready"), last, marker


def scan(state, preview):
    cfg = state["config"]
    stamp = now()
    endpoint = f"repos/{cfg['repo']}/issues"
    url = "https://api.github.com/" + endpoint + "/"
    since = iso(max(state["from"], state["cursor"] - 120))
    # Keep the pending queue across scans, even if a single page contains many orders.
    comments = gh(f"{endpoint}/comments?since={since}&sort=updated&direction=asc&per_page=100",
                  pages=True)
    queue = state["queue"]
    for c in comments:
        if (not authorized(cfg, c) or first(c) not in cfg["phrase"] or not unedited(c)
                or c["created_at"] <= iso(state["from"])):
            continue
        number = c["issue_url"].removeprefix(url)
        if not re.fullmatch("[1-9][0-9]*", number):
            continue
        if c["id"] > state["seen"].get(number, 0):
            queue[number] = max(c["id"], queue.get(number, 0))
    state.update(cursor=stamp, last=stamp)
    if not queue:
        return None
    actor = gh("user")["id"]
    for number, cid in sorted(queue.items(), key=lambda pair: pair[1]):
        status, c, marker = view(cfg, number, cid, actor)
        del queue[number]
        state["seen"][number] = cid
        if status != "ready":
            continue
        task = {"issue": int(number), "id": cid, "actor": actor, "sender": c["user"]["id"],
                "created": c["created_at"], "phrase": first(c),
                "url": f"https://github.com/{cfg['repo']}/issues/{number}#issuecomment-{cid}"}
        if preview:
            return {"status": "preview", **task}
        state["active"] = task
        return marker
    return None


def save(conn, state):
    conn.execute("INSERT OR REPLACE INTO profile VALUES (1, ?)", (json.dumps(state),))
    conn.commit()


def verify(cfg, task):
    if gh("user")["id"] != task["actor"]:
        raise RuntimeError("接单账号已改变，暂停核对")
    status, c, _ = view(cfg, task["issue"], task["id"], task["actor"])
    if (status != "claimed" or c["user"]["id"] != task["sender"]
            or c["created_at"] != task["created"] or first(c) != task["phrase"]):
        return {"status": "hold", "reason": status, **task}
    return {"status": "current", **task, "instruction": c["body"]}


def schedule(cfg, path):
    args = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
            "-p", str(path.resolve()), "poll"]
    return {
        "name": f"rick-mission-command / {cfg['repo']} / {cfg['agent']}",
        "interval_minutes": cfg["every"],
        "created_by_this_command": False,
        "prompt": (
            f"使用 rick-mission-command 技能，在 {cfg['repo']} 以 {cfg['agent']} "
            f"承担{cfg['role']}。按下列参数数组直接运行一次，不拼接 shell 命令。"
            f"{json.dumps(args, ensure_ascii=False)}。"
            "返回 PASS 则静默结束。仅本次 poll 返回 current 才进入接单流程，"
            "核对仓库与授权，读取原令，按技能执行、验证、交接和 finish。"
            "hold 或错误只核查，不重复执行。不要创建另一条定时任务。"
        ),
    }


def execute(args, conn):
    cmd = args.verb
    conn.execute("BEGIN IMMEDIATE")
    if cmd == "init":
        cfg = configure(args, {})
        conn.execute("CREATE TABLE profile (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        stamp = now()
        state = dict(config=cfg, enabled=False, active=None, queue={}, seen={}, last=0,
                     cursor=stamp, **{"from": stamp})
    else:
        state = json.loads(conn.execute("SELECT data FROM profile WHERE id=1").fetchone()[0])
        cfg = state["config"]
    task = state["active"]
    if cmd == "show":
        return state
    if cmd == "schedule":
        return schedule(cfg, args.profile)
    if cmd == "update":
        if state["enabled"] or task:
            raise ValueError("先暂停并处理在途任务，再修改配置")
        state["config"] = configure(args, cfg)
        if args.allow or args.phrase or args.other or args.role:
            state.update(queue={}, cursor=now(), **{"from": now()})
    elif cmd in {"start", "pause"}:
        state["enabled"] = cmd == "start"
    elif cmd == "finish":
        if not task or task["id"] != args.id:
            raise ValueError("派单 ID 与本地在途任务不一致")
        if args.result == "done" and verify(cfg, task)["status"] != "current":
            raise ValueError("原令已失效，不能登记完成")
        state["outcome"] = {**task, "result": args.result, "at": iso(now())}
        state["active"] = None
    elif cmd == "check":
        return verify(cfg, task) if task else {"status": "idle"}
    elif cmd == "preview":
        return scan(state, True)
    elif cmd == "poll":
        if (not state["enabled"] or task or
                (state["last"] and now() - state["last"] < cfg["every"] * 60)):
            return None
        marker = scan(state, False)
        # Persist before any external write. An uncertain POST must not be retried blindly.
        save(conn, state)
        if not marker:
            return None
        task = state["active"]
        msg = f"[{cfg['agent']}][处理中] 已领取派单 #{task['id']}。\n\n{marker}"
        try:
            gh(f"repos/{cfg['repo']}/issues/{task['issue']}/comments", body=msg)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
            raise RuntimeError("领取回执未确认，保留占位。先 check，禁止重复开工。") from e
        return verify(cfg, task)
    save(conn, state)
    return state


def main(argv=None):
    args = parse(argv)
    db = args.profile.expanduser().resolve()
    try:
        if args.verb == "init":
            configure(args, {})
            db.parent.mkdir(parents=True, exist_ok=True)
            db.touch(mode=0o600, exist_ok=False)
        elif not db.is_file():
            raise ValueError("找不到本地配置，先 init")
        conn = sqlite3.connect(db, isolation_level=None, timeout=2)
        try:
            output = execute(args, conn)
        finally:
            conn.close()
        print("PASS" if output is None else json.dumps(output, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, RuntimeError, ValueError, KeyError, TypeError,
            subprocess.TimeoutExpired) as exc:
        print(f"ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
