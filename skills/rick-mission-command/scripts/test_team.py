"""Offline team dispatch tests. Run python -B -X utf8 scripts/test_team.py."""
import json
from pathlib import Path
import unittest

import test_mission


MEMBERS = {
    "Codex": (9, "accept"), "WorkBuddy": (10, "research"), "ZCode": (11, "develop"),
    "Hermes": (12, "test"), "dsh": (13, "research"), "UIAgent": (14, "develop"),
    "Reserve": (15, "develop"),
}
TEAM = {
    "commander": "Codex", "root": "Codex 处理这个", "max_repairs": 2,
    "roles": {"research": "read", "develop": "write", "test": "test", "accept": "accept"},
    "members": {name: {"id": uid, "roles": [role], "phrase": name + " 接单"}
                for name, (uid, role) in MEMBERS.items()},
}


def standard_plan():
    return {"tasks": [
        {"key": "r1", "agent": "dsh", "role": "research", "goal": "核对导入格式", "needs": []},
        {"key": "r2", "agent": "WorkBuddy", "role": "research", "goal": "核对行号", "needs": []},
        {"key": "api", "agent": "ZCode", "role": "develop", "goal": "实现导入接口",
         "needs": ["r1", "r2"], "paths": ["src/api"]},
        {"key": "ui", "agent": "UIAgent", "role": "develop", "goal": "实现预览页面",
         "needs": ["r1", "r2"], "paths": ["src/ui"]},
        {"key": "qa", "agent": "Hermes", "role": "test", "goal": "联调验证", "needs": ["api", "ui"]},
        {"key": "accept", "agent": "Codex", "role": "accept", "goal": "验收整体交付", "needs": ["qa"]},
    ]}


def cmd(n):
    return f"MC-4-101-{n:02d}"


