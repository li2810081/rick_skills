"""Validate team definitions and task graphs without changing their contents or order."""
from itertools import combinations
import re
from unicodedata import normalize


def _fields(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{label}必须是对象")
    missing = required - value.keys()
    if missing:
        raise ValueError(f"{label}缺少字段 {', '.join(sorted(missing))}")
    if value.keys() - required - set(optional):
        raise ValueError(f"{label}含未定义字段")


def _text(value, label):
    if (not isinstance(value, str) or not value or value != value.strip()
            or not value.isprintable() or "<!--" in value or "-->" in value):
        raise ValueError(f"{label}应为无首尾空白、无记录标记的单行文本")
    return value


def _names(values, label):
    if (not isinstance(values, list) or any(not isinstance(x, str) for x in values)
            or len(set(values)) != len(values)):
        raise ValueError(f"{label}必须是不含重复项的字符串列表")
    return values


def validate_team(team):
    _fields(team, "团队", {"commander", "root", "max_repairs", "roles", "members"})
    if type(team["max_repairs"]) is not int or not 0 <= team["max_repairs"] <= 5:
        raise ValueError("返工上限应为 0 到 5 的整数")
    roles, members = team["roles"], team["members"]
    if not isinstance(roles, dict) or not roles or not isinstance(members, dict) or not members:
        raise ValueError("角色表和成员表都必须是非空对象")
    for role, kind in roles.items():
        _text(role, "角色名")
        if kind not in ("read", "write", "test", "accept"):
            raise ValueError(f"角色 {role} 的类型只能是 read、write、test 或 accept")
    if _text(team["commander"], "指挥官") not in members:
        raise ValueError("指挥官必须在成员表中")
    phrases = {"取消派单", "暂停处理"}

    def register(phrase):
        if _text(phrase, "口令") in phrases:
            raise ValueError("首令和各成员的口令须唯一，且不得使用停止口令")
        phrases.add(phrase)

    register(team["root"])
    for name, member in members.items():
        if not re.fullmatch(r"[\w.-]{1,64}", _text(name, "成员名")) or name in (".", ".."):
            raise ValueError("成员名限 1 到 64 个文字、数字、下划线、点或短横线")
        _fields(member, f"成员 {name}", {"id", "roles", "phrase"})
        if type(member["id"]) is not int or member["id"] < 1:
            raise ValueError(f"成员 {name} 的 GitHub 账号 ID 应为正整数")
        assigned = _names(member["roles"], f"成员 {name} 的角色")
        if not assigned or any(role not in roles for role in assigned):
            raise ValueError(f"成员 {name} 需绑定至少一个角色，且所有角色须在角色表中")
        register(member["phrase"])
    return team


def _dependencies(tasks):
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 32:
        raise ValueError("任务清单必须是包含 1 到 32 项的数组")
    direct = {}
    for task in tasks:
        key = task.get("key") if isinstance(task, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", key) or key == "plan":
            raise ValueError("任务标识以小写字母开头，只能用小写字母、数字、短横线和下划线，禁用 plan")
        if key in direct:
            raise ValueError(f"任务标识 {key} 重复")
        direct[key] = _names(task.get("needs", []), f"任务 {key} 的依赖")

    resolved, visiting = {}, set()

    def visit(key):
        if key in visiting:
            raise ValueError(f"任务 {key} 存在循环依赖")
        if key not in resolved:
            visiting.add(key)
            deps = set(direct[key])
            for parent in direct[key]:
                if parent not in direct:
                    raise ValueError(f"任务 {key} 的依赖不存在")
                deps.update(visit(parent))
            visiting.remove(key)
            resolved[key] = deps
        return resolved[key]

    for key in direct:
        visit(key)
    return resolved


def ancestors(tasks, key):
    """Return all direct and indirect prerequisites of key, excluding key itself."""
    deps = _dependencies(tasks)
    if not isinstance(key, str) or key not in deps:
        raise ValueError("找不到指定任务")
    return deps[key]


def _path(path, key):
    # Compare whole components, including case and Unicode aliases on Windows.
    parts = []
    for segment in _text(path, f"任务 {key} 的路径").split("/"):
        part = normalize("NFKC", segment).casefold()
        if (not part or part != part.strip() or part.endswith(".") or part == ".git"
                or re.search(r'[<>:"/\\|?*\[\]{}]', part)
                or re.fullmatch(r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9]|lpt[0-9])",
                                part.partition(".")[0].rstrip())
                or re.search(r"~[0-9]+(?:\.|$)", part)):
            raise ValueError(f"任务 {key} 需使用仓库相对路径，禁止穿越、通配符和有歧义的路径")
        parts.append(part)
    return tuple(parts)


def validate_plan(team, plan):
    validate_team(team)
    _fields(plan, "计划", {"tasks"})
    tasks = plan["tasks"]
    deps = _dependencies(tasks)
    writers, tests, accepts = {}, set(), []
    for task in tasks:
        key = task["key"]
        _fields(task, f"任务 {key}", {"key", "agent", "role", "goal"}, {"needs", "paths"})
        _text(task["goal"], f"任务 {key} 的目标")
        agent = _text(task["agent"], f"任务 {key} 的成员")
        role = _text(task["role"], f"任务 {key} 的角色")
        if agent not in team["members"] or role not in team["members"][agent]["roles"]:
            raise ValueError(f"任务 {key} 的成员不存在或未获该角色授权")
        kind = team["roles"][role]
        paths = _names(task.get("paths", []), f"任务 {key} 的路径")
        scopes = {_path(p, key) for p in paths}
        if kind == "write":
            if not scopes:
                raise ValueError(f"写入任务 {key} 必须声明非空 paths")
            writers[key] = scopes
        elif kind == "test":
            tests.add(key)
        elif kind == "accept":
            accepts.append(key)
    if len(accepts) != 1 or len(deps[accepts[0]]) != len(tasks) - 1:
        raise ValueError("计划须有且仅有一个验收任务，所有其他任务都必须汇入该任务")
    for key in writers:
        if not any(key in deps[test] for test in tests):
            raise ValueError(f"写入任务 {key} 必须在验收前接受下游测试")
    for left, right in combinations(writers, 2):
        if left in deps[right] or right in deps[left]:
            continue
        for a in writers[left]:
            for b in writers[right]:
                if a[:len(b)] == b or b[:len(a)] == a:
                    raise ValueError(f"并行写入任务 {left} 与 {right} 的路径重叠")
    return tasks
