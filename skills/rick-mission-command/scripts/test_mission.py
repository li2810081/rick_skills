"""Offline acceptance tests. Run python -B -X utf8 scripts/test_mission.py."""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SOURCE = HERE / "mission.py"
BASE = "repos/acme/demo/issues"
ORDER = "ZCode 处理这个"
INIT = ["init", "--repo", "acme/demo", "--agent", "ZCode", "--role", "开发",
        "--allow", "77", "--phrase", ORDER, "--other", "Q 接管", "--every", "1"]


def load():
    spec = importlib.util.spec_from_file_location("mission_under_test", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class InboxTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.database = str(Path(tmp.name) / "local.sqlite")
        self.clock = 1_900_000_000
        self.messages = []
        self.posts = []
        self.requests = []
        self.issues = {4: {"number": 4, "state": "open"},
                       5: {"number": 5, "state": "open"}}
        self.actor = 9
        self.timeout_after_write = False
        self.timeout_before_write = False
        for name in ("subprocess.run", "socket.create_connection", "socket.socket.connect"):
            patch = mock.patch(name, side_effect=AssertionError("External calls prohibited"))
            patch.start()
            self.addCleanup(patch.stop)
        self.restart()
        self.assertFalse(self.invoke(*INIT)["enabled"])
        self.clock += 10

    def restart(self):
        self.mod = load()
        self.mod.gh = self.github
        self.mod.now = lambda: self.clock

    def add(self, cid=101, body=ORDER, sender=77, issue=4, edited=False, offset=0):
        created = self.clock + offset
        record = dict(id=cid, user={"id": sender}, created_at=stamp(created),
                      updated_at=stamp(created + int(edited)), body=body,
                      issue_url=f"https://api.github.com/{BASE}/{issue}")
        self.messages.append(record)
        return record

    def github(self, path, *, pages=False, body=None):
        self.requests.append(path)
        url = urlsplit(path)
        if path == "user":
            return {"id": self.actor}
        if url.path == BASE + "/comments":
            self.assertTrue(pages)
            self.assertIsNone(body)
            since = parse_qs(url.query)["since"][0]
            return [m for m in self.messages if m["updated_at"] > since]
        for n, issue in self.issues.items():
            if url.path == f"{BASE}/{n}":
                return issue.copy()
            if url.path != f"{BASE}/{n}/comments":
                continue
            if body is None:
                self.assertTrue(pages)
                return [m for m in self.messages if m["issue_url"].endswith("/" + str(n))]
            self.assertIsInstance(body, str)
            self.posts.append((n, body))
            if self.timeout_before_write:
                raise RuntimeError("simulated interruption before write")
            record = self.add(max(m["id"] for m in self.messages) + 1, body, self.actor, n)
            if self.timeout_after_write:
                raise RuntimeError("simulated interruption after write")
            return record
        self.fail(f"Unexpected endpoint {path!r}")

    def invoke(self, *args, error=False):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.mod.main(["-p", self.database, *args])
        if error:
            self.assertNotEqual(rc, 0, out.getvalue())
            self.assertTrue(err.getvalue().strip())
            return
        self.assertEqual(rc, 0, err.getvalue())
        if out.getvalue() == "PASS\n":
            return "PASS"
        data = json.loads(out.getvalue())
        self.assertIsInstance(data, dict)
        return data

    def finish(self, cid=101, result="done", error=False):
        return self.invoke("finish", "--id", str(cid), "--result", result, error=error)

    def test_paused_preview_and_restart(self):
        self.add(body=ORDER + "\r\n只修改文档")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(self.requests, [])
        self.assertEqual(self.invoke("preview")["id"], 101)
        self.assertEqual(self.invoke("preview")["id"], 101)
        self.assertEqual(self.posts, [])
        self.assertIsNone(self.invoke("show")["active"])
        self.invoke("start")
        result = self.invoke("poll")
        self.assertEqual(result["instruction"], ORDER + "\r\n只修改文档")
        self.assertEqual(result["url"], "https://github.com/acme/demo/issues/4#issuecomment-101")
        self.assertIn("<!-- rmc:claim:101 -->", self.posts[0][1])
        self.restart()
        self.assertEqual(self.invoke("check")["status"], "current")
        self.clock += 180
        self.assertEqual(self.invoke("poll"), "PASS")
        self.finish(999, error=True)
        self.assertEqual(self.finish()["outcome"]["result"], "done")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.posts), 1)

    def test_idle_throttle_pause_and_resume(self):
        self.invoke("start")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.add(offset=1)
        before = len(self.requests)
        self.clock += 59
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.requests), before)
        self.invoke("pause")
        self.restart()
        self.clock += 2
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.requests), before)
        self.invoke("start")
        self.assertEqual(self.invoke("poll")["id"], 101)

    def test_filters_and_exact_first_line(self):
        self.invoke("start")
        self.add(90, offset=-11)
        self.add(91, sender=1)
        self.add(92, edited=True)
        self.add(93, "转述\n" + ORDER)
        self.add(94, ORDER + " 请开始")
        self.add(95, "> " + ORDER)
        self.add(96, "/agent run")
        self.add(97)["issue_url"] = "https://api.github.com/repos/other/demo/issues/4"
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)

    def test_pr_and_closed_issue(self):
        self.invoke("start")
        self.issues[4]["pull_request"] = {"url": "https://api.github.com/repos/acme/demo/pulls/4"}
        self.issues[5]["state"] = "closed"
        self.add()
        self.add(102, issue=5)
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)

    def test_cancel_or_transfer_before_claim(self):
        self.invoke("start")
        self.add()
        self.add(102, "取消派单")
        self.add(103, issue=5)
        self.add(104, "Q 接管", issue=5)
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)

    def test_unauthorized_stop_and_forged_receipt_ignored(self):
        self.invoke("start")
        self.add()
        self.add(102, "暂停处理", sender=33)
        self.add(103, "<!-- rmc:claim:101 -->", sender=33)
        self.assertEqual(self.invoke("poll")["id"], 101)
        self.assertEqual(len(self.posts), 1)

    def test_valid_existing_receipt(self):
        self.invoke("start")
        self.add()
        self.add(102, "收到\n\n<!-- rmc:claim:101 -->", sender=9)
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)

    def test_cancel_after_claim_and_second_dispatch(self):
        self.invoke("start")
        self.add()
        self.assertEqual(self.invoke("poll")["id"], 101)
        self.add(103, "取消派单")
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.finish(error=True)
        self.finish(result="stopped")
        self.clock += 60
        self.add(104, ORDER + "\n新要求")
        self.assertEqual(self.invoke("poll")["id"], 104)
        self.finish(104)
        self.restart()
        self.clock += 60
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.posts), 2)

    def test_edit_or_identity_change_after_claim(self):
        self.invoke("start")
        c = self.add()
        self.assertEqual(self.invoke("poll")["id"], 101)
        self.actor = 10
        self.invoke("check", error=True)
        self.actor = 9
        c["updated_at"] = stamp(self.clock + 1)
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.finish(error=True)

    def test_backlog_survives_past_overlap_window(self):
        self.invoke("start")
        self.add()
        self.add(102, issue=5)
        self.assertEqual(self.invoke("poll")["id"], 101)
        self.finish()
        self.restart()
        self.clock += 240
        self.assertEqual(self.invoke("poll")["id"], 102)
        self.assertEqual([n for n, _ in self.posts], [4, 5])

    def test_acknowledgement_interrupted_after_write(self):
        self.invoke("start")
        self.add()
        self.timeout_after_write = True
        self.invoke("poll", error=True)
        self.restart()
        self.clock += 180
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(self.invoke("check")["status"], "current")
        self.assertEqual(len(self.posts), 1)

    def test_acknowledgement_interrupted_before_write(self):
        self.invoke("start")
        self.add()
        self.timeout_before_write = True
        self.invoke("poll", error=True)
        self.restart()
        self.clock += 180
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.finish(error=True)
        self.assertEqual(len(self.posts), 1)

    def test_custom_phrase_interval_change_and_native_prompt(self):
        self.invoke("update", "--phrase", "测一测 [v2].*", "--every", "7")
        draft = self.invoke("schedule")
        self.assertEqual(draft["interval_minutes"], 7)
        self.assertFalse(draft["created_by_this_command"])
        self.assertIn("ZCode", draft["name"])
        self.invoke("start")
        self.clock += 1
        self.add()
        self.add(102, "测一测 v2")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.add(103, "测一测 [v2].*", offset=1)
        self.clock += 419
        self.assertEqual(self.invoke("poll"), "PASS")
        self.clock += 1
        self.assertEqual(self.invoke("poll")["id"], 103)
        self.invoke("update", "--every", "1", error=True)
        self.finish(103)
        self.invoke("pause")
        self.invoke("update", "--every", "1")
        self.assertEqual(self.invoke("schedule")["interval_minutes"], 1)

    def test_independent_custom_agents(self):
        self.invoke("start")
        original = self.database
        self.database += ".second"
        self.invoke("init", "--repo", "acme/demo", "--agent", "Delta_8", "--role", "复核",
                    "--allow", "77", "--phrase", "Q 接管", "--other", ORDER, "--every", "2")
        self.invoke("start")
        self.clock += 1
        self.add()
        self.add(102, "Q 接管", issue=5)
        self.assertEqual(self.invoke("poll")["issue"], 5)
        self.database = original
        self.assertEqual(self.invoke("poll")["issue"], 4)
        self.assertEqual(len(self.posts), 2)

    def test_bad_config_and_reinit_denied(self):
        for params in (["--every", "0"], ["--phrase", "取消派单"],
                       ["--phrase", "first\nsecond"], ["--allow", "-1"]):
            self.invoke("update", *params, error=True)
        self.invoke(*INIT, error=True)
        self.assertEqual(self.invoke("show")["config"]["phrase"], [ORDER])

    def test_network_failure_does_not_advance_cursor(self):
        self.invoke("start")
        self.clock += 360
        self.add()
        before = self.invoke("show")
        self.mod.gh = mock.Mock(side_effect=RuntimeError("offline"))
        self.invoke("poll", error=True)
        self.assertEqual(self.invoke("show"), before)
        self.restart()
        self.clock += 600
        self.assertEqual(self.invoke("poll")["id"], 101)


if __name__ == "__main__":
    unittest.main(verbosity=2)
