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

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import command_flow as flow
import team_flow as parallel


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
            v.add_argument("--workflow", help="default, team, or trusted workflow JSON file")
            identities = v.add_mutually_exclusive_group()
            identities.add_argument("--member", action="append", help="Agent=GitHub numeric ID")
            identities.add_argument("--shared-account", type=int, help="explicitly bind all agents to this ID")
            v.add_argument("--auto-dispatch", action="store_true", help="authorize host handoff in schedule")
        required = name == "init"
        v.add_argument("--team", type=Path, help="团队 JSON 配置，更新前须全员暂停并结清旧单")
        v.add_argument("--role")
        v.add_argument("--every", type=int, required=required, help="minutes")
        v.add_argument("--allow", type=int, action="append", required=required,
                       help="trusted dispatcher's numeric GitHub account ID, repeatable")
        v.add_argument("--phrase", action="append")
        v.add_argument("--other", action="append", help="other agents' superseding phrases")
    for name in ("show", "schedule", "preview", "start", "pause", "poll", "check", "reconcile"):
        verbs.add_parser(name)
    v = verbs.add_parser("advance", help="preview or publish one verified transition")
    v.add_argument("--id", required=True, help="MC-issue-root-sequence")
    v.add_argument("--result", required=True)
    v.add_argument("--plan", type=Path, help="团队任务清单 JSON 文件")
    v.add_argument("--target", help="需返工的任务标识")
    ev = v.add_mutually_exclusive_group(required=True)
    ev.add_argument("--evidence")
    ev.add_argument("--evidence-file", type=Path)
    v.add_argument("--send", action="store_true")
    v = verbs.add_parser("reassign", help="由指挥官将团队任务转交给其他合资格成员")
    v.add_argument("--id", required=True, help="MC-issue-root-sequence")
    v.add_argument("--to", required=True)
    v.add_argument("--evidence", required=True)
    v.add_argument("--send", action="store_true")
    v.set_defaults(evidence_file=None)
    v = verbs.add_parser("trace", help="verify latest or selected chain on GitHub")
    v.add_argument("--issue", type=int)
    v.add_argument("--id")
    v.add_argument("--expect", help="require this exact first-line phrase for --id")
    v.add_argument("--agent", help="require this receiver for --id")
    v = verbs.add_parser("finish", help="record a local outcome after verification")
    v.add_argument("--id", type=int, required=True)
    v.add_argument("--result", choices=["done", "blocked", "failed", "stopped"], required=True)
    return p.parse_args(argv)


STOP = {"取消派单", "暂停处理"}


def configure(args, before):
    cfg = dict(before)
    manual = any(getattr(args, k) is not None for k in ("role", "phrase", "other"))
    if args.verb == "init":
        if args.team is not None or args.workflow == "team":
            if args.team is None or args.workflow not in (None, "team", "default"):
                raise ValueError("团队配置用 --team 文件，可搭配 --workflow team")
            if manual or args.member or args.shared_account is not None:
                raise ValueError("团队成员、账号、角色和口令须统一写在 --team 文件中")
            args.workflow = "team"
            cfg.update(parallel.setup(args, before))
        elif args.workflow:
            cfg.update(flow.setup(args))
        elif args.member or args.shared_account is not None or args.auto_dispatch or not (args.role and args.phrase):
            raise ValueError("单人模式需要 --role 和 --phrase。团队模式使用 --workflow default 与 --member")
    elif before.get("parallel"):
        if manual or args.allow is not None:
            raise ValueError("团队档案不能单独修改授权人、角色或口令")
        if args.team is not None:
            args.workflow = "team"
            args.agent, args.repo, args.allow = before["agent"], before["repo"], before["allow"]
            args.auto_dispatch = before.get("auto_dispatch", False)
            cfg.update(parallel.setup(args, before))
    elif args.team is not None:
        raise ValueError("只有用 --team 初始化的团队档案才能更新团队配置")
    elif "workflow" in before and (args.allow or manual):
        raise ValueError("团队模式仅支持单独改频率。变更授权与口令须为全员建立同期新配置")
    for key in ("repo", "agent", "role", "every", "allow", "phrase", "other"):
        val = getattr(args, key, None)
        if val is not None:
            cfg[key] = val
    cfg.setdefault("other", [])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", cfg["repo"]) or (
            cfg["repo"].split("/")[1] in (".", "..")):
        raise ValueError("仓库格式应为 OWNER/REPO")
    cfg["repo"] = cfg["repo"].lower()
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


