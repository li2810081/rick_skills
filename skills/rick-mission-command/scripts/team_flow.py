"""Issue-local parallel missions. The shared record is the original comment stream."""
import base64
import json
from pathlib import Path
import re
import secrets

from command_flow import STOP, body, digest, identity, link, original, sender
from team_rules import ancestors, validate_plan, validate_team


RESULTS = {"plan": ["ready"], "write": ["done"], "read": ["done"],
           "test": ["passed", "failed"], "accept": ["accepted", "rejected"]}
SUCCESS = {"ready", "done", "passed", "accepted"}
MARKER = "<!-- rmc3 "
EVENT = re.compile(r"\n\n<!-- rmc3 (MC-[0-9]+-[0-9]+-[0-9]{2,3}) ([A-Za-z0-9+/=]+) ([0-9a-f]{64}) -->\Z")


def load(path):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("配置或计划中有重复字段")
        return dict(pairs)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def setup(args, before):
    if not args.team or args.phrase or args.other or args.role or getattr(args, "member", None) or (
            getattr(args, "shared_account", None) is not None):
        raise ValueError("并行模式只使用 --team 名单绑定成员、角色与口令")
    team = validate_team(load(args.team))
    agent = getattr(args, "agent", None) or before["agent"]
    members = team["members"]
    if agent not in members:
        raise ValueError("执行者不在授权名单中")
    args.phrase = [members[agent]["phrase"]]
    if agent == team["commander"]:
        args.phrase.append(team["root"])
    args.other = []
    args.role = "、".join(members[agent]["roles"])
    return dict(workflow="team", parallel=True, team=team,
                members={a: m["id"] for a, m in members.items()},
                auto_dispatch=getattr(args, "auto_dispatch", before.get("auto_dispatch", False)),
                flow_id=digest("rmc3", team, sorted(set(args.allow or before["allow"]))))


def current(report):
    return {x["key"]: x for x in report["commands"]}


def find(report, number):
    row = next((x for x in report["commands"] if x["command_id"] == number), None)
    if not row:
        raise ValueError("找不到此命令编号")
    return row


def issue_order(cfg, report, task, comment, previous=None, reason=None):
    team = cfg["team"]
    rows = report["commands"]
    if len(rows) >= 999:
        raise ValueError("命令过多，请核对后结束本轮")
    number = f'{report["prefix"]}-{len(rows)+1:02d}'
    agent = task["agent"]
    planning = task["key"] == "plan"
    kind = "plan" if planning else team["roles"][task["role"]]
    row = dict(task, kind=kind, command_id=number, issue=report["issue"], id=comment["id"],
               actor=cfg["members"][agent], sender=sender(comment), status="waiting",
               source=identity(comment), created=comment["created_at"], claim=None, result=None,
               phrase=team["root"] if planning else team["members"][agent]["phrase"],
               url=link(cfg, report["issue"], comment["id"]), allowed=RESULTS[kind] + ["blocked"],
               needs=task.get("needs", []), paths=task.get("paths", []))
    if kind == "write":
        row["branch"] = "mission/" + number.lower()
    if previous:
        row.update(replaces=previous["command_id"], reason=reason)
        previous.update(status="superseded", replaced_by=number)
    rows.append(row)


def refresh(report):
    latest = current(report)
    for row in latest.values():
        if row["status"] not in ("ready", "waiting"):
            continue
        deps = [latest[k] for k in row["needs"]]
        row["parents"] = [d["command_id"] for d in deps]
        row["status"] = "ready" if all(d["result"] in SUCCESS for d in deps) else "waiting"
    if report.get("status") == "escalated":
        return
    if any(r["result"] == "accepted" for r in latest.values()):
        report["status"] = "complete"
    elif any(r["status"] in ("ready", "claimed") for r in latest.values()):
        report["status"] = "running"
    else:
        report["status"] = "blocked"


def require_open(report):
    if not report.get("open", True) or report["status"] not in ("running", "blocked"):
        raise ValueError("工单不可执行或记录异常，先核对 trace")


