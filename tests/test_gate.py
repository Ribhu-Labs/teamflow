"""scripts/gate.sh: validate_plugin accepts the bin/ warning and no other (#365).

The gate runs every check on import, so the test cuts the function out of the
script and runs it against a fake `claude`.
"""
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

GATE = Path(__file__).resolve().parent.parent / "scripts" / "gate.sh"

BIN = "bin: claude.ai refuses a plugin with files in its bin/ folder, though Claude Code loads it. To publish there, move the files to another folder and run them by path."
OTHER = "agents: a made-up warning"
DIRECTORY = """Plugin directory checks for x.

⚠ Found 1 plugin directory warning:

  ❯ .claude-plugin/plugin.json icon: No icon (ICON_MISSING). No icon found.
    Fix: Add a square PNG.
"""


def report(*warnings, directory=False):
    out = "Validating plugin: x\n\n"
    if warnings:
        out += f"⚠ Found {len(warnings)} warning{'s' * (len(warnings) > 1)}:\n\n"
        out += "".join(f"  ❯ {w}\n" for w in warnings) + "\n"
    out += "Provides:\n\n  ❯ bin: tf\n\n"
    if directory:
        out += DIRECTORY + "\nThese plugin directory checks do not change the result below.\n\n"
    return out


# Mimics `claude plugin validate`: --strict turns any warning into exit 1.
FAKE = """#!/usr/bin/env bash
cat "$FAKE_REPORT"
[ -n "$FAKE_ERROR" ] && exit 1
if [ "$3" = --strict ] && grep -q 'Found [0-9]* warning' "$FAKE_REPORT"; then
    echo '✘ Validation failed (--strict treats warnings as errors)'
    exit 1
fi
exit 0
"""


def validate(text, error=False):
    func = re.search(r"^validate_plugin\(\) \{.*?^\}$", GATE.read_text(encoding="utf-8"), re.S | re.M)
    if not func:
        raise AssertionError("scripts/gate.sh has no validate_plugin function")
    with tempfile.TemporaryDirectory() as tmp:
        claude = Path(tmp, "claude")
        claude.write_text(FAKE, encoding="utf-8")
        claude.chmod(claude.stat().st_mode | stat.S_IEXEC)
        Path(tmp, "report").write_text(text, encoding="utf-8")
        env = {**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
               "FAKE_REPORT": f"{tmp}/report", "FAKE_ERROR": "1" if error else ""}
        return subprocess.run(["bash", "-c", func.group(0) + "\nvalidate_plugin ."],
                              env=env, capture_output=True, text=True).returncode


class ValidatePlugin(unittest.TestCase):
    def test_no_warning_passes(self):
        self.assertEqual(validate(report()), 0)

    def test_bin_warning_alone_passes(self):
        self.assertEqual(validate(report(BIN)), 0)

    def test_directory_warning_does_not_count(self):
        self.assertEqual(validate(report(BIN, directory=True)), 0)

    def test_another_warning_fails(self):
        self.assertEqual(validate(report(OTHER)), 1)

    def test_another_warning_next_to_the_bin_one_fails(self):
        self.assertEqual(validate(report(BIN, OTHER)), 1)

    def test_a_validation_error_fails(self):
        self.assertEqual(validate(report(BIN), error=True), 1)


if __name__ == "__main__":
    unittest.main()
