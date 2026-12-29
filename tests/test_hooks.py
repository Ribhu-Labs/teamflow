"""hooks/check-spawn: the PreToolUse hook that enforces the spawn table (R4).

An `Agent(type)` list in frontmatter binds only a main-thread agent, so a lead
running as a subagent could spawn anything (seen live: impl-lead spawned
teamflow:researcher). The hook checks the caller's agent_type against
tool_input.subagent_type at every depth.

    python3 -m unittest discover -s tests
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "hooks" / "check-spawn"

AREAS = ["architect", "security", "quality", "docs", "simplicity"]
ALLOWED = {
    "manager": ["research-lead", "impl-lead", "audit-lead", "code-reviewer"],
    "research-lead": ["researcher"],
    "impl-lead": ["implementer"],
    "audit-lead": [f"{a}-auditor" for a in AREAS],
}
# The six names from before the rename (#470) must stay denied.
EVERY_TYPE = {t for types in ALLOWED.values() for t in types} | {
    "manager", "review-lead", *(f"{a}-reviewer" for a in AREAS),
}


def run(stdin, hook=HOOK):
    """(exit code, stdout, stderr) of the hook for raw stdin text."""
    p = subprocess.run([str(hook)], input=stdin, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def spawn(caller, subagent_type="__absent__"):
    event = {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {}}
    if subagent_type != "__absent__":
        event["tool_input"]["subagent_type"] = subagent_type
    if caller is not None:
        event["agent_type"] = caller
    return run(json.dumps(event))


class SpawnHook(unittest.TestCase):
    def assertNoDecision(self, result):
        self.assertEqual(result, (0, "", ""))

    def assertDenied(self, result, *mentions):
        code, out, err = result
        self.assertEqual(code, 0, err)
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")
        for text in mentions:
            self.assertIn(text, decision["permissionDecisionReason"])

    def test_every_pair_in_the_table_gets_no_decision(self):
        for caller, types in ALLOWED.items():
            for t in types:
                with self.subTest(caller=caller, spawns=t):
                    self.assertNoDecision(spawn(f"teamflow:{caller}", f"teamflow:{t}"))

    def test_every_pair_outside_the_table_is_denied(self):
        for caller in [*ALLOWED, "implementer", "researcher", "code-reviewer"]:
            for t in sorted(EVERY_TYPE):
                if t in ALLOWED.get(caller, []):
                    continue
                with self.subTest(caller=caller, spawns=t):
                    self.assertDenied(spawn(f"teamflow:{caller}", f"teamflow:{t}"),
                                      f"teamflow:{caller}", f"teamflow:{t}")

    def test_named_denials(self):
        self.assertDenied(spawn("teamflow:audit-lead", "teamflow:implementer"))
        self.assertDenied(spawn("teamflow:implementer", "teamflow:researcher"))
        self.assertDenied(spawn("teamflow:manager", "teamflow:implementer"))

    def test_denial_names_what_the_caller_may_spawn(self):
        self.assertDenied(spawn("teamflow:impl-lead", "teamflow:researcher"),
                          "teamflow:implementer")

    def test_only_the_manager_spawns_the_code_reviewer(self):
        # #472 R8: one code reviewer per round, spawned by the manager; it spawns nobody.
        self.assertNoDecision(spawn("teamflow:manager", "teamflow:code-reviewer"))
        for caller in ("research-lead", "impl-lead", "audit-lead", "code-reviewer"):
            with self.subTest(caller=caller):
                self.assertDenied(spawn(f"teamflow:{caller}", "teamflow:code-reviewer"))
        self.assertDenied(spawn("teamflow:code-reviewer", "teamflow:quality-auditor"), "nothing")

    def test_no_lead_spawns_another_lead(self):
        # #258 D1 (c): audit-lead is reached through the manager.
        self.assertDenied(spawn("teamflow:impl-lead", "teamflow:audit-lead"))

    def test_missing_or_non_string_subagent_type_is_denied(self):
        self.assertDenied(spawn("teamflow:research-lead"), "teamflow:research-lead")
        for bad in (None, 7, ["teamflow:researcher"], {"a": 1}):
            with self.subTest(subagent_type=bad):
                self.assertDenied(spawn("teamflow:research-lead", bad))

    def test_recorded_main_thread_spawn_gets_no_decision(self):
        self.assertNoDecision(run(
            '{"hook_event_name": "PreToolUse", "tool_name": "Agent", '
            '"tool_input": {"subagent_type": "teamflow:impl-lead"}}'))

    def test_recorded_impl_lead_to_implementer_gets_no_decision(self):
        self.assertNoDecision(run(
            '{"hook_event_name": "PreToolUse", "tool_name": "Agent", '
            '"tool_input": {"subagent_type": "teamflow:implementer"}, '
            '"agent_type": "teamflow:impl-lead"}'))

    def test_recorded_impl_lead_to_researcher_is_denied(self):
        self.assertDenied(run(
            '{"hook_event_name": "PreToolUse", "tool_name": "Agent", '
            '"tool_input": {"subagent_type": "teamflow:researcher"}, '
            '"agent_type": "teamflow:impl-lead"}'))

    def test_non_teamflow_caller_gets_no_decision(self):
        self.assertNoDecision(spawn("other:agent", "teamflow:implementer"))
        self.assertNoDecision(spawn("general-purpose", "anything"))
        self.assertNoDecision(spawn("", "teamflow:implementer"))

    def test_missing_agent_type_gets_no_decision(self):
        self.assertNoDecision(spawn(None, "teamflow:implementer"))

    def test_non_string_agent_type_gets_no_decision(self):
        self.assertNoDecision(run(json.dumps(
            {"tool_input": {"subagent_type": "x"}, "agent_type": 5})))

    def test_named_spawn_by_a_teamflow_caller_is_denied(self):
        # A named spawn can become an agent-team teammate with no hand-back (#318).
        for caller, types in ALLOWED.items():
            for field in ("name", "team_name"):
                with self.subTest(caller=caller, field=field):
                    event = {"agent_type": "teamflow:" + caller, "tool_input": {
                        "subagent_type": "teamflow:" + types[0], field: "x"}}
                    self.assertDenied(run(json.dumps(event)), "unnamed")

    def test_empty_or_null_name_is_not_a_named_spawn(self):
        for value in ("", None):
            with self.subTest(name=value):
                event = {"agent_type": "teamflow:research-lead", "tool_input": {
                    "subagent_type": "teamflow:researcher",
                    "name": value, "team_name": value}}
                self.assertNoDecision(run(json.dumps(event)))

    def test_unparseable_input_blocks_with_exit_2(self):
        for text in ("", "not json", "[1, 2]", '"teamflow:manager"', "null"):
            with self.subTest(stdin=text):
                code, out, err = run(text)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("check-spawn", err)

    def test_non_object_tool_input_by_a_teamflow_caller_is_denied(self):
        self.assertDenied(run(json.dumps(
            {"tool_input": "x", "agent_type": "teamflow:manager"})))

    def test_matcher_covers_agent_and_its_legacy_task_alias(self):
        # #325: read the matcher as a whole-name regex; Claude Code matcher semantics not verified here.
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())
        matcher = hooks["hooks"]["PreToolUse"][0]["matcher"]
        for name in ("Agent", "Task"):
            with self.subTest(tool=name):
                self.assertRegex(name, f"^(?:{matcher})$")


class SpawnTableFile(unittest.TestCase):
    """The hook reads the table from roles.json next to hooks/, and blocks without it (#330)."""

    def hook_with_table(self, table):
        """Copy the hook under a temp root; write `table` (str, or None for no file) as roles.json."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        (root / "hooks").mkdir()
        shutil.copy(HOOK, root / "hooks" / "check-spawn")
        if table is not None:
            (root / "roles.json").write_text(table)
        return root / "hooks" / "check-spawn"

    def event(self, caller, requested):
        return json.dumps({"agent_type": f"teamflow:{caller}",
                           "tool_input": {"subagent_type": f"teamflow:{requested}"}})

    def test_the_hook_follows_the_file(self):
        hook = self.hook_with_table(json.dumps({"manager": ["researcher"]}))
        self.assertEqual(run(self.event("manager", "researcher"), hook), (0, "", ""))
        code, out, _ = run(self.event("manager", "impl-lead"), hook)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_missing_or_malformed_table_blocks_with_exit_2(self):
        for label, table in (("missing", None), ("empty", ""), ("not json", "{"),
                             ("not an object", "[]"), ("not lists", '{"manager": 1}')):
            with self.subTest(table=label):
                code, out, err = run(self.event("manager", "impl-lead"), self.hook_with_table(table))
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertIn("check-spawn", err)

    def test_a_missing_table_does_not_block_a_non_teamflow_caller(self):
        # The table matters only for a teamflow caller; others keep getting no decision.
        event = json.dumps({"agent_type": "other:agent", "tool_input": {"subagent_type": "x"}})
        self.assertEqual(run(event, self.hook_with_table(None)), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