def timeline(cfg, issue, target=None):
    if "workflow" not in cfg or int(issue) < 1:
        raise ValueError("需要有效的团队配置和 Issue 编号")
    path = f"repos/{cfg['repo']}/issues/{issue}"
    info = gh(path)
    if "pull_request" in info:
        return {"status": "invalid", "reason": "忽略 PR", "commands": []}
    rows = gh(path + "/comments?per_page=100", pages=True)
    replay = parallel.replay if cfg.get("parallel") else flow.replay
    report = replay(cfg, issue, rows, target)
    report["open"] = info.get("state") == "open"
    return report


def trace(cfg, args):
    issue = args.issue
    if args.id:
        match = re.fullmatch(r"MC-([1-9][0-9]*)-([1-9][0-9]*)-[0-9]{2,3}", args.id)
        if not match or (issue is not None and int(match[1]) != issue):
            raise ValueError("编号应为 MC-工单号-首令评论ID-两至三位序号，且与 Issue 一致")
        issue = int(match[1])
    if issue is None or ((args.expect is not None or args.agent is not None) and not args.id):
        raise ValueError("按 --issue 或 --id 追踪。校验口令或执行者时必须给出 --id")
    report = timeline(cfg, issue, args.id)
    report["verified"] = report["status"] not in {"empty", "invalid", "hold"}
    if args.id:
        row = next((c for c in report["commands"] if c["command_id"] == args.id), None)
        if not row:
            raise ValueError("命令不存在或无法核实")
        report["selected"] = args.id
        if args.expect is not None or args.agent is not None:
            if not report["verified"]:
                raise ValueError("命令链校验失败，不能核准口令")
            if args.expect is not None and args.expect != row["phrase"]:
                raise ValueError("口令与该命令编号不符")
            if args.agent is not None and args.agent != row["agent"]:
                raise ValueError("执行者与该命令编号不符")
            report["matched"] = True
    return report


def inspect_order(cfg, task, report):
    rows = report["commands"]
    current = rows[-1] if rows else {}
    if (not report.get("open") or report["status"] != "claimed" or
            any(task[k] != current.get(k) for k in ("command_id", "id", "source", "actor", "agent"))):
        return {"status": "hold", "reason": report.get("reason", report["status"]), **task}
    return {"status": "current", **current, "root_url": rows[0]["url"],
            "handoffs": [{"command_id": x["command_id"], "result": x["result"],
                          "evidence": x["evidence"]} for x in rows[:-1]]}


def reconcile(cfg, state):
    pending = state.get("sending")
    if not pending:
        raise ValueError("无待核对的交接")
    task = state["active"]
    report = timeline(cfg, task["issue"], task["command_id"])
    matched = next((c for c in report["commands"] if c["command_id"] == task["command_id"]), None)
    if (not matched or not matched.get("delivery") or matched["source"] != task["source"]
            or matched["result"] != pending["result"]
            or flow.digest(matched["evidence"]) != pending["evidence_hash"]):
        return {"status": "hold", "command_id": task["command_id"],
                "reason": "未确认原交接，请核查 trace，不自动重发"}
    out = {**pending, "status": "sent", "delivery": matched["delivery_url"]}
    state["outcome"] = out
    del state["sending"]
    state["active"] = None
    return out


def advance(args, cfg, state, conn):
    task = state["active"]
    if "workflow" not in cfg or not task or args.id != task["command_id"]:
        raise ValueError("命令编号与当前在途任务不符")
    if state.get("sending"):
        raise ValueError("交接结果待核实，请用 reconcile 回查")
    if gh("user")["id"] != task["actor"]:
        raise ValueError("当前账号不是接令账号")
    report = timeline(cfg, task["issue"])
    if inspect_order(cfg, task, report)["status"] != "current":
        raise ValueError("指令已变化或校验失败，请用 trace 核查")
    evidence = (args.evidence if args.evidence_file is None else
                args.evidence_file.read_text(encoding="utf-8-sig")).replace("\r\n", "\n").strip()
    text, stage, next_id = flow.handoff(cfg, report["commands"], args.result, evidence)
    pending = {"command_id": args.id, "result": args.result, "next": next_id,
               "stage": stage, "evidence_hash": flow.digest(evidence)}
    if not args.send:
        return {"status": "preview", "body": text, **pending}
    if not state["enabled"]:
        raise ValueError("已暂停，不能发送新派单")
    state["sending"] = pending
    save(conn, state)
    try:
        gh(f"repos/{cfg['repo']}/issues/{task['issue']}/comments", body=text)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        raise RuntimeError("未确认交接是否已发布。只执行 reconcile 核查，不重复发送。") from e
    conn.execute("BEGIN IMMEDIATE")
    state = json.loads(conn.execute("SELECT data FROM profile WHERE id=1").fetchone()[0])
    if state.get("sending") != pending:
        raise ValueError("本地占位已变更，请用 trace 回查")
    outcome = reconcile(cfg, state)
    save(conn, state)
    return outcome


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
                or "<!-- rmc2" in c["body"] or "<!-- rmc3" in c["body"]
                or c["created_at"] <= iso(state["from"])):
            continue
        number = c["issue_url"].lower().removeprefix(url.lower())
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


