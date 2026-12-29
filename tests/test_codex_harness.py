"""harnesses/codex: the Codex spawn/edit hook and the files `install` writes.

    python3 -m unittest discover -s tests
"""

import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "harnesses" / "codex" / "check-spawn"
CLI = ROOT / "harnesses" / "codex" / "teamflow-codex"


def hook(event):
    raw = event if isinstance(event, str) else json.dumps(event)
    r = subprocess.run([sys.executable, HOOK], input=raw, text=True, capture_output=True)
    denied = r.returncode == 0 and '"deny"' in r.stdout
    return r.returncode, denied


def spawn(caller, requested):
    event = {"tool_name": "spawn_agent", "tool_input": {"agent_type": requested, "message": "x"}}
    if caller:
        event["agent_type"] = caller
    return hook(event)


class CodexHook(unittest.TestCase):
    def test_root_session_is_the_manager(self):
        self.assertEqual(spawn(None, "impl-lead"), (0, False))
        self.assertEqual(spawn(None, "implementer"), (0, True))

    def test_spawn_table_binds_at_depth(self):
        self.assertEqual(spawn("impl-lead", "implementer"), (0, False))
        self.assertEqual(spawn("impl-lead", "researcher"), (0, True))
        self.assertEqual(spawn("review-lead", "security-reviewer"), (0, False))
        self.assertEqual(spawn("implementer", "implementer"), (0, True))

    def test_spawn_without_a_role_is_denied(self):
        self.assertEqual(hook({"agent_type": "impl-lead", "tool_name": "spawn_agent",
                               "tool_input": {"message": "x"}}), (0, True))

    def test_namespaced_v2_spawn_is_checked(self):
        self.assertEqual(hook({"agent_type": "impl-lead", "tool_name": "collaborationspawn_agent",
                               "tool_input": {"agent_type": "researcher"}}), (0, True))

    def test_only_manager_and_implementer_edit(self):
        for caller, denied in [(None, False), ("implementer", False), ("security-reviewer", True),
                               ("impl-lead", True), ("researcher", True)]:
            event = {"tool_name": "apply_patch", "tool_input": {"input": "*** Begin Patch"}}
            if caller:
                event["agent_type"] = caller
            with self.subTest(caller=caller):
                self.assertEqual(hook(event), (0, denied))

    def test_apply_patch_through_the_shell_is_an_edit(self):
        # Seen live on a model without Codex metadata: no apply_patch tool, so it ran the binary.
        patch = "fish -c \"apply_patch < /tmp/a-patch.txt\""
        self.assertEqual(hook({"agent_type": "review-lead", "tool_name": "Bash",
                               "tool_input": {"command": patch}}), (0, True))
        self.assertEqual(hook({"agent_type": "implementer", "tool_name": "Bash",
                               "tool_input": {"command": patch}}), (0, False))

    def test_other_tools_pass(self):
        self.assertEqual(hook({"agent_type": "security-reviewer", "tool_name": "shell",
                               "tool_input": {"command": ["ls"]}}), (0, False))

    def test_untrusted_input_blocks(self):
        self.assertEqual(hook("not json")[0], 2)
        self.assertEqual(hook({"agent_type": "manager"})[0], 2)


class CodexInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def install(self):
        return subprocess.run([sys.executable, CLI, "install", self.repo], text=True, capture_output=True)

    def test_writes_parseable_roles_hook_config_and_skill(self):
        r = self.install()
        self.assertEqual(r.returncode, 0, r.stderr)
        roles = {p.stem: tomllib.loads(p.read_text()) for p in (self.repo / ".codex/agents").glob("*.toml")}
        expected = {p.stem for p in (ROOT / "agents").glob("*.md")} - {"manager"}
        self.assertEqual(set(roles), expected)
        for name, role in roles.items():
            self.assertEqual(role["name"], name)
            self.assertTrue(role["description"])
            self.assertIn("Running under Codex CLI", role["developer_instructions"])
        config = tomllib.loads((self.repo / ".codex/config.toml").read_text())
        self.assertEqual(config["agents"]["max_depth"], 2)
        hooks = json.loads((self.repo / ".codex/hooks.json").read_text())
        self.assertIn(str(HOOK), hooks["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
        skill = (self.repo / ".agents/skills/teamflow-workflow/SKILL.md").read_text()
        self.assertTrue(skill.startswith("---\nname: teamflow-workflow\n"))

    def test_reinstall_overwrites_its_own_files_only(self):
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.install().returncode, 0)
        (self.repo / ".codex/config.toml").write_text('model = "mine"\n')
        r = self.install()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(".codex/config.toml", r.stderr)
        self.assertEqual((self.repo / ".codex/config.toml").read_text(), 'model = "mine"\n')


if __name__ == "__main__":
    unittest.main()