def validate_event(cfg, report, event, actor):
    require_open(report)
    team = cfg["team"]
    commander = team["commander"]
    op = event["op"]
    row = find(report, event["id"])
    if actor != (cfg["members"][commander] if op == "reassign" else row["actor"]):
        raise ValueError("账号与该指令不符")
    status = row["status"]
    if op == "claim":
        if status != "ready" or not re.fullmatch("[0-9a-f]{32}", event["nonce"]):
            raise ValueError("不能领取未就绪或已接任务")
        return []
    evidence = event["evidence"]
    if not isinstance(evidence, str) or not evidence.strip() or len(evidence) > 10000 or "<!--" in evidence:
        raise ValueError("需要公开证据或阻塞原因，上限 10000 字，禁止嵌入标记")
    if op == "reassign":
        dest = event["to"]
        if (status not in ("ready", "waiting", "blocked") or row["kind"] == "plan"
                or dest == row["agent"] or row["role"] not in team["members"].get(dest, {}).get("roles", [])):
            raise ValueError("仅可将未领或已报阻塞的任务改派给同角色的其他成员")
        original_task = next(t for t in report["tasks"] if t["key"] == row["key"])
        return [dict(original_task, agent=dest)]
    result = event["result"]
    if op != "advance" or status != "claimed" or result not in row["allowed"]:
        raise ValueError("只可回报已领取且结果合法的自己的任务")
    if (result == "ready") != ("plan" in event) or (result in ("failed", "rejected")) != ("target" in event):
        raise ValueError("规划就绪时必须且仅此时提供 --plan。测试失败或验收退回时必须且仅此时提供 --target")
    if result == "ready":
        return validate_plan(team, event["plan"])
    if result not in ("failed", "rejected"):
        return []
    target = event["target"]
    tasks = report["tasks"]
    latest = current(report)
    if target not in ancestors(tasks, row["key"]):
        raise ValueError("返工须指向当前任务的上游任务标识")
    if report["repairs"] >= team["max_repairs"]:
        return []
    affected = [t for t in tasks if t["key"] == target or target in ancestors(tasks, t["key"])]
    if any(latest[t["key"]] is not row and latest[t["key"]]["status"] == "claimed" for t in affected):
        raise ValueError("受影响分支仍有人执行，待其交付或明确停工后再退回")
    return [dict(t, agent=latest[t["key"]]["agent"]) for t in affected]


def render(cfg, report, event, actor):
    """Seal only this task and its inputs. A sibling's receipt cannot stale this one."""
    new = validate_event(cfg, report, event, actor)
    r = find(report, event["id"])
    op = event["op"]
    label = {"claim": "处理中", "advance": event.get("result"), "reassign": "改派"}[op]
    agent = cfg["team"]["commander"] if op == "reassign" else r["agent"]
    lines = [f'[{agent}][{label}] {r["command_id"]} · {r["key"]}', f'派单 {r["url"]}']
    if op != "claim":
        lines += ["", "交付依据", event["evidence"]]
    if new:
        if len(report["commands"]) + len(new) > 999:
            raise ValueError("命令编号已达上限")
        lines += ["", "任务清单（前置任务全部通过后接单）"]
        for i, t in enumerate(new, len(report["commands"]) + 1):
            phrase = cfg["team"]["members"][t["agent"]]["phrase"]
            lines.append(f'- {report["prefix"]}-{i:02d} · {t["key"]} · {t["agent"]} · {t["role"]} · {phrase}'
                         f' · 依赖 {", ".join(t.get("needs", [])) or "无"}'
                         f' · 写入范围 {", ".join(t.get("paths", [])) or "无"}\n  {t["goal"]}')
    elif label in ("failed", "rejected"):
        lines.append("已到返工上限，停止派单，等待人工处理。")
    payload = base64.b64encode(json.dumps(event, ensure_ascii=False, sort_keys=True,
                                          separators=(",", ":")).encode()).decode()
    text = "\n".join(lines)
    inputs = [find(report, cid).get("delivery_source") for cid in r["parents"]]
    seal = digest(cfg["repo"], cfg["flow_id"], report["commands"][0]["source"], r["source"],
                  r.get("claim_source"), r.get("delivery_source"), inputs, actor, payload, text)
    message = f'{text}\n\n{MARKER}{r["command_id"]} {payload} {seal} -->'
    if len(message.encode()) > 64000:
        raise ValueError("单条评论过长，请缩短计划或证据")
    return message, new