def scan_team(state, preview):
    cfg = state["config"]
    stamp = now()
    endpoint = f"repos/{cfg['repo']}/issues"
    since = iso(max(state["from"], state["cursor"] - 120))
    comments = gh(f"{endpoint}/comments?since={since}&sort=updated&direction=asc&per_page=100",
                  pages=True)
    queue = state["queue"]
    for c in comments:
        if (first(c) not in cfg["phrase"] or not unedited(c) or
                not (authorized(cfg, c) or flow.sender(c) in cfg["members"].values())
                or c["created_at"] <= iso(state["from"])):
            continue
        num = c["issue_url"].lower().removeprefix(f"https://api.github.com/{endpoint}/".lower())
        if re.fullmatch("[1-9][0-9]*", num) and c["id"] > state["seen"].get(num, 0):
            queue[num] = max(c["id"], queue.get(num, 0))
    state.update(cursor=stamp, last=stamp)
    for num, _ in sorted(queue.items(), key=lambda pair: pair[1]):
        report = timeline(cfg, num)
        del queue[num]
        if report["status"] == "hold":
            state["seen"][num] = report["commands"][0]["id"]
            return {"status": "hold", "issue": int(num), "prior": report["prior"],
                    "reason": report["reason"]}
        if not report.get("open") or report["status"] != "waiting":
            continue
        task = report["commands"][-1]
        if (task["agent"] != cfg["agent"] or task["id"] <= state["seen"].get(num, 0)
                or task["created"] <= iso(state["from"])):
            continue
        if gh("user")["id"] != task["actor"]:
            raise ValueError("当前 GitHub 账号与此 Agent 的团队绑定不符")
        if preview:
            return {"status": "preview", **task}
        state["seen"][num] = task["id"]
        state["active"] = task
        return flow.receipt(cfg, task)
    return None


def save(conn, state):
    conn.execute("INSERT OR REPLACE INTO profile VALUES (1, ?)", (json.dumps(state),))
    conn.commit()


def verify(cfg, task):
    if gh("user")["id"] != task["actor"]:
        raise RuntimeError("接单账号已改变，暂停核对")
    if "workflow" in cfg:
        return inspect_order(cfg, task, timeline(cfg, task["issue"]))
    status, c, _ = view(cfg, task["issue"], task["id"], task["actor"])
    if (status != "claimed" or c["user"]["id"] != task["sender"]
            or c["created_at"] != task["created"] or first(c) != task["phrase"]):
        return {"status": "hold", "reason": status, **task}
    return {"status": "current", **task, "instruction": c["body"]}