class TeamTest(unittest.TestCase):
    # Use the offline transport and simulated clock without inheriting any inbox tests.
    github = test_mission.InboxTest.github
    invoke = test_mission.InboxTest.invoke
    restart = test_mission.InboxTest.restart
    add = test_mission.InboxTest.add

    def setUp(self):
        test_mission.InboxTest.setUp(self)
        root = Path(self.database).parent
        self.profiles = {agent: str(root / (agent + ".sqlite")) for agent in MEMBERS}
        self.plan_file = root / "plan.json"
        team_file = root / "team.json"
        team_file.write_text(json.dumps(TEAM, ensure_ascii=False), encoding="utf-8")
        for agent, (account, _) in MEMBERS.items():
            self.actor = account
            self.database = self.profiles[agent]
            self.invoke("init", "--repo", "acme/demo", "--agent", agent, "--allow", "77",
                        "--every", "1", "--workflow", "team", "--team", str(team_file))
            self.invoke("start")
        self.clock += 10
        self.add(101, TEAM["root"])

    def switch(self, agent):
        self.database = self.profiles[agent]
        self.actor = MEMBERS[agent][0]
        self.clock += 61
        self.restart()

    def claim(self, agent, step, verb="poll"):
        self.switch(agent)
        data = self.invoke(verb)
        self.assertIsInstance(data, dict, (verb, agent, step, data))
        self.assertEqual(data["status"], "current", data)
        self.assertEqual(data["command_id"], cmd(step))
        return data

    def idle(self, *agents):
        before = len(self.posts)
        for agent in agents:
            self.switch(agent)
            self.assertEqual(self.invoke("poll"), "PASS", agent)
        self.assertEqual(len(self.posts), before)

    def trace(self):
        return self.invoke("trace", "--issue", "4")

    def history(self, key):
        return [r for r in self.trace()["commands"] if r["key"] == key]

    def send(self, step, result, *, plan=None, target=None, denied=False):
        before = len(self.posts)
        args = ["advance", "--id", cmd(step), "--result", result,
                "--evidence", f"记录 {step} {result} https://example.org/run/{step}"]
        if plan is not None:
            self.plan_file.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            args.extend(["--plan", str(self.plan_file)])
        if target:
            args.extend(["--target", target])
        if denied:
            self.invoke(*args, "--send", error=True)
            self.assertEqual(len(self.posts), before)
            return
        self.assertEqual(self.invoke(*args)["status"], "preview")
        self.assertEqual(len(self.posts), before)
        sent = self.invoke(*args, "--send")
        self.assertEqual(sent["status"], "sent")
        self.assertEqual(len(self.posts), before + 1)
        self.assertIsNone(self.invoke("show")["active"])

    def dispatch(self):
        self.claim("Codex", 1)
        self.send(1, "ready", plan=standard_plan())
        self.assertEqual([(r["command_id"], r["key"], r["agent"])
                          for r in self.trace()["commands"][1:]],
                         [(cmd(i), task["key"], task["agent"])
                          for i, task in enumerate(standard_plan()["tasks"], 2)])

    def researched(self):
        self.dispatch()
        self.claim("dsh", 2)
        self.claim("WorkBuddy", 3)
        self.send(3, "done")
        self.claim("dsh", 2, "check")
        self.send(2, "done")

    def built(self):
        self.researched()
        self.claim("ZCode", 4)
        self.claim("UIAgent", 5)
        self.send(5, "done")
        self.claim("ZCode", 4, "check")
        self.send(4, "done")

    def test_interleaved_claims_wait_for_both_inputs_and_complete_once(self):
        self.dispatch()
        self.idle("ZCode", "UIAgent", "Codex", "Hermes", "Reserve")
        self.claim("dsh", 2)
        self.claim("WorkBuddy", 3)
        self.claim("dsh", 2, "check")
        self.claim("WorkBuddy", 3, "check")
        self.send(3, "done")
        self.idle("ZCode", "UIAgent", "WorkBuddy")
        self.claim("dsh", 2, "check")
        self.send(2, "done")
        self.claim("UIAgent", 5)
        self.claim("ZCode", 4)
        self.claim("UIAgent", 5, "check")
        self.send(5, "done")
        self.idle("Hermes", "Codex", "UIAgent")
        self.claim("ZCode", 4, "check")
        self.send(4, "done")
        qa = self.claim("Hermes", 6)
        inputs = {item["key"]: item for item in qa["handoffs"]}
        self.assertEqual({k: inputs[k]["command_id"] for k in ("api", "ui")},
                         {"api": cmd(4), "ui": cmd(5)})
        self.assertNotEqual(inputs["api"]["branch"], inputs["ui"]["branch"])
        self.assertIn("run/4", inputs["api"]["evidence"])
        self.assertIn("run/5", inputs["ui"]["evidence"])
        self.send(6, "passed")
        self.claim("Codex", 7)
        self.send(7, "accepted")
        report = self.trace()
        self.assertEqual(report["status"], "complete")
        self.assertEqual([row["result"] for row in report["commands"]],
                         ["ready", "done", "done", "done", "done", "passed", "accepted"])
        self.idle(*MEMBERS)

    def assert_api_repair(self):
        for key in ("r1", "r2", "ui"):
            rows = self.history(key)
            self.assertEqual(len(rows), 1, key)
            self.assertEqual(rows[0]["result"], "done", key)
        for step, key in enumerate(("api", "qa", "accept"), 8):
            self.assertEqual(self.history(key)[-1]["command_id"], cmd(step))
        self.idle("UIAgent", "Codex", "Hermes")
        self.claim("ZCode", 8)
        self.send(8, "done")
        self.claim("Hermes", 9)
        self.send(9, "passed")
        self.claim("Codex", 10)
        self.send(10, "accepted")
        self.assertEqual(self.trace()["status"], "complete")

    def test_failed_test_replaces_only_backend_and_its_dependants(self):
        self.built()
        self.claim("Hermes", 6)
        self.send(6, "failed", target="api")
        self.assert_api_repair()

    def test_rejected_acceptance_also_requires_independent_retest(self):
        self.built()
        self.claim("Hermes", 6)
        self.send(6, "passed")
        self.claim("Codex", 7)
        self.send(7, "rejected", target="api")
        self.assert_api_repair()

    def test_repair_cap_escalates_without_dispatching_a_third_fix(self):
        self.built()
        self.claim("Hermes", 6)
        self.send(6, "failed", target="api")
        for fix, retest in ((8, 9), (11, 12)):
            self.claim("ZCode", fix)
            self.send(fix, "done")
            self.claim("Hermes", retest)
            self.send(retest, "failed", target="api")
        report = self.trace()
        self.assertEqual(report["status"], "escalated")
        self.assertEqual(report["repairs"], 2)
        self.assertEqual(len(report["commands"]), 13)
        self.assertEqual([r["command_id"] for r in self.history("api")], [cmd(4), cmd(8), cmd(11)])
        self.assertEqual(len(self.history("ui")), 1)
        before = len(self.posts)
        self.switch("ZCode")
        self.assertEqual(self.invoke("poll")["status"], "hold")
        self.assertEqual(len(self.posts), before)

    def test_dispatch_requires_authorized_sender(self):
        self.messages[0]["user"]["id"] = MEMBERS["ZCode"][0]
        self.idle("Codex", "ZCode", "dsh")

    def test_trace_requires_exact_recipient_and_team_phrase(self):
        self.dispatch()
        for step, agent in enumerate(("dsh", "WorkBuddy", "ZCode", "UIAgent", "Hermes", "Codex"), 2):
            phrase = TEAM["members"][agent]["phrase"]
            args = ["trace", "--id", cmd(step)]
            report = self.invoke(*args, "--agent", agent, "--expect", phrase)
            self.assertTrue(report["verified"] and report["matched"])
            self.invoke(*args, "--agent", "Reserve", error=True)
            self.invoke(*args, "--expect", phrase + "!", error=True)
        self.invoke("trace", "--id", cmd(7), "--expect", TEAM["root"], error=True)
        self.invoke("trace", "--id", cmd(1), "--expect", "Codex 接单", error=True)

    def test_forged_predecessor_phrase_invalidates_claim(self):
        self.dispatch()
        self.claim("dsh", 2)
        plan = self.messages[2]
        self.assertIn("dsh 接单", plan["body"])
        plan["body"] = plan["body"].replace("dsh 接单", "Reserve 接单")
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.assertEqual(self.trace()["status"], "invalid")
        self.invoke("trace", "--id", cmd(2), "--expect", "dsh 接单", error=True)
        self.send(2, "done", denied=True)

    def test_old_order_copy_cannot_dispatch_agents_under_new_root(self):
        self.dispatch()
        claim, plan = self.messages[1]["body"], self.messages[2]["body"]
        self.add(104, "取消派单")
        self.add(105, TEAM["root"])
        self.add(106, claim, sender=9)
        self.add(107, plan, sender=9)
        self.idle("dsh", "WorkBuddy", "ZCode")
        self.switch("Codex")
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-105-01")
        self.assertEqual(self.invoke("trace", "--id", cmd(1))["status"], "cancelled")
        self.assertEqual(len(self.trace()["commands"]), 1)

    def test_reconcile_when_reply_lost_after_publishing_plan(self):
        self.claim("Codex", 1)
        self.plan_file.write_text(json.dumps(standard_plan()), encoding="utf-8")
        args = ["advance", "--id", cmd(1), "--result", "ready", "--plan", str(self.plan_file),
                "--evidence", "已拆分为六项", "--send"]
        self.timeout_after_write = True
        self.invoke(*args, error=True)
        self.timeout_after_write = False
        self.restart()
        before = len(self.posts)
        self.invoke(*args, error=True)
        self.assertEqual(self.invoke("reconcile")["status"], "sent")
        self.assertIsNone(self.invoke("show")["active"])
        self.assertEqual(len(self.posts), before)
        self.assertEqual(len(self.trace()["commands"]), 7)
        self.claim("dsh", 2)
        self.claim("WorkBuddy", 3)

    def test_reconcile_missing_post_never_blindly_retries(self):
        self.dispatch()
        self.claim("dsh", 2)
        args = ["advance", "--id", cmd(2), "--result", "done", "--evidence", "格式清单", "--send"]
        self.timeout_before_write = True
        self.invoke(*args, error=True)
        self.timeout_before_write = False
        self.restart()
        before = len(self.posts)
        self.assertEqual(self.invoke("reconcile")["status"], "hold")
        self.invoke(*args, error=True)
        self.assertEqual(self.invoke("reconcile")["status"], "hold")
        self.assertEqual(self.invoke("show")["active"]["command_id"], cmd(2))
        self.assertEqual(len(self.posts), before)
        self.claim("WorkBuddy", 3)
        self.send(3, "done")
        self.idle("ZCode", "UIAgent")

    def test_wrong_account_or_sibling_command_cannot_deliver(self):
        self.dispatch()
        self.claim("dsh", 2)
        self.claim("WorkBuddy", 3)
        self.send(2, "done", denied=True)
        self.actor = MEMBERS["dsh"][0]
        self.send(3, "done", denied=True)
        self.claim("WorkBuddy", 3, "check")
        self.send(3, "done")
        self.claim("dsh", 2, "check")

    def test_cancellation_invalidates_both_inflight_research_tasks(self):
        self.dispatch()
        self.claim("dsh", 2)
        self.claim("WorkBuddy", 3)
        self.add(self.messages[-1]["id"] + 1, "取消派单")
        for agent, step in (("WorkBuddy", 3), ("dsh", 2)):
            self.switch(agent)
            self.assertEqual(self.invoke("check")["status"], "hold")
            self.send(step, "done", denied=True)
        self.idle("UIAgent", "ZCode")

    def test_bad_repair_target_cannot_release_test_gate(self):
        self.built()
        self.claim("Hermes", 6)
        for key in ("missing", "qa", "accept"):
            with self.subTest(target=key):
                self.send(6, "failed", target=key, denied=True)
        self.idle("Codex", "UIAgent", "ZCode")
        self.claim("Hermes", 6, "check")

    def test_invalid_graph_role_and_writable_paths_are_rejected_before_post(self):
        self.claim("Codex", 1)
        for i, update in [(0, {"agent": "ZCode"}), (0, {"role": "unknown"}),
                          (3, {"paths": ["src/api"]}), (3, {"paths": ["src/api/nested"]}),
                          (3, {"paths": ["SRC/API"]}), (3, {"paths": ["src/ＡＰＩ"]}),
                          (3, {"paths": ["../unsafe"]}), (3, {"paths": []}),
                          (0, {"needs": ["api"]}), (3, {"needs": ["missing"]}),
                          (1, {"key": "r1"}), (4, {"needs": ["ui"]}),
                          (5, {"needs": ["api", "ui"]})]:
            with self.subTest(index=i, change=update):
                plan = standard_plan()
                plan["tasks"][i].update(update)
                self.send(1, "ready", plan=plan, denied=True)
        self.send(1, "ready", plan=standard_plan())

    def test_same_write_scope_is_allowed_when_dependency_serializes_it(self):
        self.claim("Codex", 1)
        plan = standard_plan()
        plan["tasks"][3].update(needs=["api"], paths=["src/api/views"])
        self.send(1, "ready", plan=plan)
        self.claim("dsh", 2)
        self.send(2, "done")
        self.claim("WorkBuddy", 3)
        self.send(3, "done")
        self.claim("ZCode", 4)
        self.idle("UIAgent")
        self.claim("ZCode", 4, "check")
        self.send(4, "done")
        self.claim("UIAgent", 5)

    def reassign(self, step=4, to="Reserve", denied=False):
        before = len(self.posts)
        result = self.invoke("reassign", "--id", cmd(step), "--to", to,
                             "--evidence", "原执行者暂时不可用", "--send", error=denied)
        if denied:
            self.assertEqual(len(self.posts), before)
            return
        self.assertEqual(result["status"], "sent")
        self.assertEqual(len(self.posts), before + 1)
        self.assertEqual(self.history("api")[-1]["agent"], to)

    def claim_replacement(self):
        current = self.history("api")[-1]
        self.idle("ZCode")
        step = int(current["command_id"].rsplit("-", 1)[-1])
        self.claim("Reserve", step)
        self.send(step, "done")

    def test_only_commander_can_transfer_to_qualified_replacement(self):
        self.researched()
        self.switch("WorkBuddy")
        self.reassign(denied=True)
        self.switch("Codex")
        self.reassign(to="Hermes", denied=True)
        self.reassign()
        self.claim_replacement()

    def test_claimed_writer_protected_until_blocked(self):
        self.researched()
        self.claim("ZCode", 4)
        self.claim("UIAgent", 5)
        self.switch("Codex")
        self.reassign(denied=True)
        self.claim("ZCode", 4, "check")
        self.send(4, "blocked")
        self.switch("Codex")
        self.reassign()
        self.claim("UIAgent", 5, "check")
        self.send(5, "done")
        self.claim_replacement()
        self.claim("Hermes", int(self.history("qa")[-1]["command_id"].rsplit("-", 1)[-1]))

    def test_reassign_completed_writer_is_denied(self):
        self.built()
        self.switch("Codex")
        self.reassign(denied=True)

    def test_lost_reassignment_is_never_retried_and_can_be_cancelled(self):
        self.researched()
        self.switch("Codex")
        self.timeout_before_write = True
        self.invoke("reassign", "--id", cmd(4), "--to", "Reserve",
                    "--evidence", "离线", "--send", error=True)
        self.timeout_before_write = False
        before = len(self.posts)
        self.assertEqual(self.invoke("reconcile")["status"], "hold")
        self.reassign(denied=True)
        self.add(self.messages[-1]["id"] + 1, "取消派单")
        self.assertEqual(self.invoke("reconcile")["status"], "cancelled")
        self.assertNotIn("sending", self.invoke("show"))
        self.assertEqual(len(self.posts), before)

    def test_competing_claim_does_not_authorize_another_instance(self):
        self.dispatch()
        self.switch("dsh")
        self.assertEqual(self.invoke("preview")["status"], "preview")
        self.assertIsNone(self.invoke("show")["active"])
        original = self.github
        def concurrent(path, *, pages=False, body=None):
            if body is not None:
                cfg = self.invoke("show")["config"]
                report = self.mod.parallel.replay(cfg, 4, self.messages)
                other = dict(op="claim", id=cmd(2), nonce="0" * 32)
                competing, _ = self.mod.parallel.render(cfg, report, other, self.actor)
                original(path, body=competing)
            return original(path, pages=pages, body=body)
        self.mod.gh = concurrent
        self.assertEqual(self.invoke("poll")["status"], "hold")
        self.assertEqual(self.invoke("check")["status"], "hold")
        self.send(2, "done", denied=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