def apply_event(cfg, report, event, c, new):
    row = find(report, event["id"])
    url = link(cfg, report["issue"], c["id"])
    if event["op"] == "claim":
        row.update(status="claimed", claim=c["id"], claim_url=url, claim_source=identity(c),
                   nonce=event["nonce"])
    elif event["op"] == "advance":
        result = event["result"]
        row.update(status="done" if result == "ready" else result, result=result, evidence=event["evidence"], delivery=c["id"],
                   delivery_source=identity(c), delivery_url=url, finished=c["created_at"])
        if result == "ready":
            report["tasks"] = new
        if result in ("failed", "rejected"):
            row["target"] = event["target"]
            if new:
                report["repairs"] += 1
            else:
                report["status"] = "escalated"
    latest = current(report)
    for t in new:
        issue_order(cfg, report, t, c, latest.get(t["key"]), event["evidence"])
    report["events"].append(dict(id=c["id"], op=event["op"], command_id=row["command_id"],
                                 actor=sender(c), url=url, hash=digest(body(c))))
    refresh(report)


def replay(cfg, issue, rows, target=None):
    n = int(issue)
    path = f'https://api.github.com/repos/{cfg["repo"]}/issues/{n}'
    stream = sorted((c for c in rows if (c.get("issue_url") or "").lower() == path.lower()),
                    key=lambda c: c["id"])
    # Keep historical trace queries tied to the roster that authorized the run.
    if target:
        root_id = int(target.split("-")[2])
        created = next((c["created_at"] for c in stream if c["id"] == root_id), None)
        if created:
            version = next((v for v in cfg.get("previous", []) if created <= v["until"]), None)
            if version:
                cfg = {**cfg, **version}
                stream = [c for c in stream if c["created_at"] <= version["until"]]
    stream = [c for c in stream if c["created_at"] > cfg.get("activated", "")]
    team = cfg["team"]
    report = dict(issue=n, repo=cfg["repo"], status="empty", commands=[], events=[],
                  flow_id=cfg["flow_id"], repairs=0)
    for c in stream:
        text = body(c)
        first = text.split("\n", 1)[0]
        if sender(c) in cfg["allow"] and first in STOP and original(c):
            if report["commands"]:
                report.update(status="cancelled", at_comment=c["id"])
            continue
        if sender(c) in cfg["allow"] and first == team["root"]:
            if target and report.get("prefix") == target.rsplit("-", 1)[0]:
                if report["status"] not in ("complete", "cancelled", "invalid", "hold", "escalated"):
                    report.update(status="superseded", at_comment=c["id"])
                break
            prior = report["status"]
            report = dict(issue=n, repo=cfg["repo"], prefix=f'MC-{n}-{c["id"]}', status="running",
                          commands=[], events=[], flow_id=cfg["flow_id"], repairs=0)
            issue_order(cfg, report, dict(key="plan", agent=team["commander"], role="plan",
                                          goal="按原令拆分任务、边界和验收条件"), c)
            refresh(report)
            if not original(c) or "<!-- rmc" in text:
                report.update(status="invalid", at_comment=c["id"], reason="首令已编辑或含保留标记")
            elif prior not in ("empty", "complete", "cancelled"):
                report.update(status="hold", at_comment=c["id"], reason="旧令未结，确认停工后先撤单再发新令")
            continue
        if (not report["commands"] or report["status"] in ("invalid", "hold", "cancelled")
                or sender(c) not in cfg["members"].values() or MARKER not in text):
            continue
        match = EVENT.search(text)
        if match and match[1].rsplit("-", 1)[0] != report["prefix"]:
            continue
        try:
            if not match or not original(c):
                raise ValueError("记录被编辑或标记不完整")
            event = json.loads(base64.b64decode(match[2], validate=True).decode())
            expected, new = render(cfg, report, event, sender(c))
            if text != expected:
                raise ValueError("团队、口令、前置交付或命令校验失败")
            apply_event(cfg, report, event, c, new)
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            report.update(status="invalid", at_comment=c["id"], reason=str(exc))
    return report


