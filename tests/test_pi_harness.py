"""harnesses/pi: the main-session spawn gate and the files `install` writes.

    python3 -m unittest discover -s tests
"""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "harnesses" / "pi" / "check-spawn"
CLI = ROOT / "harnesses" / "pi" / "teamflow-pi"


def gate(call):
    raw = call if isinstance(call, str) else json.dumps(call)
    r = subprocess.run([sys.executable, GATE], input=raw, text=True, capture_output=True)
    return r.returncode == 0


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    return dict(line.split(": ", 1) for line in m.group(1).splitlines())


class PiGate(unittest.TestCase):
    def test_manager_launches_only_the_leads(self):
        for agent, allowed in [("teamflow.research-lead", True), ("teamflow.impl-lead", True),
                               ("teamflow.review-lead", True), ("teamflow.implementer", False),
                               ("teamflow.security-reviewer", False), ("researcher", False),
                               (None, False)]:
            with self.subTest(agent=agent):
                self.assertEqual(gate({"agent": agent, "task": "x"}), allowed)

    def test_resume_and_status_pass_other_actions_do_not(self):
        self.assertTrue(gate({"action": "resume", "id": "run-1", "message": "round 2"}))
        self.assertTrue(gate({"action": "status", "id": "run-1"}))
        self.assertFalse(gate({"action": "create", "options": {"config": {"name": "x"}}}))

    def test_fan_out_forms_are_refused(self):
        for call in ({"workflow": "parallel", "args": {"tasks": []}},
                     {"tasks": [{"agent": "teamflow.impl-lead", "task": "x"}]},
                     {"agent": "teamflow.impl-lead", "task": "x", "chain": []}):
            with self.subTest(call=call):
                self.assertFalse(gate(call))

    def test_untrusted_input_blocks(self):
        self.assertFalse(gate("not json"))
        self.assertFalse(gate([]))


class PiInstall(unittest.TestCase):
    def install(self, repo):
        return subprocess.run([sys.executable, CLI, "install", repo], text=True, capture_output=True)

    def test_agents_carry_the_spawn_table_and_read_only_roles(self):
        with tempfile.TemporaryDirectory() as repo:
            r = self.install(repo)
            self.assertEqual(r.returncode, 0, r.stderr)
            agents = {p.stem: frontmatter(p.read_text())
                      for p in Path(repo, ".pi", "agents", "teamflow").glob("*.md")}
            self.assertNotIn("manager", agents)
            self.assertEqual(len(agents), 10)
            self.assertEqual(agents["impl-lead"]["allowedAgents"], "teamflow.implementer")
            self.assertEqual(agents["research-lead"]["allowedAgents"], "teamflow.researcher")
            self.assertEqual(len(agents["review-lead"]["allowedAgents"].split(", ")), 5)
            for role, meta in agents.items():
                with self.subTest(role=role):
                    self.assertEqual(meta["package"], "teamflow")
                    self.assertTrue(Path(meta["subagentOnlyExtensions"]).is_file())
                    nests = role in ("research-lead", "impl-lead", "review-lead")
                    self.assertEqual("allowNestedSubagents" in meta, nests)
                    writes = role in ("implementer", "impl-lead", "review-lead")
                    self.assertEqual("excludeTools" not in meta, writes)
            skill = Path(repo, ".agents", "skills", "teamflow-workflow", "SKILL.md").read_text()
            self.assertIn("name: teamflow-workflow", skill)

    def test_reinstall_overwrites_only_generated_files(self):
        with tempfile.TemporaryDirectory() as repo:
            # A Codex install's skill file is generated too, so Pi may overwrite it.
            subprocess.run([sys.executable, ROOT / "harnesses" / "codex" / "teamflow-codex",
                            "install", repo], check=True, capture_output=True)
            self.assertEqual(self.install(repo).returncode, 0)
            mine = Path(repo, ".pi", "agents", "teamflow", "implementer.md")
            mine.write_text("hand-written\n")
            r = self.install(repo)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("implementer.md", r.stderr)
            self.assertEqual(mine.read_text(), "hand-written\n")


if __name__ == "__main__":
    unittest.main()