def schedule(cfg, path):
    args = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
            "-p", str(path.resolve()), "poll"]
    handover = "按技能执行、验证、交接和 finish。"
    if cfg.get("parallel"):
        handover = (
            "先用 check 核对命令、依赖和上游证据。指挥官领取规划任务后，"
            "按团队角色、依赖、写入范围、测试和验收条件编制任务清单，"
            "用 advance --id 当前编号 --result ready --plan 清单文件 --evidence 规划依据 预览。"
            "成员只处理当前任务，写入限于获授权的 paths，使用独立工作目录，"
            "写入前和交付前复查 check。按当前 command_id、允许结果和公开证据执行 advance 预览。"
            + ("只在已授权的团队范围内核对后加 --send 发送一次，结果不明先用 reconcile 核查。"
               if cfg.get("auto_dispatch") else "只生成交接草稿，不得发送后续指令。")
            + "发现冲突先停写并报告。不得擅自转派、扩大权限、合并或发布。"
        )
    elif "workflow" in cfg:
        handover = ("按技能核对原令、执行、复核版本和证据。用当前 command_id、合法结果和公开证据执行 advance 预览，"
                    + ("按已授权的默认流程核对后带 --send 发布一次，失败只用 reconcile 查证。"
                       if cfg["auto_dispatch"] else "仅生成草稿，不得发送。")
                    + "不执行发布、合并或越权任务。")
    return {
        "name": f"rick-mission-command / {cfg['repo']} / {cfg['agent']}",
        "interval_minutes": cfg["every"],
        "created_by_this_command": False,
        "prompt": (
            f"使用 rick-mission-command 技能，在 {cfg['repo']} 以 {cfg['agent']} "
            f"承担{cfg['role']}。按下列参数数组直接运行一次，不拼接 shell 命令。"
            f"{json.dumps(args, ensure_ascii=False)}。"
            "返回 PASS 则静默结束。仅本次 poll 返回 current 才进入接单流程，"
            f"核对仓库与授权，读取原令。{handover}"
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
        if cfg.get("parallel"):
            cfg["activated"] = iso(stamp)
        state = dict(config=cfg, enabled=False, active=None, queue={}, seen={}, last=0,
                     cursor=stamp, **{"from": stamp})
    else:
        state = json.loads(conn.execute("SELECT data FROM profile WHERE id=1").fetchone()[0])
        cfg = state["config"]
    if cfg.get("parallel") and cmd in {
            "preview", "poll", "check", "reconcile", "advance", "reassign", "finish"}:
        return parallel.execute(args, conn, state, gh, now, iso, timeline, save)
    if cmd == "reassign" or (cmd == "advance" and (args.plan is not None or args.target is not None)):
        raise ValueError("只有 --team 团队档案支持 reassign、--plan 或 --target")
    task = state["active"]
    team = "workflow" in cfg
    scan_once = scan_team if team else scan
    if cmd == "trace":
        return trace(cfg, args)
    if cmd == "advance":
        return advance(args, cfg, state, conn)
    if cmd == "reconcile":
        outcome = reconcile(cfg, state)
        save(conn, state)
        return outcome
    if cmd == "show":
        return state
    if cmd == "schedule":
        return schedule(cfg, args.profile)
    if cmd == "update":
        if state["enabled"] or task or state.get("sending"):
            raise ValueError("先暂停、处理在途任务并核实待发送记录，再修改配置")
        state["config"] = configure(args, cfg)
        if args.team is not None:
            stamp = now()
            state["config"]["activated"] = iso(stamp)
            state["config"]["previous"] = [*cfg.get("previous", []),
                {"until": iso(stamp), **{k: cfg[k] for k in ("activated", "team", "members", "flow_id")}}]
            state.update(queue={}, seen={}, last=0, cursor=stamp, **{"from": stamp})
        elif args.allow or args.phrase or args.other or args.role:
            state.update(queue={}, cursor=now(), **{"from": now()})
    elif cmd in {"start", "pause"}:
        state["enabled"] = cmd == "start"
    elif cmd == "finish":
        if team and args.result != "stopped":
            raise ValueError("团队模式请使用 advance 交接，不能直接 finish")
        if not task or task["id"] != args.id:
            raise ValueError("派单 ID 与本地在途任务不一致")
        if team:
            current = timeline(cfg, task["issue"])
            if current.get("open") and current["status"] in ("waiting", "claimed") and (
                    current["commands"][-1]["command_id"] == task["command_id"]):
                raise ValueError("请先核实在途交接或由授权人取消原令")
            state.pop("sending", None)
        if args.result == "done" and verify(cfg, task)["status"] != "current":
            raise ValueError("原令已失效，不能登记完成")
        state["outcome"] = {**task, "result": args.result, "at": iso(now())}
        state["active"] = None
    elif cmd == "check":
        return verify(cfg, task) if task else {"status": "idle"}
    elif cmd == "preview":
        return scan_once(state, True)
    elif cmd == "poll":
        if (not state["enabled"] or task or
                (state["last"] and now() - state["last"] < cfg["every"] * 60)):
            return None
        marker = scan_once(state, False)
        # Persist before any external write. An uncertain POST must not be retried blindly.
        save(conn, state)
        if not marker:
            return None
        if isinstance(marker, dict):
            return marker
        task = state["active"]
        msg = marker if team else f"[{cfg['agent']}][处理中] 已领取派单 #{task['id']}。\n\n{marker}"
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
            parsed = argparse.Namespace(**vars(args))
            configure(parsed, {})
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