def summary(row, report, status):
    keys = {"command_id", "agent", "key", "result", "evidence", "delivery_url", "branch"}
    deps = [report["commands"][0], *(find(report, cid) for cid in row["parents"])]
    return {**row, "status": status, "root_url": deps[0]["url"],
            "handoffs": [{k: v for k, v in d.items() if k in keys} for d in deps if d is not row]}


def verify(cfg, task, report):
    match = next((r for r in report["commands"] if r["command_id"] == task["command_id"]), {})
    if (report.get("open") and report["status"] == "running" and match.get("status") == "claimed"
            and match.get("agent") == cfg["agent"] and all(task[k] == match.get(k)
                for k in ("nonce", "source", "actor", "id"))):
        return summary(match, report, "current")
    return dict(status="hold", command_id=task["command_id"], reason=report.get("reason", "未确认本次领取或派单已失效"))


def scan(state, gh, now, iso, timeline):
    cfg = state["config"]
    stamp = now()
    endpoint = f'repos/{cfg["repo"]}/issues'
    url = f"https://api.github.com/{endpoint}/"
    since = iso(max(state["from"], state["cursor"] - 120))
    rows = gh(f"{endpoint}/comments?since={since}&sort=updated&direction=asc&per_page=100", pages=True)
    queue = state["queue"]
    for c in rows:
        text = body(c)
        trigger = (sender(c) in cfg["allow"] and text.split("\n", 1)[0] == cfg["team"]["root"])
        if not trigger and not (sender(c) in cfg["members"].values() and MARKER in text):
            continue
        num = (c.get("issue_url") or "").lower().removeprefix(url.lower())
        if not re.fullmatch("[1-9][0-9]*", num) or c["id"] <= state["seen"].get(num, 0):
            continue
        queue[num] = max(queue.get(num, 0), c["id"])
    state.update(cursor=stamp, last=stamp)
    for num, last in sorted(queue.items(), key=lambda pair: pair[1]):
        report = timeline(cfg, int(num))
        del queue[num]
        state["seen"][num] = last
        if not report.get("open") or not report["commands"] or report["commands"][0]["created"] <= iso(state["from"]):
            continue
        if report["status"] in ("hold", "invalid", "escalated"):
            return dict(status="hold", issue=int(num), reason=report.get("reason", "已到返工上限"))
        if report["status"] != "running":
            continue
        for row in report["commands"]:
            if row["agent"] == cfg["agent"] and row["status"] == "ready":
                return summary(row, report, "preview")
    return None


def reconcile(state, timeline):
    pending = state.get("sending")
    if not pending:
        raise ValueError("没有待核实的交接")
    report = timeline(state["config"], pending["issue"], pending["command_id"])
    applied = next((e for e in report.get("events", []) if e["hash"] == pending["hash"]), None)
    if not applied and report["status"] == "cancelled" and pending["op"] == "reassign":
        state["outcome"] = {**state.pop("sending"), "status": "cancelled",
                            "reason": "已核对管理员撤单，本次改派不再生效"}
        return state["outcome"]
    if not applied or report["status"] in ("invalid", "hold"):
        return {"status": "hold", "command_id": pending["command_id"],
                "reason": "未确认交接，核对 trace。不要重复发送"}
    if pending["op"] == "advance":
        state["active"] = None
    state["outcome"] = {**state.pop("sending"), "status": "sent", "delivery": applied["url"]}
    return state["outcome"]


