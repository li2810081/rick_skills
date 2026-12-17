"""Offline checks for roster changes and custom teams. Run python -B scripts/test_roster.py."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import test_team
from team_rules import validate_plan


class RosterTest(unittest.TestCase):
    # Reuse transport and CLI assertions without collecting TeamTest a second time.
    github = test_team.TeamTest.github
    invoke = test_team.TeamTest.invoke
    restart = test_team.TeamTest.restart
    add = test_team.TeamTest.add
    switch = test_team.TeamTest.switch
    claim = test_team.TeamTest.claim
    send = test_team.TeamTest.send
    idle = test_team.TeamTest.idle
    trace = test_team.TeamTest.trace

    def setUp(self):
        test_team.test_mission.InboxTest.setUp(self)
        root = Path(self.database).parent
        self.profiles = {agent: str(root / f"{agent}.sqlite") for agent in test_team.MEMBERS}
        self.team_file = root / "team.json"
        self.plan_file = root / "plan.json"

    def write_team(self, team):
        self.team_file.write_text(json.dumps(team, ensure_ascii=False), encoding="utf-8")

    def create(self, agent, *flags):
        self.switch(agent)
        state = self.invoke("init", "--repo", "acme/demo", "--agent", agent, "--allow", "77",
                            "--every", "1", *flags, "--team", str(self.team_file))
        self.assertFalse(state["enabled"])
        self.assertTrue(state["config"]["parallel"])
        return state["config"]["flow_id"]

    def start_all(self, team):
        versions = set()
        for agent in team["members"]:
            self.switch(agent)
            state = self.invoke("start")
            self.assertEqual(state["config"]["team"], team)
            versions.add(state["config"]["flow_id"])
        self.assertEqual(len(versions), 1)
        self.clock += 10
        return versions.pop()

    def test_added_member_can_claim_new_work_and_old_ids_verify_under_old_roster(self):
        team = deepcopy(test_team.TEAM)
        team["members"] = {a: team["members"][a] for a in ("Codex", "WorkBuddy")}
        self.write_team(team)
        old = self.create("Codex")
        self.assertEqual(self.create("WorkBuddy", "--workflow", "default"), old)
        self.assertEqual(self.start_all(team), old)
        self.add(81, team["root"])
        self.switch("Codex")
        updated = deepcopy(team)
        updated["members"]["dsh"] = deepcopy(test_team.TEAM["members"]["dsh"])
        updated["members"]["Codex"]["phrase"] = "Codex 接收新版任务"
        self.write_team(updated)
        change = ["update", "--team", str(self.team_file)]
        self.invoke(*change, error=True)  # Running, even without an active claim.
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-81-01")
        self.invoke("pause")
        self.invoke(*change, error=True)  # Paused but still holding a task.
        self.assertEqual(self.invoke("show")["config"]["flow_id"], old)
        self.invoke("start")
        accept = dict(key="final", agent="Codex", role="accept", goal="核对原始条件", needs=[])
        self.plan_file.write_text(json.dumps({"tasks": [accept]}), encoding="utf-8")
        self.invoke("advance", "--id", "MC-4-81-01", "--result", "ready",
                    "--plan", str(self.plan_file), "--evidence", "仅做验收", "--send")
        self.switch("Codex")
        self.assertEqual(self.invoke("poll")["command_id"], "MC-4-81-02")
        self.invoke("advance", "--id", "MC-4-81-02", "--result", "accepted",
                    "--evidence", "旧版验收记录", "--send")
        old_report = self.trace()
        self.assertEqual(old_report["status"], "complete")

        for agent in team["members"]:
            self.switch(agent)
            self.invoke("pause")
        for agent in team["members"]:
            self.switch(agent)
            state = self.invoke(*change)
            self.assertFalse(state["enabled"])
            self.assertEqual(state["seen"], {})
            self.assertEqual(state["queue"], {})
        new = self.create("dsh")
        self.assertNotEqual(new, old)
        self.assertEqual(self.start_all(updated), new)
        self.idle("Codex", "WorkBuddy", "dsh")
        self.add(101, updated["root"])
        self.claim("Codex", 1)
        research = dict(key="sample", agent="dsh", role="research", goal="核对样本", needs=[])
        self.send(1, "ready", plan={"tasks": [research, dict(accept, needs=["sample"])]})
        self.assertEqual(self.claim("dsh", 2)["actor"], updated["members"]["dsh"]["id"])
        self.send(2, "done")
        self.assertEqual(self.claim("Codex", 3)["phrase"], updated["members"]["Codex"]["phrase"])
        self.send(3, "accepted")
        self.assertEqual(self.trace()["status"], "complete")
        historical = self.invoke("trace", "--id", "MC-4-81-02", "--agent", "Codex",
                                 "--expect", team["members"]["Codex"]["phrase"])
        self.assertTrue(historical["matched"] and historical["verified"])
        self.assertEqual(historical["flow_id"], old)
        self.assertEqual(historical["commands"], old_report["commands"])
        self.invoke("trace", "--id", "MC-4-81-02", "--expect",
                    updated["members"]["Codex"]["phrase"], error=True)

    def test_three_parallel_developers_and_two_testers_must_all_deliver(self):
        team = deepcopy(test_team.TEAM)
        self.write_team(team)
        for agent in team["members"]:
            self.create(agent)
        team["roles"]["回归复测"] = "test"
        team["members"]["WorkBuddy"]["roles"].append("回归复测")
        self.write_team(team)
        for agent in team["members"]:
            self.switch(agent)
            self.invoke("update", "--team", str(self.team_file))
        self.start_all(team)
        self.add(101, team["root"])
        self.claim("Codex", 1)
        writers = {"api": "ZCode", "screen": "UIAgent", "export": "Reserve"}
        # Place acceptance first to distinguish task numbering from execution order.
        tasks = [dict(key="accept", agent="Codex", role="accept", goal="核对两份复测报告",
                      needs=["qa", "regression"])]
        tasks += [dict(key=key, agent=agent, role="develop", goal=f"实现 {key}",
                       paths=[f"src/{key}"], needs=[]) for key, agent in writers.items()]
        tasks += [dict(key="qa", agent="Hermes", role="test", goal="联调验证", needs=list(writers)),
                  dict(key="regression", agent="WorkBuddy", role="回归复测",
                       goal="验证旧数据兼容性", needs=list(writers))]
        self.send(1, "ready", plan={"tasks": tasks})
        branches = set()
        for step, (key, agent) in enumerate(writers.items(), 3):
            row = self.claim(agent, step)
            self.assertEqual(row["paths"], [f"src/{key}"])
            branches.add(row["branch"])
        self.assertEqual(len(branches), 3)
        self.send(5, "done")
        self.claim("ZCode", 3, "check")
        self.send(3, "done")
        self.idle("Hermes", "WorkBuddy", "Codex")
        self.claim("UIAgent", 4, "check")
        self.send(4, "done")
        testers = [self.claim("Hermes", 6), self.claim("WorkBuddy", 7)]
        self.assertNotEqual(testers[0]["actor"], testers[1]["actor"])
        self.assertEqual(testers[1]["role"], "回归复测")
        for row in testers:
            self.assertEqual(row["kind"], "test")
            self.assertEqual({item["branch"] for item in row["handoffs"] if "branch" in item},
                             branches)
        self.send(7, "passed")
        self.idle("Codex")
        self.claim("Hermes", 6, "check")
        self.send(6, "passed")
        final = self.claim("Codex", 2)
        self.assertEqual(set(final["parents"]), {test_team.cmd(6), test_team.cmd(7)})
        self.send(2, "accepted")
        self.assertEqual(self.trace()["status"], "complete")
        self.idle(*team["members"])


class BundledExamplesTest(unittest.TestCase):
    def test_shipped_parallel_plan_matches_shipped_default_roster(self):
        refs = Path(__file__).resolve().parents[1] / "references"
        team = json.loads((refs / "default-workflow.json").read_text(encoding="utf-8-sig"))
        plan = json.loads((refs / "parallel-plan.json").read_text(encoding="utf-8-sig"))
        self.assertIs(validate_plan(team, plan), plan["tasks"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
