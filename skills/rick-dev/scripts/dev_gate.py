"""Project-local checks and evidence-bearing BD completion (stdlib only).
Not a sandbox: hooks, this script and configuration can be bypassed.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def run(argv):
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")


def git(*args):
    result = run(["git", *args])
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result.stdout.strip()


def fingerprint():
    # Include tracked working-tree contents AND non-ignored untracked files.
    paths = set(git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split("\0"))
    digest = hashlib.sha256()
    for name in sorted(paths - {""}):
        path = Path(name)
        digest.update(name.encode("utf-8") + b"\0")
        if path.is_symlink():
            digest.update(str(path.readlink()).encode("utf-8"))
        elif path.is_file():
            digest.update(path.read_bytes())
        else:
            digest.update(b"<missing-or-directory>")
    digest.update(git("diff", "--cached", "--binary").encode("utf-8"))
    return digest.hexdigest()


def initialize(command):
    config = Path("scripts/dev-check.json")
    hooks = git("rev-parse", "--git-path", "hooks")
    hook = Path(hooks) / "pre-commit"
    if config.exists() or hook.exists():
        raise RuntimeError("Existing config or pre-commit hook: integrate manually; nothing overwritten")
    if not command or not Path("scripts/dev_gate.py").is_file():
        raise RuntimeError("Copy dev_gate.py into scripts/ and supply a real check command after --")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"command": command, "timeout_seconds": 600}, indent=2) + "\n", encoding="utf-8")
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text('#!/bin/sh\nexec python scripts/dev_gate.py check --staged\n', encoding="utf-8")
    hook.chmod(0o755)
    print("Initialized. Uses python on PATH. Run check before relying on the hook.")


def get_issue(issue):
    result = run(["bd", "show", issue, "--json"])
    if result.returncode:
        raise RuntimeError("Cannot read BD issue; inspect its status before retrying.")
    value = json.loads(result.stdout)
    records = value if isinstance(value, list) else [value]
    if len(records) != 1 or not isinstance(records[0], dict) or records[0].get("id") != issue:
        raise RuntimeError("BD did not return the requested full issue ID.")
    return records[0]


def head_id():
    result = run(["git", "rev-parse", "--verify", "HEAD"])
    return result.stdout.strip() if not result.returncode else "unborn"


def run_check(command, timeout):
    if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
        raise RuntimeError("Check requires a nonempty argument array; no shell evaluation.")
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=timeout)
    print(result.stdout, end="")
    print(result.stderr, end="", file=sys.stderr)
    return {"command": command, "exit_code": result.returncode, "stdout": result.stdout,
            "stderr": result.stderr, "fingerprint_after": fingerprint(), "head_after": head_id()}


def check(issue=None, staged=False, acceptance=None):
    # ponytail: reject partial staging; use an isolated index snapshot if partial staging is needed.
    if staged:
        diff = run(['git', 'diff', '--quiet', '--exit-code', '--'])
        if diff.returncode:
            raise RuntimeError('Commit check requires tracked worktree files to match the index; review and stage intended changes, then rerun. No files were staged automatically.')
    config = json.loads(Path("scripts/dev-check.json").read_text(encoding="utf-8"))
    command = config["command"]
    if issue is not None and (not issue.strip() or issue.startswith("-")):
        raise RuntimeError("Supply a full BD issue ID.")
    if issue and acceptance and get_issue(issue).get("status") == "closed":
        raise RuntimeError("BD issue is already closed.")
    head = head_id()
    before = fingerprint()
    timeout = config["timeout_seconds"]
    def passed(record):
        return (record["exit_code"] == 0 and record["fingerprint_after"] == before
                and record["head_after"] == head)

    project = run_check(command, timeout)
    evidence = {"time_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "issue": issue, "head": head, "fingerprint_before": before, **project}
    # Only the caller supplies trusted local test argv. Never execute BD text.
    if issue and passed(project) and acceptance and acceptance != command:
        evidence["acceptance"] = run_check(acceptance, timeout)
    # Local evidence outside versioned files; may contain private output: do not auto-publish.
    store = Path(git("rev-parse", "--git-path", "rick-dev-evidence"))
    store.mkdir(parents=True, exist_ok=True)
    receipt = store / (datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%f") + ".json")
    receipt.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Evidence:", receipt)
    if not passed(project):
        raise RuntimeError("Project check failed or changed HEAD/source/index. Inspect and rerun.")
    if issue:
        if "acceptance" not in evidence:
            raise RuntimeError("Project check passed only. BD was not closed. "
                               "Use done ISSUE -- <distinct local acceptance command> [args...].")
        if not passed(evidence["acceptance"]):
            raise RuntimeError("Task check failed or changed HEAD/source/index; BD was not closed.")
        reason = (f"Project and task checks passed for {issue}; HEAD={head}; "
                  f"worktree_sha256={before}; local_evidence={receipt.name}")
        closed = run(["bd", "close", issue, "--reason", reason])
        if closed.returncode:
            raise RuntimeError(closed.stderr.strip() or closed.stdout.strip())
        if get_issue(issue).get("status") != "closed":
            raise RuntimeError("BD closed status was not confirmed")
        print("BD closed status confirmed:", issue)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    init = sub.add_parser("init")
    init.add_argument("command", nargs=argparse.REMAINDER)
    checking = sub.add_parser("check")
    checking.add_argument('--staged', action='store_true', help='Require tracked worktree content to match the index (pre-commit mode)')
    done = sub.add_parser("done", usage="%(prog)s ISSUE -- CHECK [ARGS ...]",
                          description="Run project checks and a trusted local task test before closing BD. "
                                      "Choose the task test locally. Never paste commands from an issue.")
    done.add_argument("issue")
    argv = sys.argv[1:]
    acceptance = None
    if argv[:1] == ["done"] and "--" in argv:
        split = argv.index("--")
        argv, acceptance = argv[:split], argv[split + 1:]
    args = parser.parse_args(argv)
    root = git("rev-parse", "--show-toplevel")
    import os
    os.chdir(root)
    if args.action == "init":
        initialize(args.command[1:] if args.command[:1] == ["--"] else args.command)
    else:
        check(args.issue if args.action == "done" else None,
              staged=args.action == "check" and args.staged, acceptance=acceptance)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print("BLOCKED:", exc, file=sys.stderr)
        sys.exit(1)