def execute(args, conn, state, gh, now, iso, timeline, save):
    cfg, task, cmd = state["config"], state["active"], args.verb
    agent = cfg["agent"]
    actor = cfg["members"][agent]

    def check_account():
        if gh("user")["id"] != actor:
            raise ValueError("当前 GitHub 账号与团队成员绑定不符")

    def post(n, text):
        # Store the intent before writing. A timeout is not permission to retry.
        save(conn, state)
        gh(f'repos/{cfg["repo"]}/issues/{n}/comments', body=text)

    if cmd == "check":
        if not task:
            return {"status": "idle"}
        check_account()
        return verify(cfg, task, timeline(cfg, task["issue"]))
    if cmd == "reconcile":
        out = reconcile(state, timeline)
        save(conn, state)
        return out
    if cmd == "finish":
        if not task or args.id != task["id"] or args.result != "stopped":
            raise ValueError("并行模式只可在撤单后用原派单评论 ID 记录 stopped")
        report = timeline(cfg, task["issue"], task["command_id"])
        if report.get("open") and report["status"] not in ("cancelled", "superseded", "complete"):
            raise ValueError("原令未撤销，请先核实交接或停止令")
        if state.get("sending", {}).get("op") == "advance":
            state.pop("sending")
        state.update(active=None, outcome=dict(command_id=task["command_id"], result="stopped"))
        save(conn, state)
        return state["outcome"]
    if cmd in ("preview", "poll"):
        if cmd == "poll" and (not state["enabled"] or task or state.get("sending") or
                (state["last"] and now() - state["last"] < cfg["every"] * 60)):
            return None
        selected = scan(state, gh, now, iso, timeline)
        if selected and selected["status"] == "preview":
            check_account()
        if cmd == "preview":
            return selected
        if not selected or selected["status"] != "preview":
            save(conn, state)
            return selected
        n = selected["issue"]
        report = timeline(cfg, n)
        row = find(report, selected["command_id"])
        if (row["agent"] != agent or row["source"] != selected["source"] or row["status"] != "ready"):
            raise ValueError("派单已变更，请重新核对")
        event = dict(op="claim", id=row["command_id"], nonce=secrets.token_hex(16))
        text, _ = render(cfg, report, event, actor)
        state["active"] = dict(row, nonce=event["nonce"])
        post(n, text)
        return verify(cfg, state["active"], timeline(cfg, n))

    if state.get("sending"):
        raise ValueError("上次发送结果未核实，请先 reconcile")
    if not re.fullmatch(r"MC-[1-9][0-9]*-[1-9][0-9]*-[0-9]{2,3}", args.id):
        raise ValueError("命令编号无效")
    n = int(args.id.split("-")[1])
    check_account()
    report = timeline(cfg, n)
    evidence = (args.evidence_file.read_text(encoding="utf-8-sig") if args.evidence_file else args.evidence)
    event = dict(op=cmd, id=args.id, evidence=evidence.replace("\r\n", "\n").strip())
    if cmd == "advance":
        if not task or task["command_id"] != args.id or verify(cfg, task, report)["status"] != "current":
            raise ValueError("编号、领取记录或在途任务不符")
        event["result"] = args.result
        if args.plan:
            event["plan"] = load(args.plan)
        if args.target:
            event["target"] = args.target
    elif cmd == "reassign":
        if agent != cfg["team"]["commander"]:
            raise ValueError("仅指挥者可改派")
        event["to"] = args.to
    else:
        raise ValueError("不支持此命令")
    text, new = render(cfg, report, event, actor)
    if not args.send:
        return dict(status="preview", command_id=args.id, body=text, issued=[t["key"] for t in new])
    state["sending"] = dict(issue=n, op=cmd, command_id=args.id, hash=digest(text))
    post(n, text)
    conn.execute("BEGIN IMMEDIATE")
    fresh = json.loads(conn.execute("SELECT data FROM profile WHERE id=1").fetchone()[0])
    if fresh.get("sending") != state["sending"]:
        raise ValueError("本地状态已变化，先核对 show")
    out = reconcile(fresh, timeline)
    save(conn, fresh)
    return out
