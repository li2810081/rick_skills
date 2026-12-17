"""Versioned, replayable Issue handoffs. GitHub account IDs confer authority.

The checksum binds the visible order to its exact predecessor. It is not a signature.
"""
import hashlib
import json
from pathlib import Path
import re


TEMPLATE = Path(__file__).resolve().parents[1] / "references" / "serial-v2.json"
STOP = {"取消派单", "暂停处理"}
LIMIT = 24


def digest(*items):
    data = json.dumps(items, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def setup(args):
    default = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    legacy = args.workflow == "default" or Path(args.workflow).resolve() == TEMPLATE.with_name("default-workflow.json")
    wf = default if legacy else json.loads(
        Path(args.workflow).read_text(encoding="utf-8-sig"))
    if (not isinstance(wf, dict) or wf.get("start") != "plan" or
            not isinstance(wf.get("steps"), dict) or set(wf["steps"]) != set(default["steps"]) or
            type(wf.get("max_repairs")) is not int or not 0 <= wf["max_repairs"] <= 5):
        raise ValueError("工作流需要标准步骤，修复上限为 0 到 5")
    names, phrases = set(), set()
    for key, step in wf["steps"].items():
        if (not isinstance(step, dict) or step.get("next") != default["steps"][key]["next"]
                or not re.fullmatch(r"[\w.-]{1,64}", step["agent"])
                or not step["phrase"].strip() or step["phrase"].strip() != step["phrase"]
                or not step["phrase"].isprintable() or not step["goal"].isprintable()
                or not step["goal"].strip() or step["phrase"] in phrases | STOP
                or any("<!--" in step[x] for x in ("phrase", "goal"))):
            raise ValueError(f"步骤 {key} 的接收人、口令、目标或流向无效")
        names.add(step["agent"])
        phrases.add(step["phrase"])
    members = {}
    if args.shared_account is not None:
        if args.shared_account < 1:
            raise ValueError("共享账号必须为正整数 ID")
        members = dict.fromkeys(sorted(names), args.shared_account)
    for spec in args.member or []:
        agent, _, uid = spec.partition("=")
        if not re.fullmatch("[1-9][0-9]*", uid) or agent in members:
            raise ValueError("每人只绑定一次，格式为 Agent=数字账号ID")
        members[agent] = int(uid)
    if set(members) != names or args.agent not in members:
        raise ValueError("需要完整团队账号表，成员为 " + ", ".join(sorted(names)))
    own = [s["phrase"] for s in wf["steps"].values() if s["agent"] == args.agent]
    if args.phrase or args.other:
        raise ValueError("流程口令由共享模板统一设置，不能在单个成员上重写")
    args.phrase, args.other = own, sorted(phrases - set(own))
    args.role = args.role or args.agent
    return {"workflow": wf, "members": members, "auto_dispatch": args.auto_dispatch,
            "flow_id": digest(wf, members, sorted(set(args.allow)))}


def body(c):
    return (c.get("body") or "").replace("\r\n", "\n")


def sender(c):
    return (c.get("user") or {}).get("id")


def original(c):
    return bool(c.get("created_at")) and c["created_at"] == c.get("updated_at")


def identity(c):
    return digest(c["id"], sender(c), c["created_at"], body(c))


def link(cfg, issue, cid):
    return f"https://github.com/{cfg['repo']}/issues/{issue}#issuecomment-{cid}"


def order(cfg, n, root, comments, key, c):
    step = cfg["workflow"]["steps"][key]
    return dict(command_id=f"MC-{n}-{root}-{len(comments)+1:02d}", stage=key,
                parent=comments[-1]["command_id"] if comments else None,
                issue=n, id=c["id"], agent=step["agent"], sender=sender(c), phrase=step["phrase"],
                actor=cfg["members"][step["agent"]], created=c["created_at"], goal=step["goal"],
                allowed=sorted(set(step["next"]) | {"blocked"}), url=link(cfg, n, c["id"]),
                source=identity(c), claim=None, result=None)


def seal(cfg, cmd, kind, text, result="-"):
    boundary = digest(cfg["repo"], cfg["flow_id"], cmd["command_id"], cmd["source"],
                      cmd.get("claim_source"), kind, result, text)
    return f"{text}\n\n<!-- rmc2 {kind} {cmd['command_id']} {result} {boundary} -->"


def receipt(cfg, cmd):
    text = f"[{cmd['agent']}][处理中] {cmd['command_id']}\n派单 {cmd['url']}"
    return seal(cfg, cmd, "claim", text)


def handoff(cfg, history, result, evidence):
    cmd = history[-1]
    wf = cfg["workflow"]
    if not cmd["claim"] or result not in cmd["allowed"] or cmd["result"]:
        raise ValueError("未领单、结果不合法或该命令已经结束")
    if not evidence.strip() or len(evidence) > 10000 or "<!--" in evidence:
        raise ValueError("必须提供可公开的交付证据或阻塞原因，上限 10000 字，不能嵌入标记")
    key = "blocked" if result == "blocked" else wf["steps"][cmd["stage"]]["next"][result]
    if key == "fix" and sum(c["stage"] == "fix" for c in history) >= wf["max_repairs"]:
        key = "escalate"
    target = wf["steps"].get(key)
    if target:
        if len(history) >= LIMIT:
            raise ValueError("派单链达到上限，改用 blocked 交人核查")
        number = cmd["command_id"].rsplit("-", 1)[0] + f"-{len(history)+1:02d}"
        title = f"{target['phrase']}\n命令 {number} · 执行 {target['agent']}\n目标 {target['goal']}"
    else:
        number = None
        title = "[验收通过，流程结束]" if key == "complete" else "[工作暂停，需人工处理]"
    text = (f"{title}\n前令 {cmd['command_id']} · {cmd['agent']} · {result}\n"
            f"原令 {history[0]['url']}\n接令 {cmd['claim_url']}\n\n交付依据\n{evidence}")
    return seal(cfg, cmd, "advance", text, result), key, number


def replay(cfg, n, comments, target=None, *, check_prior=True):
    """Rebuild one run from original GitHub comments, never from caller-supplied state."""
    n = int(n)
    wf = cfg["workflow"]
    first = wf["steps"][wf["start"]]["phrase"]
    root_id = None
    if target:
        match = re.fullmatch(fr"MC-{n}-([1-9][0-9]*)-[0-9]{{2}}", target)
        if not match:
            raise ValueError("命令编号与 Issue 不符")
        root_id = int(match[1])
    path = f"https://api.github.com/repos/{cfg['repo']}/issues/{n}"
    stream = sorted((c for c in comments if (c.get("issue_url") or "").lower() == path.lower()),
                    key=lambda x: x["id"])
    roots = [c for c in stream if sender(c) in cfg["allow"] and body(c).split("\n", 1)[0] == first
             and (not root_id or c["id"] == root_id)]
    report = {"issue": n, "repo": cfg["repo"], "status": "empty", "commands": [],
              "flow_id": cfg["flow_id"]}
    if not roots:
        if root_id:
            raise ValueError("找不到授权原令")
        return report
    root = roots[-1]
    history = report["commands"]
    current = order(cfg, n, root["id"], history, wf["start"], root)
    history.append(current)
    report["status"] = "waiting"

    def invalid(c, reason):
        report.update(status="invalid", reason=reason, at_comment=c["id"])
        return report

    if not original(root) or "<!-- rmc2" in body(root):
        return invalid(root, "原令已编辑或带有保留标记")
    # A second root must not silently reassign a developer's outstanding write.
    # Evaluate each older segment only up to the next root. A late receipt from
    # that segment does not count as a timely claim.
    if check_prior:
        segments = []
        for c in stream:
            if c["id"] >= root["id"]:
                break
            line = body(c).split("\n", 1)[0]
            if sender(c) in cfg["allow"] and original(c) and line in STOP:
                segments.clear()
            elif sender(c) in cfg["allow"] and line == first:
                segments.append([c])
            elif segments:
                segments[-1].append(c)
        for segment in segments:
            prior = replay(cfg, n, segment, check_prior=False)
            if prior["status"] in ("claimed", "invalid"):
                report.update(status="hold", reason="旧令在途或记录异常。先确认已停工，再取消派单并新发首令",
                              prior=prior["commands"][-1]["command_id"])
                return report
    for c in stream:
        if c["id"] <= root["id"]:
            continue
        text = body(c)
        phrase = text.split("\n", 1)[0]
        if sender(c) in cfg["allow"] and phrase in STOP | {first}:
            report.update(status="superseded" if phrase == first else "cancelled",
                          at_comment=c["id"])
            break
        if "<!-- rmc2" not in text or sender(c) not in cfg["members"].values():
            continue
        ref = re.search(r"<!-- rmc2 (?:claim|advance) MC-(\d+)-(\d+)-\d{2} ", text)
        if ref and int(ref[1]) == n and int(ref[2]) < root["id"]:
            continue
        if not original(c) or sender(c) != current["actor"]:
            return invalid(c, "记录被编辑或发令人与当前执行账号不符")
        if not current["claim"]:
            if text != receipt(cfg, current):
                return invalid(c, "接令编号、口令或校验值不符")
            current.update(claim=c["id"], claim_source=identity(c), claim_url=link(cfg,n,c["id"]))
            report["status"] = "claimed"
            continue
        marker = re.search(r"\n\n<!-- rmc2 advance ([^ ]+) ([a-z]+) [0-9a-f]{64} -->\Z", text)
        if not marker or marker[1] != current["command_id"]:
            return invalid(c, "交接标记错误或重复领取")
        evidence = text[:marker.start()].partition("\n\n交付依据\n")[2]
        try:
            expected, key, _ = handoff(cfg, history, marker[2], evidence)
        except ValueError as e:
            return invalid(c, str(e))
        if text != expected:
            return invalid(c, "命令、前令、执行人、证据或校验值不符")
        current.update(result=marker[2], evidence=evidence, delivery=c["id"],
                       delivery_url=link(cfg,n,c["id"]), finished=c["created_at"])
        if key not in wf["steps"]:
            report["status"] = key
            break
        current = order(cfg, n, root["id"], history, key, c)
        history.append(current)
        report["status"] = "waiting"
    if target and not any(c["command_id"] == target for c in history):
        raise ValueError("没有找到此命令编号")
    return report
