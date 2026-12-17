"""Offline handoff acceptance tests. Run python -B -X utf8 scripts/test_workflow.py."""
import contextlib
import io
from pathlib import Path
import unittest

import test_mission


TEAM = {"Codex": 9, "WorkBuddy": 10, "ZCode": 11, "Hermes": 12}
ORDER = "Codex 处理这个"


def command(step):
    return f"MC-4-101-{step:02d}"


class WorkflowTest(unittest.TestCase):
    # Share only the offline fixture, not the inbox's test cases.
    github = test_mission.InboxTest.github
    invoke = test_mission.InboxTest.invoke
    restart = test_mission.InboxTest.restart
    add = test_mission.InboxTest.add

    def setUp(self):
        test_mission.InboxTest.setUp(self)
        root = Path(self.database).parent
        self.profiles = {name: str(root / f"{name}.sqlite") for name in TEAM}
        members = [part for name, uid in TEAM.items() for part in ("--member", f"{name}={uid}")]
        for name in TEAM:
            self.database = self.profiles[name]
            self.actor = TEAM[name]
            self.invoke("init", "--repo", "acme/demo", "--agent", name, "--allow", "77",
                        "--every", "1", "--workflow", "default", *members)
            self.invoke("start")
        self.clock += 10
        self.add(101, ORDER)
        self.last_order = 101

    def switch(self, agent):
        self.database = self.profiles[agent]
        self.actor = TEAM[agent]
        self.clock += 61
        self.restart()

    def claim(self, agent, step):
        self.switch(agent)
        task = self.invoke("poll")
        self.assertIsInstance(task, dict, (agent, step, task))
        self.assertEqual(task["status"], "current")
        self.assertEqual(task["id"], self.last_order)
        self.assertEqual(task["command_id"], command(step))
        self.assertIn(command(step), self.posts[-1][1])
        before = len(self.posts)
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.posts), before)

    @staticmethod
    def advance_args(step, result):
        return ["advance", "--id", command(step), "--result", result,
                "--evidence", f"验收记录 https://example.org/test/{step}"]

    def advance(self, step, result, *, final=False):
        args = self.advance_args(step, result)
        before = len(self.posts)
        self.assertEqual(self.invoke(*args)["status"], "preview")
        self.assertEqual(len(self.posts), before)
        self.assertEqual(self.invoke("check")["command_id"], command(step))
        sent = self.invoke(*args, "--send")
        self.assertEqual(sent["status"], "sent")
        self.assertEqual(sent["next"], None if final else command(step + 1))
        self.assertEqual(len(self.posts), before + 1)
        self.assertEqual(self.posts[-1][0], 4)
        self.assertIsNone(self.invoke("show")["active"])
        self.last_order = self.messages[-1]["id"]

    def follow(self, route):
        for step, (agent, result) in enumerate(route, start=1):
            self.claim(agent, step)
            self.advance(step, result, final=step == len(route))
        report = self.invoke("trace", "--issue", "4")
        self.assertEqual(report["status"], "blocked" if route[-1][1] == "blocked" else "complete")
        records = report["commands"]
        self.assertEqual([(r["command_id"], r["agent"], r["result"]) for r in records],
                         [(command(i), a, r) for i, (a, r) in enumerate(route, start=1)])
        for i, record in enumerate(records, start=1):
            self.assertEqual(record["actor"], TEAM[record["agent"]])
            self.assertEqual(record["parent"], command(i - 1) if i > 1 else None)
            self.assertIn(f"https://example.org/test/{i}", record["evidence"])
        before = len(self.posts)
        for name in TEAM:
            self.switch(name)
            self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.posts), before)

    def test_research_then_develop_test_accept(self):
        self.follow([("Codex", "research"), ("WorkBuddy", "done"), ("Codex", "ready"),
                     ("ZCode", "done"), ("Hermes", "passed"), ("Codex", "accepted")])
        self.switch("Codex")
        self.assert_no_duplicate(6, "accepted")
        self.assertEqual(self.invoke("trace", "--issue", "4")["status"], "complete")

    def test_skip_research_then_fix_and_pass(self):
        self.follow([("Codex", "ready"), ("ZCode", "done"), ("Hermes", "failed"),
                     ("ZCode", "done"), ("Hermes", "passed"), ("Codex", "accepted")])

    def test_two_repairs_then_stop(self):
        self.follow([("Codex", "ready"), ("ZCode", "done"), ("Hermes", "failed"),
                     ("ZCode", "done"), ("Hermes", "failed"), ("ZCode", "done"),
                     ("Hermes", "failed"), ("Codex", "blocked")])

    def test_rejection_reopens_development_then_retest(self):
        self.follow([("Codex", "ready"), ("ZCode", "done"), ("Hermes", "passed"),
                     ("Codex", "rejected"), ("ZCode", "done"), ("Hermes", "passed"),
                     ("Codex", "accepted")])

    def test_early_block_stops_dispatch(self):
        self.follow([("Codex", "research"), ("WorkBuddy", "blocked")])

    def test_other_agent_cannot_claim_first_or_second_order(self):
        for name in ("WorkBuddy", "ZCode", "Hermes"):
            self.switch(name)
            self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)
        self.claim("Codex", 1)
        self.advance(1, "research")
        for name in ("Codex", "ZCode", "Hermes"):
            self.switch(name)
            self.assertEqual(self.invoke("poll"), "PASS")
        self.claim("WorkBuddy", 2)

    def test_wrong_number_wrong_actor_and_invalid_transition(self):
        self.claim("Codex", 1)
        before = len(self.posts)
        self.invoke(*self.advance_args(2, "ready"), "--send", error=True)
        self.invoke(*self.advance_args(1, "accepted"), "--send", error=True)
        self.actor = TEAM["Hermes"]
        self.invoke(*self.advance_args(1, "ready"), "--send", error=True)
        self.assertEqual(len(self.posts), before)
        self.actor = TEAM["Codex"]
        self.advance(1, "ready")

    def assert_no_duplicate(self, step, result):
        before = len(self.posts)
        self.restart()
        # Rejecting the duplicate or returning a cached result are both acceptable.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.mod.main(["-p", self.database, *self.advance_args(step, result), "--send"])
        self.assertEqual(len(self.posts), before)

    def test_duplicate_send_after_restart_does_not_post_again(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        self.assert_no_duplicate(1, "research")
        self.claim("WorkBuddy", 2)

    def test_trace_exact_command_phrase_actor_and_original_run(self):
        self.claim("Codex", 1)
        self.advance(1, "ready")
        self.claim("ZCode", 2)
        args = ("trace", "--id", command(2))
        trace = self.invoke(*args, "--expect", "ZCode 处理这个", "--agent", "ZCode")
        self.assertTrue(trace["matched"] and trace["verified"])
        self.assertEqual(trace["commands"][1]["parent"], command(1))
        self.invoke(*args, "--agent", "Hermes", error=True)
        self.invoke(*args, "--expect", "ZCode 修复这个", error=True)
        self.invoke(*args, "--issue", "5", error=True)
        self.invoke("trace", "--id", command(9), error=True)
        self.add(108, "取消派单")
        self.add(109, ORDER)
        self.assertEqual(self.invoke(*args)["status"], "cancelled")
        self.assertEqual(self.invoke("trace", "--issue", "4")["commands"][0]["id"], 109)

    def test_late_receipt_for_old_chain_does_not_poison_new_order(self):
        self.claim("Codex", 1)
        self.messages[-1]["id"] = 103
        self.add(102, ORDER)
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.invoke("finish", "--id", "101", "--result", "stopped")
        self.clock += 61
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-102-01")

    def test_outstanding_write_requires_explicit_stop_before_new_root(self):
        self.claim("Codex", 1)
        self.advance(1, "ready")
        self.claim("ZCode", 2)
        self.add(105, ORDER)
        self.switch("Codex")
        self.assertEqual(self.invoke("poll")["status"], "hold")
        self.assertFalse(self.invoke("trace", "--issue", "4")["verified"])
        self.add(106, "取消派单")
        self.add(107, ORDER)
        self.clock += 61
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-107-01")

    def test_repo_case_and_exact_receiving_phrase(self):
        self.messages[0]["issue_url"] = "https://api.github.com/repos/ACME/Demo/issues/4"
        base = self.github
        def mixed(path, **kw):
            if path == "repos/acme/demo/issues/4/comments?per_page=100":
                return self.messages
            return base(path, **kw)
        self.database = self.profiles["Codex"]
        self.actor = TEAM["Codex"]
        self.mod.gh = mixed
        self.assertEqual(self.invoke("poll")["status"], "current")
        self.assertTrue(self.invoke("trace", "--issue", "4")["verified"])

    def test_same_account_and_custom_team(self):
        import json
        wf = json.loads(self.mod.flow.TEMPLATE.read_text(encoding="utf-8"))
        wf["steps"]["plan"]["phrase"] = "排程 [09]"
        for step in wf["steps"].values():
            if step["agent"] == "ZCode":
                step["agent"] = "雪豹"
        root = Path(self.database).parent
        file = root / "flow.json"
        file.write_text(json.dumps(wf), encoding="utf-8")
        for agent in ("Codex", "雪豹"):
            self.database = str(root / f"{agent}-shared.db")
            self.invoke("init", "--repo", "Acme/Demo", "--agent", agent, "--every", "2",
                        "--allow", "77", "--workflow", str(file), "--auto-dispatch",
                        "--shared-account", "77")
            self.invoke("start")
            self.assertIn("--send", self.invoke("schedule")["prompt"])
        self.clock += 5
        self.add(201, "排程 09")
        self.add(202, "排程 [09]")
        self.actor = 77
        self.database = str(root / "Codex-shared.db")
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-202-01")
        self.invoke("advance", "--id", "MC-4-202-01", "--result", "ready",
                    "--evidence", "目标已就绪", "--send")
        self.database = str(root / "雪豹-shared.db")
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-202-02")

    def test_reconcile_sent_when_reply_was_lost(self):
        self.claim("Codex", 1)
        self.timeout_after_write = True
        self.invoke(*self.advance_args(1, "research"), "--send", error=True)
        self.timeout_after_write = False
        self.last_order = self.messages[-1]["id"]
        before = len(self.posts)
        self.restart()
        status = self.invoke("reconcile")
        self.assertEqual(status["status"], "sent")
        self.assertEqual(status["next"], command(2))
        self.assertEqual(len(self.posts), before)
        self.assertIsNone(self.invoke("show")["active"])
        self.assert_no_duplicate(1, "research")
        self.claim("WorkBuddy", 2)

    def test_reconcile_hold_when_write_never_reached_github(self):
        self.claim("Codex", 1)
        self.timeout_before_write = True
        self.invoke(*self.advance_args(1, "research"), "--send", error=True)
        self.timeout_before_write = False
        before = len(self.posts)
        self.restart()
        self.assertEqual(self.invoke("reconcile")["status"], "hold")
        self.assertEqual(self.invoke("show")["active"]["command_id"], command(1))
        self.assert_no_duplicate(1, "research")
        self.assertEqual(self.invoke("reconcile")["status"], "hold")
        self.assertEqual(len(self.posts), before)
        self.assert_no_research()

    def test_unauthorized_dispatcher(self):
        self.messages[0]["user"]["id"] = 44
        self.switch("Codex")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertFalse(self.posts)

    def test_edited_handoff_cannot_be_claimed(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        last = self.messages[-1]
        last["body"] = last["body"].replace("example.org", "changed.example.org")
        last["updated_at"] = test_mission.stamp(self.clock + 1)
        self.assert_no_research()

    def test_forged_handoff_not_from_predecessor(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        self.messages[-1]["user"]["id"] = TEAM["Hermes"]
        self.assert_no_research()

    def test_same_second_tampering_breaks_evidence_checksum(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        last = self.messages[-1]
        self.assertIn("example.org", last["body"])
        last["body"] = last["body"].replace("example.org", "changed.example.org")
        self.assertEqual(self.invoke("trace", "--issue", "4")["status"], "invalid")
        self.assert_no_research()

    def test_removed_receipt_breaks_chain(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        del self.messages[1]
        self.assertEqual(self.invoke("trace", "--issue", "4")["status"], "invalid")
        self.assert_no_research()

    def test_plain_phrase_is_not_a_handoff(self):
        self.claim("Codex", 1)
        self.add(103, "WorkBuddy 调研这个", sender=TEAM["Codex"])
        self.assert_no_research()

    def test_stop_after_handoff(self):
        self.claim("Codex", 1)
        self.advance(1, "research")
        self.add(self.last_order + 1, "取消派单")
        self.assert_no_research()

    def assert_no_research(self):
        before = len(self.posts)
        self.switch("WorkBuddy")
        self.assertEqual(self.invoke("poll"), "PASS")
        self.assertEqual(len(self.posts), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
