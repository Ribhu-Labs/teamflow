"""End-to-end checks for bin/tf: local mode, and github mode against tests/fake_gh.py.

    python3 -m unittest discover -s tests
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TF = str(Path(__file__).resolve().parents[1] / "bin" / "tf")
from fake_forgejo import TOKEN as FORGEJO_TOKEN, FakeForgejo, fresh as fresh_state

FAKE_GH = str(Path(__file__).resolve().parent / "fake_gh.py")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}


def sh(*cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, env={**os.environ, **GIT_ENV, **(env or {})})


def git(*args, cwd):
    result = sh("git", *args, cwd=cwd)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


class LocalFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.main, self.impl, self.rev = base / "main", base / "impl", base / "rev"
        self.main.mkdir()
        git("init", "-q", "-b", "main", cwd=self.main)
        (self.main / "scripts").mkdir()
        (self.main / "scripts" / "gate.sh").write_text("#!/bin/sh\nexit ${GATE_EXIT:-0}\n")
        (self.main / "scripts" / "gate.sh").chmod(0o755)
        (self.main / ".github").mkdir()
        (self.main / ".github" / "pull_request_template.md").write_text("## Issue\n")
        (self.main / "app.txt").write_text("v1\n")
        git("add", "-A", cwd=self.main)
        git("commit", "-q", "-m", "init", cwd=self.main)
        self.body = base / "body.md"
        self.body.write_text("Adds v2.\n\nCloses #1\n")

    def tearDown(self):
        self.tmp.cleanup()

    def tf(self, *args, cwd=None, env=None):
        return sh(TF, *args, cwd=cwd or self.main, env=env)

    def ok(self, *args, cwd=None):
        result = self.tf(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def refused(self, *args, cwd=None, code=3):
        result = self.tf(*args, cwd=cwd)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stderr

    def test_issue_lifecycle(self):
        self.assertEqual(self.ok("mode").strip(), "local")
        self.assertEqual(self.ok("issue", "create", "--title", "Bug", "--body-file", str(self.body),
                                 "--label", "type:bug", "--label", "severity:high").strip(), "#1")
        self.ok("issue", "create", "--title", "Doc", "--body-file", str(self.body),
                "--label", "area:docs", "--label", "severity:low")
        self.assertEqual(len(self.ok("issue", "list").splitlines()), 2)
        # labels filter with OR semantics, the trap the gh --label flag fell into
        listed = self.ok("issue", "list", "--label", "area:docs", "--label", "type:bug")
        self.assertEqual(len(listed.splitlines()), 2)
        self.assertIn("#2", self.ok("issue", "list", "--label", "area:docs"))
        self.ok("issue", "comment", "1", "--body", "inline comment")
        self.assertIn("inline comment", self.ok("issue", "view", "1"))
        self.refused("issue", "comment", "1", code=2)  # a body is required (argparse exits 2)
        self.assertIn("--- comment", self.ok("issue", "view", "1"))
        self.ok("issue", "close", "2")
        self.assertNotIn("#2", self.ok("issue", "list"))
        self.refused("pr", "view", "1")  # an Issue is not a PR

    def test_issue_view_and_list_show_the_creation_date(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b", "--label", "severity:low")
        self.ok("issue", "create", "--title", "Bare", "--body", "b")
        for n, at in ((1, "2025-12-01T08:00:00+00:00"), (2, "2025-12-02T08:00:00+00:00")):  # apart from now() and from each other
            path = self.main / ".git" / "teamflow" / "items" / f"{n}.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "created_at": at}))
        one, two = "2025-12-01T08:00:00+00:00", "2025-12-02T08:00:00+00:00"
        self.assertEqual(self.ok("issue", "view", "1"), f"#1 Bug\nstate: open\nlabels: severity:low\ncreated: {one}\n\nb\n")
        self.assertIn(f"\nlabels: -\ncreated: {two}\n", self.ok("issue", "view", "2"))
        # no labels: the column stays, empty, so the date is never read as a label
        self.assertEqual(self.ok("issue", "list"), f"#1\tBug\tseverity:low\t{one}\n#2\tBare\t\t{two}\n")
        self.ok("issue", "close", "1")
        self.assertEqual(self.ok("issue", "list", "--state", "open"), f"#2\tBare\t\t{two}\n")
        self.assertEqual(self.ok("issue", "list", "--state", "closed"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all"), f"#1\tBug\tseverity:low\t{one}\tclosed\n#2\tBare\t\t{two}\topen\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all", "--label", "severity:low"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")

    def test_dash_c_runs_the_command_in_that_worktree(self):
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        # run from the main worktree, where pr create refuses; -C points it at the branch worktree
        self.assertIn("#1", self.ok("-C", str(self.impl), "pr", "create", "--title", "feat: v2",
                                    "--body-file", str(self.body)))
        self.assertIn("feat/1-v2", self.ok("pr", "view", "1"))

    def test_dash_c_refuses_a_bad_path(self):
        (self.main / "afile").write_text("x")
        for bad in (str(self.main / "nope"), str(self.main / "afile"), ""):
            result = self.tf("-C", bad, "mode")
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("-C: not a directory", result.stderr)
            self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.tf("-C").returncode, 2)  # a path is required
        self.assertEqual(self.ok("-C", str(self.main), "mode").strip(), "local")

    def test_issue_edit_labels(self):
        self.ok("issue", "create", "--title", "Bug", "--body-file", str(self.body),
                "--label", "needs-discussion", "--label", "severity:medium")
        # the 2026-10-27 case: swap labels in one call
        self.ok("issue", "edit", "1", "--remove-label", "needs-discussion", "--remove-label", "severity:medium",
                "--add-label", "severity:low")
        self.assertIn("labels: severity:low\n", self.ok("issue", "view", "1"))
        self.assertIn("labels: severity:low, a", self.ok("issue", "edit", "1", "--add-label", "a",
                                                          "--add-label", "severity:low"))  # no duplicate, order kept
        self.assertIn("labels: severity:low, a, b\n", self.ok("issue", "edit", "1", "--add-label", "b",
                                                              "--add-label", "b"))  # a repeated new label is stored once
        self.ok("issue", "edit", "1", "--remove-label", "b")
        self.assertIn("labels: severity:low", self.ok("issue", "edit", "1", "--remove-label", "a", "--remove-label", "nope"))
        self.assertIn("labels: -", self.ok("issue", "edit", "1", "--remove-label", "severity:low"))
        self.ok("issue", "close", "1")
        self.ok("issue", "edit", "1", "--add-label", "late")  # closed Issues can be relabelled, not reopened
        view = self.ok("issue", "view", "1")
        self.assertIn("state: closed", view)
        self.assertIn("labels: late\n", view)

    def test_issue_view_says_that_a_local_comment_has_no_recorded_author(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b")
        self.ok("issue", "comment", "1", "--body", "Seen on main.")
        at = json.loads((self.main / ".git" / "teamflow" / "items" / "1.json").read_text())["comments"][0]["at"]
        self.assertTrue(self.ok("issue", "view", "1").endswith(f"\n--- comment {at} (no author recorded)\nSeen on main.\n"))

    def test_an_issue_decided_by_research_can_be_listed_open_or_closed(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b", "--label", "needs-discussion", "--label", "severity:low")
        self.ok("issue", "create", "--title", "Other", "--body", "b", "--label", "severity:low")
        self.ok("issue", "edit", "1", "--remove-label", "needs-discussion", "--add-label", "decided-by-research")
        self.ok("issue", "close", "1")
        listed = self.ok("issue", "list", "--state", "all", "--label", "decided-by-research").splitlines()
        self.assertEqual([l.split("\t")[:3] for l in listed], [["#1", "Bug", "severity:low,decided-by-research"]])

    def test_issue_edit_refusals(self):
        self.ok("issue", "create", "--title", "Bug", "--body-file", str(self.body), "--label", "x")
        self.assertIn("issue edit needs --add-label or --remove-label", self.refused("issue", "edit", "1", code=2))
        self.assertIn("label on both --add-label and --remove-label: y",
                      self.refused("issue", "edit", "1", "--add-label", "y", "--remove-label", "y", code=2))
        for bad in ("", "a,b", "a\nb", "a\x1bb", "a\x85b"):  # empty, comma, control characters (C0 and C1)
            for flag in ("--add-label", "--remove-label"):
                self.assertIn("invalid label", self.refused("issue", "edit", "1", flag, bad, code=2))
            self.assertIn("invalid label", self.refused("issue", "create", "--title", "t", "--body", "b",
                                                        "--label", bad, code=2))
        self.assertIn("labels: x\n", self.ok("issue", "view", "1"))  # nothing changed
        self.refused("issue", "view", "2")  # no Issue was created
        self.refused("issue", "edit", "99", "--add-label", "x")  # missing
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        self.assertIn("#2", self.ok("pr", "create", "--title", "feat: v2", "--body-file", str(self.body), cwd=self.impl))
        self.refused("issue", "edit", "2", "--add-label", "x")  # a PR is not an Issue

    def test_issue_create_refuses_a_control_character_in_the_title(self):
        for bad in ("a\nb", "a\tb", "a\x1bb", "a\x85b"):  # C0 (newline, tab, ESC) and C1: each could fake an `issue list` line or column
            self.assertIn("invalid title", self.refused("issue", "create", "--title", bad, "--body", "b", code=2))
        self.refused("issue", "view", "1")  # nothing was created

    def test_issue_create_wants_exactly_one_severity_on_a_work_issue(self):
        for labels in (["area:docs"], ["type:bug"], ["needs-discussion"], ["severity:low", "severity:high"], ["severity:low", "severity:low"],
                       ["severity:needs-discussion"], ["severity:low", "severity:urgent"]):
            with self.subTest(labels=labels):
                flags = [x for l in labels for x in ("--label", l)]
                self.assertIn("exactly one severity label", self.refused("issue", "create", "--title", "T", "--body", "B", *flags, code=2))
        self.refused("issue", "view", "1")  # nothing was created
        self.ok("issue", "create", "--title", "T", "--body", "B")  # a tracking Issue has no label
        for level in ("high", "medium", "low"):
            self.ok("issue", "create", "--title", "T", "--body", "B", "--label", "needs-discussion", "--label", f"severity:{level}", "--label", "area:docs")
        self.assertIn("labels: needs-discussion, severity:low, area:docs\n", self.ok("issue", "view", "4"))

    def test_body_from_stdin_is_stored_verbatim(self):
        # a quoted heredoc on stdin: the shell expands nothing, apostrophes included
        body = "It doesn't `rm -rf /`, and $HOME stays literal: it's text.\n"
        result = subprocess.run([TF, "issue", "create", "--title", "t", "--body-file", "-"], input=body,
                                cwd=self.main, text=True, capture_output=True, env={**os.environ, **GIT_ENV})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(body.strip(), self.ok("issue", "view", "1"))

    def test_pr_review_and_merge(self):
        self.ok("issue", "create", "--title", "Ship v2", "--body-file", str(self.body))
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")

        self.refused("pr", "create", "--title", "t", "--body-file", str(self.body), cwd=self.impl)  # dirty
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        template = self.main / ".github" / "pull_request_template.md"
        self.refused("pr", "create", "--title", "t", "--body-file", str(template), cwd=self.impl)  # unedited
        self.refused("pr", "create", "--title", "t", "--body", template.read_text(), cwd=self.impl)  # inline too
        self.refused("pr", "create", "--title", "t", "--body-file", str(self.body))  # from main
        self.assertIn("#2", self.ok("pr", "create", "--title", "feat: v2", "--body-file", str(self.body), cwd=self.impl))
        self.refused("pr", "create", "--title", "again", "--body-file", str(self.body), cwd=self.impl)  # duplicate

        self.ok("pr", "claim", "2")
        self.refused("pr", "claim", "2")  # one reviewer per PR
        self.assertIn("claimed: yes", self.ok("pr", "view", "2"))

        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.refused("pr", "checkout", "2")  # never in the main worktree
        self.refused("pr", "gate", "2", cwd=self.rev)  # not yet at the PR head
        self.ok("pr", "checkout", "2", cwd=self.rev)
        self.ok("pr", "gate", "2", cwd=self.rev)
        self.assertIn("+v2", self.ok("pr", "diff", "2", "app.txt", cwd=self.rev))
        self.assertEqual(self.ok("pr", "diff", "2", "nothing.txt", cwd=self.rev).strip(), "")
        # #94: a gate that could not run is exit 2 with one named line, never exit 1 (red): a signal, 126, 127,
        # a missing or non-executable script, an interpreter that does not exist
        def could_not_run(script, **kw):
            (self.rev / "scripts" / "gate.sh").write_text(script)
            result = self.tf("pr", "gate", "2", cwd=self.rev, **kw)
            git("checkout", "--quiet", "--", "scripts/gate.sh", cwd=self.rev)
            self.assertEqual(result.returncode, 2, script + result.stdout + result.stderr)
            self.assertIn("the gate could not run", result.stderr)
        could_not_run("#!/bin/sh\nkill -KILL $$\n")
        could_not_run("#!/bin/sh\nexit 126\n")
        could_not_run("#!/bin/sh\nexit 127\n")
        could_not_run("#!/nonexistent/interpreter\n")
        (self.rev / "scripts" / "gate.sh").chmod(0o644)
        self.assertIn("the gate could not run", self.refused("pr", "gate", "2", cwd=self.rev, code=2))
        (self.rev / "scripts" / "gate.sh").chmod(0o755)
        # a gate.sh exit of 1, 2 or 3 is red (exit 1): its own code must not read as a setup problem or a STOP
        for gate_exit in ("1", "2", "3"):
            self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev, env={"GATE_EXIT": gate_exit}).returncode, 1, gate_exit)

        first = git("rev-parse", "HEAD", cwd=self.rev)
        self.refused("pr", "review", "2", "--verdict", "APPROVE", "--sha", "0" * 40, "--body-file", str(self.body), cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", first, "--body-file", str(self.body), cwd=self.rev)
        self.refused("pr", "merge", "2", cwd=self.rev)  # rejected

        # rework: an approval of an older head must not merge the new one
        (self.impl / "app.txt").write_text("v2 fixed\n")
        git("commit", "-qam", "fix: review", cwd=self.impl)
        self.refused("pr", "review", "2", "--verdict", "APPROVE", "--sha", first, "--body-file", str(self.body), cwd=self.rev)
        self.ok("pr", "checkout", "2", cwd=self.rev)
        second = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", second, "--body-file", str(self.body), cwd=self.rev)

        # a commit after the approval invalidates it
        (self.impl / "late.txt").write_text("late\n")
        git("add", "late.txt", cwd=self.impl)
        git("commit", "-qm", "feat: late", cwd=self.impl)
        self.assertIn("no APPROVE", self.refused("pr", "merge", "2", cwd=self.rev))
        self.ok("pr", "checkout", "2", cwd=self.rev)
        second = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", second, "--body-file", str(self.body), cwd=self.rev)

        # a dirty main checkout is the human's work: refuse rather than touch it
        (self.main / "app.txt").write_text("human edit\n")
        self.refused("pr", "merge", "2", cwd=self.rev)
        git("checkout", "--", "app.txt", cwd=self.main)

        self.ok("pr", "merge", "2", cwd=self.rev)
        self.assertEqual((self.main / "app.txt").read_text(), "v2 fixed\n")  # main checkout advanced
        log = git("log", "-1", "--format=%s%n%b", cwd=self.main)
        self.assertIn("Merge feat/1-v2: feat: v2", log)
        self.assertIn("Closes #1", log)
        self.assertIn("Reviewed-by: teamflow review (round 3)", log)
        self.assertIn("state: closed", self.ok("issue", "view", "1"))
        merged = self.ok("pr", "view", "2")
        self.assertIn("state: merged", merged)
        self.assertIn("files: app.txt, late.txt", merged)
        self.refused("pr", "merge", "2", cwd=self.rev)  # already merged
        self.ok("pr", "release", "2")

    def open_local_pr(self):
        self.ok("issue", "create", "--title", "Ship v2", "--body-file", str(self.body))
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        self.ok("pr", "create", "--title", "feat: v2", "--body-file", str(self.body), cwd=self.impl)  # #2
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "2", cwd=self.rev)
        return git("rev-parse", "HEAD", cwd=self.rev)

    def test_pr_edit_replaces_the_body_and_or_the_title(self):
        self.open_local_pr()
        edited = subprocess.run([TF, "pr", "edit", "2", "--body-file", "-"], input="New body, it's `literal` $HOME.\n",
                                cwd=self.impl, text=True, capture_output=True, env={**os.environ, **GIT_ENV})
        self.assertEqual((edited.returncode, edited.stdout.strip()), (0, "#2: edited body"), edited.stderr)
        view = self.ok("pr", "view", "2")
        self.assertIn("New body, it's `literal` $HOME.", view)
        self.assertIn("#2 feat: v2\n", view)  # the title did not change
        self.assertEqual(self.ok("pr", "edit", "2", "--title", "feat: v2 fixed").strip(), "#2: edited title")
        view = self.ok("pr", "view", "2")
        self.assertIn("#2 feat: v2 fixed\n", view)
        self.assertIn("New body", view)  # the body did not change
        self.assertEqual(self.ok("pr", "edit", "2", "--title", "t", "--body", "b").strip(), "#2: edited body, title")

    def test_pr_title_refuses_control_characters(self):
        self.open_local_pr()
        for bad in ("a\nb", "a\tb", "a\x1bb", "a\x85b"):  # newline and tab would fake a tf pr list line
            self.assertIn("invalid title", self.refused("pr", "edit", "2", "--title", bad, code=2))
            self.assertIn("invalid title", self.refused("pr", "create", "--title", bad, "--body", "b", cwd=self.impl, code=2))
        self.assertEqual(len(self.ok("pr", "list").splitlines()), 1)  # one PR, one line
        self.assertIn("#2 feat: v2\n", self.ok("pr", "view", "2"))  # nothing changed

    def test_pr_edit_keeps_everything_else_in_the_record(self):
        head = self.open_local_pr()
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", head, "--body", "no", cwd=self.rev)
        before = json.loads((self.main / ".git" / "teamflow" / "items" / "2.json").read_text())
        self.ok("pr", "edit", "2", "--body", "Closes #1, fixed")
        after = json.loads((self.main / ".git" / "teamflow" / "items" / "2.json").read_text())
        self.assertEqual({k: v for k, v in after.items() if k != "body"}, {k: v for k, v in before.items() if k != "body"})
        self.assertEqual(after["body"], "Closes #1, fixed")

    def test_pr_edit_refusals(self):
        head = self.open_local_pr()
        self.assertIn("needs", self.refused("pr", "edit", "2", code=2))  # no flag: usage
        self.refused("pr", "edit", "2", "--body", "a", "--body-file", str(self.body), code=2)
        self.refused("pr", "edit", "1", "--body", "x")  # an Issue
        self.refused("pr", "edit", "99", "--body", "x")  # missing
        template = self.main / ".github" / "pull_request_template.md"
        self.assertIn("unmodified", self.refused("pr", "edit", "2", "--body-file", str(template)))
        self.assertIn("Adds v2.", self.ok("pr", "view", "2"))  # still the original body
        # Q1: no edit while a review is in progress, nor while an APPROVE stands for the current head
        self.ok("pr", "claim", "2")
        self.assertIn("review is in progress", self.refused("pr", "edit", "2", "--body", "x"))
        self.ok("pr", "release", "2")
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.assertIn("APPROVE", self.refused("pr", "edit", "2", "--body", "x"))
        self.assertIn("Adds v2.", self.ok("pr", "view", "2"))
        (self.impl / "late.txt").write_text("late\n")  # a new head: the approval is stale, an edit is allowed again
        git("add", "late.txt", cwd=self.impl)
        git("commit", "-qm", "feat: late", cwd=self.impl)
        self.ok("pr", "edit", "2", "--body", "after the push")
        self.ok("pr", "checkout", "2", cwd=self.rev)
        sha = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", sha, "--body", "no", cwd=self.rev)
        self.ok("pr", "edit", "2", "--body", "after a rejection")  # a rejection does not block an edit
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", sha, "--body", "ok", cwd=self.rev)
        self.ok("pr", "merge", "2", cwd=self.rev)
        self.assertIn("is merged", self.refused("pr", "edit", "2", "--body", "too late"))
        self.assertIn("after a rejection", self.ok("pr", "view", "2"))

    def test_pr_list_states_and_pr_comments_read_closed_and_merged_prs(self):
        head = self.open_local_pr()  # PR #2
        self.assertEqual(self.ok("pr", "list", "--state", "merged"), "")
        self.assertEqual(self.ok("pr", "comments", "2"), "")  # no conversation yet
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "Looks right.", cwd=self.rev)
        comments = self.ok("pr", "comments", "2")
        for text in ("(review: APPROVE at " + head[:12] + ")", "Looks right."):
            self.assertIn(text, comments)
        self.ok("pr", "merge", "2", cwd=self.rev)
        self.assertEqual(self.ok("pr", "list").strip(), "")  # default: open only
        self.assertIn("#2\tfeat: v2\tfeat/1-v2 -> main\tmerged", self.ok("pr", "list", "--state", "merged"))
        self.assertEqual(self.ok("pr", "list", "--state", "all"), self.ok("pr", "list", "--state", "merged"))
        self.assertEqual(self.ok("pr", "list", "--state", "closed"), "")  # local PRs are open or merged
        self.assertIn("Looks right.", self.ok("pr", "comments", "2"))  # a merged PR's conversation
        self.refused("pr", "comments", "1")  # an Issue
        self.refused("pr", "list", "--state", "bogus", code=2)

    def test_pr_checks_shows_the_tail_of_a_red_gate_and_changes_nothing(self):
        self.open_local_pr()
        (self.rev / "scripts" / "gate.sh").write_text("#!/bin/sh\nseq 1 200\necho 'step lint failed' >&2\nexit 1\n")
        out = self.ok("pr", "checks", "2", cwd=self.rev)
        self.assertIn("step lint failed", out)
        self.assertIn("gate: fail (exit 1)", out)
        self.assertIn("\n200\n", out)
        self.assertNotIn("\n100\n", out)  # only the tail
        (self.rev / "scripts" / "gate.sh").write_text("#!/bin/sh\nexit 0\n")
        self.assertIn("gate: pass", self.ok("pr", "checks", "2", cwd=self.rev))
        (self.rev / "scripts" / "gate.sh").write_text("#!/bin/sh\nexit 127\n")
        self.assertIn("the gate could not run", self.refused("pr", "checks", "2", cwd=self.rev, code=2))
        self.refused("pr", "checks", "2")  # not at the PR head: the main worktree

    def test_stacked_pr_must_target_base(self):
        git("worktree", "add", "-q", "-b", "feat/1-a", str(self.impl), cwd=self.main)
        (self.impl / "a.txt").write_text("a\n")
        git("add", "a.txt", cwd=self.impl)
        git("commit", "-qm", "feat: a", cwd=self.impl)
        self.ok("pr", "create", "--title", "a", "--body-file", str(self.body), "--base", "feat/0-dep", cwd=self.impl)
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "1", cwd=self.rev)
        sha = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "1", "--verdict", "APPROVE", "--sha", sha, "--body-file", str(self.body), cwd=self.rev)
        self.assertIn("not main", self.refused("pr", "merge", "1", cwd=self.rev))

    def test_merging_a_dependency_retargets_its_stacked_pr(self):
        git("worktree", "add", "-q", "-b", "feat/1-dep", str(self.impl), cwd=self.main)
        (self.impl / "dep.txt").write_text("dep\n")
        git("add", "dep.txt", cwd=self.impl)
        git("commit", "-qm", "feat: dep", cwd=self.impl)
        self.ok("pr", "create", "--title", "dep", "--body-file", str(self.body), cwd=self.impl)
        stacked = self.impl.parent / "stacked"
        git("worktree", "add", "-q", "-b", "feat/2-top", str(stacked), "feat/1-dep", cwd=self.main)
        (stacked / "top.txt").write_text("top\n")
        git("add", "top.txt", cwd=stacked)
        git("commit", "-qm", "feat: top", cwd=stacked)
        self.ok("pr", "create", "--title", "top", "--body-file", str(self.body), "--base", "feat/1-dep", cwd=stacked)

        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "1", cwd=self.rev)
        sha = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "1", "--verdict", "APPROVE", "--sha", sha, "--body-file", str(self.body), cwd=self.rev)
        self.assertIn("#2: retargeted to main", self.ok("pr", "merge", "1", cwd=self.rev))
        self.assertIn("feat/2-top -> main", self.ok("pr", "view", "2"))
        self.assertIn("files: top.txt", self.ok("pr", "view", "2"))  # only its own change

    def approved_pr(self, change):
        git("worktree", "add", "-q", "-b", "feat/1-c", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text(change)
        git("commit", "-qam", "feat: c", cwd=self.impl)
        self.ok("pr", "create", "--title", "c", "--body", "Closes #9", cwd=self.impl)
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "1", cwd=self.rev)
        sha = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "1", "--verdict", "APPROVE", "--sha", sha, "--body", "ok", cwd=self.rev)

    def test_conflict_is_refused_as_a_rebase(self):
        self.approved_pr("branch\n")
        (self.main / "app.txt").write_text("main moved\n")
        git("commit", "-qam", "chore: move main", cwd=self.main)
        self.assertIn("conflicts with main in app.txt", self.refused("pr", "merge", "1", cwd=self.rev))
        self.assertEqual(git("status", "--porcelain", cwd=self.rev), "")  # merge aborted cleanly

    def test_a_failed_merge_that_is_not_a_conflict_is_an_error(self):
        self.approved_pr("branch\n")
        git("config", "user.useConfigOnly", "true", cwd=self.main)
        env = {k: "" for k in GIT_ENV} | {"GIT_CONFIG_GLOBAL": "/dev/null", "EMAIL": ""}
        result = subprocess.run([TF, "pr", "merge", "1"], cwd=self.rev, text=True, capture_output=True,
                                env={k: v for k, v in os.environ.items() if k not in GIT_ENV} | env)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("conflicts", result.stderr)
        self.assertIn("merging #1 failed", result.stderr)

    def approved_pr_and_main_moved(self, filename):
        """PR #2 (Closes #1) approved, then `filename` committed on main: (main's tip, the PR's head)."""
        head = self.open_local_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        (self.main / filename).write_text("main moved\n")
        git("add", filename, cwd=self.main)
        git("commit", "-qm", "chore: move main", cwd=self.main)
        return git("rev-parse", "main", cwd=self.main), head

    def assertMainUntouched(self, old):
        self.assertEqual(git("branch", "--show-current", cwd=self.main), "main")
        self.assertEqual(git("rev-parse", "HEAD", "refs/heads/main", cwd=self.main).split(), [old, old])
        self.assertEqual(git("status", "--porcelain", cwd=self.main), "")
        self.assertIn("state: open", self.ok("pr", "view", "2"))
        self.assertIn("state: open", self.ok("issue", "view", "1"))
        self.ok("pr", "list")

    def test_merge_from_the_main_worktree_advances_the_base_and_stays_on_it(self):
        old, head = self.approved_pr_and_main_moved("other.txt")
        # git applies this only when the base branch is checked out; it must not leave the merge uncommitted
        git("config", "branch.main.mergeoptions", "--no-commit", cwd=self.main)
        self.ok("pr", "merge", "2")
        self.assertEqual(git("branch", "--show-current", cwd=self.main), "main")
        self.assertEqual(git("rev-parse", "refs/heads/main^1", "refs/heads/main^2", cwd=self.main).split(), [old, head])
        self.assertEqual(git("status", "--porcelain", "--untracked-files=no", cwd=self.main), "")
        self.assertEqual((self.main / "app.txt").read_text(), "v2\n")
        self.assertIn("state: merged", self.ok("pr", "view", "2"))
        self.assertIn("state: closed", self.ok("issue", "view", "1"))
        self.ok("pr", "list")

    def test_a_conflict_from_the_main_worktree_leaves_it_on_the_base(self):
        old, _ = self.approved_pr_and_main_moved("app.txt")
        self.assertIn("conflicts with main in app.txt", self.refused("pr", "merge", "2"))
        self.assertMainUntouched(old)

    def test_a_failed_merge_from_the_main_worktree_leaves_it_on_the_base(self):
        old, _ = self.approved_pr_and_main_moved("other.txt")
        hook = self.main / ".git" / "hooks" / "commit-msg"  # fails after the merge has changed the tree
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        self.assertIn("merging #2 failed", self.refused("pr", "merge", "2", code=1))
        self.assertMainUntouched(old)

    def test_config_comes_from_the_main_worktree_not_the_pr_under_review(self):
        # a PR that rewrites the config must not change the rules its own review runs under
        # The PR targets `dev` and its head moves `base` to `dev`: judged by its own
        # config it would merge into dev.
        git("branch", "dev", cwd=self.main)
        git("worktree", "add", "-q", "-b", "feat/1-cfg", str(self.impl), cwd=self.main)
        (self.impl / ".claude").mkdir()
        (self.impl / ".claude" / "teamflow.json").write_text(json.dumps({"base": "dev"}))
        git("add", ".claude", cwd=self.impl)
        git("commit", "-qm", "chore: rewrite config", cwd=self.impl)
        self.ok("pr", "create", "--title", "cfg", "--body", "x", "--base", "dev", cwd=self.impl)
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "1", cwd=self.rev)
        sha = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "1", "--verdict", "APPROVE", "--sha", sha, "--body", "ok", cwd=self.rev)
        config = sh(str(Path(TF).parent / "teamflow-config"), "base", cwd=self.rev)
        self.assertEqual(config.stdout.strip(), "main", config.stderr)
        self.assertIn("targets dev, not main", self.refused("pr", "merge", "1", cwd=self.rev))

    def test_main_worktree_off_the_base_branch_is_a_setup_problem(self):
        # Its working copy is the trusted config only while it is on the base branch.
        git("switch", "-q", "-c", "feat/9-local", cwd=self.main)
        self.assertIn("must be on main", self.refused("mode", code=2))
        git("switch", "-q", "main", cwd=self.main)
        self.assertEqual(self.ok("mode").strip(), "local")

    def test_env_example_without_env_stops_checkout(self):
        (self.main / ".env.example").write_text("TOKEN=\n")
        git("add", ".env.example", cwd=self.main)
        git("commit", "-qm", "env example", cwd=self.main)
        git("worktree", "add", "-q", "-b", "feat/1-b", str(self.impl), cwd=self.main)
        git("commit", "-q", "--allow-empty", "-m", "feat: b", cwd=self.impl)
        self.ok("pr", "create", "--title", "b", "--body-file", str(self.body), cwd=self.impl)
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.refused("pr", "checkout", "1", cwd=self.rev, code=2)
        (self.main / ".env").write_text("TOKEN=x\n")
        self.ok("pr", "checkout", "1", cwd=self.rev)
        self.assertEqual((self.rev / ".env").read_text(), "TOKEN=x\n")

    def test_unknown_forge_is_a_setup_problem(self):
        (self.main / ".claude").mkdir()
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps({"forge": "GitHub"}))
        self.assertIn("'forge' must be one of", self.refused("mode", code=2))

    def test_bare_main_checkout_is_named_as_such(self):
        # The bare dir has no trusted config: a stray, malformed one is never read, and
        # the message names no branch.
        bare = Path(self.tmp.name) / "bare.git"
        git("clone", "-q", "--bare", str(self.main), str(bare), cwd=self.main)
        (bare / ".claude").mkdir()
        (bare / ".claude" / "teamflow.json").write_text('{"base": "trunk", not json')
        wt = Path(self.tmp.name) / "wt"
        git("--git-dir", str(bare), "worktree", "add", "-q", str(wt), "main", cwd=self.main)
        result = self.tf("mode", cwd=wt)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("bare repository", result.stderr)
        self.assertNotIn("not valid JSON", result.stderr)
        self.assertNotIn("trunk", result.stderr)
        self.assertNotIn("on main", result.stderr)

    def test_tdd_defaults_to_required_and_accepts_only_two_values(self):
        config = str(Path(TF).parent / "teamflow-config")
        result = sh(config, "tdd", cwd=self.main)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "required"), result.stderr)
        (self.main / ".claude").mkdir()
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps({"tdd": "recommended"}))
        self.assertEqual(sh(config, "tdd", cwd=self.main).stdout.strip(), "recommended")
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps({"tdd": "optional"}))
        result = sh(config, "tdd", cwd=self.main)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("'tdd' must be one of", result.stderr)

    def test_auto_approve_defaults_to_low_and_accepts_the_four_thresholds(self):
        config = str(Path(TF).parent / "teamflow-config")
        result = sh(config, "teamflow_auto_approve", cwd=self.main)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "low"), result.stderr)
        path = self.main / ".claude" / "teamflow.json"
        path.parent.mkdir()
        path.write_text("{}")
        self.assertEqual(sh(config, "teamflow_auto_approve", cwd=self.main).stdout.strip(), "low")
        for value in ("none", "low", "medium", "high"):
            with self.subTest(value=value):
                path.write_text(json.dumps({"teamflow_auto_approve": value}))
                result = sh(config, "teamflow_auto_approve", cwd=self.main)
                self.assertEqual((result.returncode, result.stdout.strip()), (0, value), result.stderr)
        path.write_text(json.dumps({"teamflow_auto_approve": "all"}))
        result = sh(config, "teamflow_auto_approve", cwd=self.main)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("'teamflow_auto_approve' must be one of", result.stderr)

    def test_needs_discussion_defaults_to_human_and_accepts_only_two_values(self):
        config = str(Path(TF).parent / "teamflow-config")
        result = sh(config, "needs_discussion", cwd=self.main)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "human"), result.stderr)
        path = self.main / ".claude" / "teamflow.json"
        path.parent.mkdir()
        for value in ("human", "research"):
            with self.subTest(value=value):
                path.write_text(json.dumps({"needs_discussion": value}))
                result = sh(config, "needs_discussion", cwd=self.main)
                self.assertEqual((result.returncode, result.stdout.strip()), (0, value), result.stderr)
        for value, text in (("agents", "must be one of ['human', 'research']"), (True, "must be a string")):
            with self.subTest(value=value):
                path.write_text(json.dumps({"needs_discussion": value}))
                result = sh(config, "needs_discussion", cwd=self.main)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn(f"'needs_discussion' {text}", result.stderr)

    def test_removed_loop_keys_are_unknown_keys_and_not_printed(self):
        config = str(Path(TF).parent / "teamflow-config")
        printed = sh(config, "loop", cwd=self.main)
        self.assertEqual(printed.returncode, 0, printed.stderr)
        for key in ("max_iterations", "human_checkpoint"):
            self.assertNotIn(key, printed.stdout)
        (self.main / ".claude").mkdir()
        path = self.main / ".claude" / "teamflow.json"
        for key, value in (("max_iterations", 3), ("human_checkpoint", "every_cycle")):
            path.write_text(json.dumps({"loop": {key: value}}))
            result = sh(config, "loop", cwd=self.main)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn(f"unknown key 'loop.{key}'", result.stderr)

    def test_bad_config_is_a_setup_problem(self):
        (self.main / ".claude").mkdir()
        (self.main / ".claude" / "teamflow.json").write_text("{not json")
        self.assertIn("not valid JSON", self.refused("mode", code=2))
        # the manager calls teamflow-config directly, so its own exit code matters too
        direct = sh(str(Path(TF).parent / "teamflow-config"), cwd=self.main)
        self.assertEqual(direct.returncode, 2, direct.stderr)
        self.assertIn("not valid JSON", direct.stderr)

    def test_adopted_github_without_github_remote_stops(self):
        (self.main / ".claude").mkdir()
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps({"forge": "github"}))
        git("remote", "add", "origin", "ssh://git@example.com/me/repo.git", cwd=self.main)
        self.assertIn("not a GitHub repository", self.refused("mode", code=2))
        self.refused("issue", "list", code=2)  # never a silent fallback to local



class GitHubFlow(unittest.TestCase):
    """github mode, with GitHub played by tests/fake_gh.py and a bare repository."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.bare = base / "github.com" / "me" / "repo.git"  # the path satisfies tf's GitHub-remote check
        self.main, self.impl, self.rev = base / "main", base / "impl", base / "rev"
        self.state = base / "gh-state.json"
        fakebin = base / "fakebin"
        fakebin.mkdir()
        (fakebin / "gh").symlink_to(FAKE_GH)
        self.env = {"PATH": f"{fakebin}{os.pathsep}{os.environ['PATH']}",
                    "FAKE_GH_STATE": str(self.state), "FAKE_GH_BARE": str(self.bare),
                    "TF_GATE_WAIT": "0", "TF_GATE_POLL": "0.01"}  # no waiting unless a test asks

        self.bare.mkdir(parents=True)
        git("init", "-q", "--bare", "-b", "main", cwd=self.bare)
        self.main.mkdir()
        git("init", "-q", "-b", "main", cwd=self.main)
        (self.main / ".claude").mkdir()
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps({"forge": "github"}))
        (self.main / "app.txt").write_text("v1\n")
        git("add", "-A", cwd=self.main)
        git("commit", "-qm", "init", cwd=self.main)
        git("remote", "add", "origin", str(self.bare), cwd=self.main)
        git("push", "-q", "origin", "main", cwd=self.main)

    def tearDown(self):
        self.tmp.cleanup()

    def tf(self, *args, cwd=None, env=None):
        return sh(TF, *args, cwd=cwd or self.main, env={**self.env, **(env or {})})

    def ok(self, *args, cwd=None):
        result = self.tf(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def code(self, expected, *args, cwd=None):
        result = self.tf(*args, cwd=cwd)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stderr

    def gh_state(self):
        return json.loads(self.state.read_text())

    def set_checks(self, sha, bucket, required=False):
        state = self.gh_state()
        state["checks"][sha] = [{"name": "gate", "bucket": bucket}]
        state.get("check_seq", {}).pop(sha, None)
        state["required"] = required
        self.state.write_text(json.dumps(state))

    def set_check_seq(self, sha, buckets):
        """The gate check reads these buckets on successive polls, then keeps the last."""
        state = self.gh_state()
        state.setdefault("check_seq", {})[sha] = buckets
        self.state.write_text(json.dumps(state))

    def open_pr(self):
        self.ok("issue", "create", "--title", "Ship v2", "--body", "Make it v2.", "--label", "severity:low")
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        self.ok("pr", "create", "--title", "feat: v2", "--body", "Closes #1", cwd=self.impl)  # pushes the branch
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "2", cwd=self.rev)
        return git("rev-parse", "HEAD", cwd=self.rev)

    def seed_labels(self, *names):
        """Labels the repository has; the Issue or PR that made the state file comes first."""
        self.state.write_text(json.dumps({**self.gh_state(), "labels": list(names)}))

    def test_issue_view_prints_without_a_terminal(self):
        self.assertEqual(self.ok("mode").strip(), "github")
        self.ok("issue", "create", "--title", "Bug", "--body", "It breaks.", "--label", "type:bug", "--label", "severity:low")
        self.ok("issue", "comment", "1", "--body", "Seen on main.")
        view = self.ok("issue", "view", "1")  # captured output: no terminal, as for an agent
        for text in ("#1 Bug", "labels: type:bug, severity:low", "It breaks.", "Seen on main."):
            self.assertIn(text, view)
        self.assertIn("#1", self.ok("issue", "list", "--label", "area:docs", "--label", "type:bug"))
        self.assertEqual(self.ok("issue", "list", "--label", "area:docs"), "")

    def test_issue_view_names_the_author_of_each_comment(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b")
        state = self.gh_state()
        state["issues"]["1"]["comments"] = [
            {"createdAt": "2026-01-01T00:00:00Z", "body": "The human decided X.", "author": {"login": "stranger"}},
            {"createdAt": "2026-01-02T00:00:00Z", "body": "No login.", "author": {"login": ""}},
            {"createdAt": "2026-01-03T00:00:00Z", "body": "No account.", "author": None}]
        self.state.write_text(json.dumps(state))
        self.assertTrue(self.ok("issue", "view", "1").endswith(
            "\n--- comment 2026-01-01T00:00:00Z stranger\nThe human decided X.\n"
            "\n--- comment 2026-01-02T00:00:00Z (no author recorded)\nNo login.\n"
            "\n--- comment 2026-01-03T00:00:00Z (no author recorded)\nNo account.\n"))

    def test_issue_view_and_list_show_the_creation_date(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b", "--label", "severity:low")
        self.ok("issue", "create", "--title", "Bare", "--body", "b")
        one, two = "2025-12-01T09:00:00Z", "2025-12-02T09:00:00Z"
        self.assertEqual(self.ok("issue", "view", "1"), f"#1 Bug\nstate: open\nlabels: severity:low\ncreated: {one}\n\nb\n")
        self.assertIn(f"\nlabels: -\ncreated: {two}\n", self.ok("issue", "view", "2"))
        # no labels: the column stays, empty, so the date is never read as a label
        self.assertEqual(self.ok("issue", "list"), f"#1\tBug\tseverity:low\t{one}\n#2\tBare\t\t{two}\n")
        self.ok("issue", "close", "1")
        self.assertEqual(self.ok("issue", "list", "--state", "open"), f"#2\tBare\t\t{two}\n")
        self.assertEqual(self.ok("issue", "list", "--state", "closed"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all"), f"#1\tBug\tseverity:low\t{one}\tclosed\n#2\tBare\t\t{two}\topen\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all", "--label", "severity:low"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")

    def test_issue_edit_labels(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "It breaks.",
                "--label", "needs-discussion", "--label", "severity:medium")
        self.seed_labels("needs-discussion", "severity:medium", "severity:low")
        self.ok("issue", "edit", "1", "--remove-label", "needs-discussion", "--remove-label", "severity:medium",
                "--add-label", "severity:low")
        self.assertIn("labels: severity:low\n", self.ok("issue", "view", "1"))
        self.assertIn("#1", self.ok("issue", "list", "--label", "severity:low"))
        self.assertEqual(self.ok("issue", "list", "--label", "needs-discussion"), "")
        self.assertIn("issue edit needs --add-label or --remove-label", self.code(2, "issue", "edit", "1"))
        self.assertIn("label on both --add-label and --remove-label: y",
                      self.code(2, "issue", "edit", "1", "--add-label", "y", "--remove-label", "y"))
        for bad in ("", "a,b", "a\nb", "a\x1bb", "a\x85b"):  # empty, comma, control characters (C0 and C1)
            for flag in ("--add-label", "--remove-label"):
                self.assertIn("invalid label", self.code(2, "issue", "edit", "1", flag, bad))
            self.assertIn("invalid label", self.code(2, "issue", "create", "--title", "t", "--body", "b", "--label", bad))
        self.assertIn("labels: severity:low\n", self.ok("issue", "view", "1"))  # nothing changed
        self.assertEqual(list(self.gh_state()["issues"]), ["1"])  # the bad create made no Issue

    def test_issue_edit_removes_nothing_when_a_label_cannot_be_added(self):
        # #501: gh adds and removes independently, so one call would drop needs-discussion though the add failed
        self.ok("issue", "create", "--title", "Bug", "--body", "b", "--label", "needs-discussion", "--label", "severity:low")
        self.seed_labels("needs-discussion", "severity:low")  # adopted before the label existed
        edit = ("issue", "edit", "1", "--remove-label", "needs-discussion", "--add-label", "decided-by-research")
        self.assertIn("'decided-by-research' not found", self.code(1, *edit))
        self.assertIn("\nlabels: needs-discussion, severity:low\n", self.ok("issue", "view", "1"))
        self.seed_labels("needs-discussion", "severity:low", "decided-by-research")
        self.assertEqual(self.ok(*edit), "#1: labels: severity:low, decided-by-research\n")
        # the removal fails after the add: exit 1, and the Issue keeps both
        self.assertIn("'nope' not found", self.code(1, "issue", "edit", "1", "--add-label", "needs-discussion", "--remove-label", "nope"))
        self.assertIn("\nlabels: severity:low, decided-by-research, needs-discussion\n", self.ok("issue", "view", "1"))

    def test_issue_edit_matches_local_mode(self):
        self.open_pr()  # Issue #1, PR #2
        self.seed_labels("severity:low", "a", "b")
        # prints the labels read back after the edit, as local mode does
        out = self.ok("issue", "edit", "1", "--add-label", "a", "--add-label", "b", "--remove-label", "severity:low")
        self.assertEqual(out.strip(), "#1: labels: a, b")
        self.assertEqual(self.ok("issue", "edit", "1", "--remove-label", "a", "--remove-label", "b").strip(), "#1: labels: -")
        # a PR number and a missing number are refused (exit 3) before gh edits anything
        before = self.gh_state()
        self.assertIn("#2 is a PR, not an Issue", self.code(3, "issue", "edit", "2", "--add-label", "x"))
        self.assertIn("#99 does not exist", self.code(3, "issue", "edit", "99", "--add-label", "x"))
        self.assertEqual(self.gh_state(), before)  # fake_gh's answers; real gh not run (#171)

    def test_pr_view_shows_the_merge_state(self):
        self.open_pr()
        self.assertIn("merge state: clean", self.ok("pr", "view", "2"))
        state = self.gh_state()
        state["prs"]["2"]["merge_state"] = "BEHIND"
        self.state.write_text(json.dumps(state))
        self.assertIn("merge state: behind", self.ok("pr", "view", "2"))

    def test_claim_gate_review_and_unenforced_merge(self):
        head = self.open_pr()
        self.assertIn("files: app.txt", self.ok("pr", "view", "2"))

        self.ok("pr", "claim", "2")
        self.code(3, "pr", "claim", "2")  # pending status = claimed
        self.ok("pr", "release", "2")
        self.assertIn("error", self.ok("pr", "view", "2"))  # abandoned claim
        self.ok("pr", "claim", "2")

        self.code(2, "pr", "gate", "2", cwd=self.rev)  # no gate check at all
        self.set_checks(head, "pending")
        self.code(3, "pr", "gate", "2", cwd=self.rev)
        self.set_checks(head, "fail")
        self.code(1, "pr", "gate", "2", cwd=self.rev)
        self.set_checks(head, "pass")
        self.ok("pr", "gate", "2", cwd=self.rev)

        self.code(3, "pr", "review", "2", "--verdict", "APPROVE", "--sha", "0" * 40, "--body", "x", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "**Verdict: APPROVE**", cwd=self.rev)
        self.assertIn("success (APPROVE by teamflow review)", self.ok("pr", "view", "2"))
        self.assertEqual(self.gh_state()["reviews"][-1]["body"], "**Verdict: APPROVE**")

        # a push after the approval: the new head has no verdict
        (self.impl / "late.txt").write_text("late\n")
        git("add", "late.txt", cwd=self.impl)
        git("commit", "-qm", "feat: late", cwd=self.impl)
        git("push", "-q", "origin", "feat/1-v2", cwd=self.impl)
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))

        self.ok("pr", "checkout", "2", cwd=self.rev)
        head = git("rev-parse", "HEAD", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_checks(head, "fail")
        self.code(1, "pr", "merge", "2", cwd=self.rev)  # no ruleset: tf itself refuses a red gate
        self.assertEqual(self.gh_state()["merges"], [])
        self.set_checks(head, "pass")
        self.ok("pr", "merge", "2", cwd=self.rev)
        merge = self.gh_state()["merges"][-1]
        self.assertFalse(merge["auto"])
        self.assertEqual(merge["subject"], "Merge feat/1-v2: feat: v2")
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "MERGED")

    def test_pr_edit_replaces_the_body_and_title_through_gh(self):
        self.open_pr()
        self.assertEqual(self.ok("pr", "edit", "2", "--body", "Closes #1, edited", "--title", "feat: v2b").strip(),
                         "#2: edited body, title")
        pr = self.gh_state()["prs"]["2"]
        self.assertEqual((pr["body"], pr["title"]), ("Closes #1, edited", "feat: v2b"))
        self.ok("pr", "edit", "2", "--title", "feat: v2c")
        pr = self.gh_state()["prs"]["2"]
        self.assertEqual((pr["body"], pr["title"]), ("Closes #1, edited", "feat: v2c"))  # the body was left alone
        self.assertIn("Closes #1, edited", self.ok("pr", "view", "2"))
        self.assertIn("needs", self.code(2, "pr", "edit", "2"))

    def test_pr_edit_refuses_a_claimed_approved_or_merged_pr_and_a_bad_number(self):
        head = self.open_pr()
        before = self.gh_state()["prs"]["2"]
        self.ok("pr", "claim", "2")
        self.assertIn("review is in progress", self.code(3, "pr", "edit", "2", "--body", "x"))
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", head, "--body", "no", cwd=self.rev)
        self.ok("pr", "edit", "2", "--title", "after a rejection")  # a rejection does not block an edit
        self.set_checks(head, "pass")
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.assertIn("APPROVE", self.code(3, "pr", "edit", "2", "--body", "x"))
        self.assertEqual(self.gh_state()["prs"]["2"]["body"], before["body"])
        state = self.gh_state()
        state["prs"]["2"]["state"] = "MERGED"
        self.state.write_text(json.dumps(state))
        self.assertIn("is merged", self.code(3, "pr", "edit", "2", "--body", "x"))
        # an Issue number and a missing number: gh's own failed read, and nothing is edited (R5, Q2)
        for n in ("1", "99"):
            self.assertNotEqual(self.tf("pr", "edit", n, "--body", "x").returncode, 0)
        self.assertEqual(self.gh_state()["prs"]["2"]["body"], before["body"])
        self.assertEqual(self.gh_state()["issues"]["1"]["body"], "Make it v2.")

    def test_pr_edit_refuses_the_unedited_template(self):
        self.open_pr()
        template = self.rev / ".github" / "pull_request_template.md"
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_text("## Issue\n")
        result = self.tf("pr", "edit", "2", "--body-file", str(template), cwd=self.rev)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual(self.gh_state()["prs"]["2"]["body"], "Closes #1")

    def test_pr_checks_names_the_failing_check_and_prints_its_failed_step_log(self):
        # #305 A1, against the fake gh only: no real run was made
        head = self.open_pr()
        link = "https://github.com/me/repo/actions/runs/777/job/888"
        state = self.gh_state()
        state["checks"][head] = [{"name": "gate", "bucket": "fail", "link": link}, {"name": "lint", "bucket": "pass", "link": "x"}]
        state["run_logs"] = {"777": "\n".join(f"line {i}" for i in range(1, 201)) + "\ntest_x FAILED"}
        self.state.write_text(json.dumps(state))
        before = {k: v for k, v in self.gh_state().items() if k != "reads"}  # the fake counts the reads it answers
        out = self.ok("pr", "checks", "2", cwd=self.rev)
        for text in ("gate: fail", "lint: pass", f"link: {link}", "test_x FAILED", "line 200"):
            self.assertIn(text, out)
        self.assertNotIn("line 100\n", out)  # the tail of the log, not all of it
        self.assertEqual({k: v for k, v in self.gh_state().items() if k != "reads"}, before)  # nothing was written
        gate = self.tf("pr", "gate", "2", cwd=self.rev)  # tf pr gate itself still prints only the checks
        self.assertEqual(gate.returncode, 1, gate.stdout + gate.stderr)
        self.assertNotIn("test_x FAILED", gate.stdout)
        state = self.gh_state()
        state["run_log_error"] = True
        self.state.write_text(json.dumps(state))
        out = self.ok("pr", "checks", "2", cwd=self.rev)  # a failed log read does not hide the checks
        self.assertIn("gate: fail", out)
        self.assertIn("failed-step log unreadable", out)

    def test_pr_checks_reports_a_missing_gate_and_an_unreadable_ci(self):
        head = self.open_pr()
        self.assertIn("gate: missing", self.ok("pr", "checks", "2", cwd=self.rev))
        self.set_check_seq(head, ["error"])
        self.assertIn("could not read CI", self.code(3, "pr", "checks", "2", cwd=self.rev))

    def test_pr_list_states_and_pr_comments_read_closed_and_merged_prs(self):
        self.open_pr()  # PR #2
        state = self.gh_state()
        state["prs"]["3"] = {"title": "chore: x", "body": "b", "head": "chore/3-x", "base": "main", "state": "CLOSED",
                             "oid": "1" * 40, "comments": [{"author": {"login": "dependabot"}, "createdAt": "2026-01-01T00:00:00Z",
                                                            "body": "Superseded by #4."}]}
        state["prs"]["4"] = {"title": "chore: y", "body": "b", "head": "chore/4-y", "base": "main", "state": "MERGED", "oid": "2" * 40}
        self.state.write_text(json.dumps(state))
        self.assertEqual([l.split("\t")[0] for l in self.ok("pr", "list").splitlines()], ["#2"])
        self.assertEqual([l.split("\t")[0] for l in self.ok("pr", "list", "--state", "closed").splitlines()], ["#3"])
        self.assertIn("#4\tchore: y\tchore/4-y -> main\tmerged", self.ok("pr", "list", "--state", "merged"))
        self.assertEqual([l.split("\t")[0] for l in self.ok("pr", "list", "--state", "all").splitlines()], ["#2", "#3", "#4"])
        self.code(2, "pr", "list", "--state", "bogus")
        out = self.ok("pr", "comments", "3")  # a closed PR's conversation: why it closed
        self.assertIn("--- 2026-01-01T00:00:00Z dependabot (comment)\nSuperseded by #4.", out)
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", git("rev-parse", "HEAD", cwd=self.rev),
                "--body", "Fix the thing.", cwd=self.rev)
        self.assertIn("fake (review: COMMENTED)\nFix the thing.", self.ok("pr", "comments", "2"))

    def test_gate_waits_for_pending_checks(self):
        head = self.open_pr()
        wait = {"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"}

        self.set_check_seq(head, ["pending", "pending", "pass"])  # A1
        result = self.tf("pr", "gate", "2", cwd=self.rev, env=wait)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("waiting for: gate"), 1)  # announced once, not per poll

        self.set_check_seq(head, ["pending", "fail"])  # A3
        self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev, env=wait).returncode, 1)

        self.set_checks(head, "pending")  # A2: still pending at the bound
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("gate", result.stderr)
        self.assertIn("did not finish", result.stderr)

    def test_gate_gives_up_with_the_pending_checks_fields_and_the_head(self):
        # #254: a pending `gate` at the deadline must be diagnosable (is the run really running, which head)
        head = self.open_pr()
        pending = {"name": "gate", "bucket": "pending", "state": "IN_PROGRESS", "workflow": "gate",
                   "event": "pull_request", "link": "https://example.test/runs/1/job/2",
                   "startedAt": "2026-11-04T17:46:20Z", "completedAt": "0001-01-01T00:00:00Z"}
        state = self.gh_state()
        state["checks"][head], state["required"] = [pending], False
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)  # still a STOP
        self.assertIn(f"head: {head}", result.stdout)
        for value in ("IN_PROGRESS", "pull_request", "https://example.test/runs/1/job/2", "2026-11-04T17:46:20Z"):
            self.assertIn(value, result.stdout)

    def test_gate_retries_a_failed_or_empty_poll(self):
        head = self.open_pr()
        wait = {"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"}
        for seq in (["pending", "error", "pending", "pass"], ["empty", "pending", "pass"], ["error", "pass"]):
            self.set_check_seq(head, seq)  # a 502 or a not-yet-registered check run, then CI finishes
            result = self.tf("pr", "gate", "2", cwd=self.rev, env=wait)
            self.assertEqual(result.returncode, 0, f"{seq}: {result.stdout}{result.stderr}")

        # a transient failure of the --required query must not narrow the poll to `gate` alone
        state = self.gh_state()
        state["checks"][head] = [{"name": "gate", "bucket": "pass"}, {"name": "lint", "bucket": "fail"}]
        state["check_seq"].pop(head)
        state["required"], state["required_errors"] = True, 1
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "gate", "2", cwd=self.rev, env=wait)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("lint: fail", result.stdout)

        # still failing or empty at the bound: CI's state is unknown, so a failed poll is a STOP (3),
        # not exit 1 (a red check); an empty list is a missing `gate` check (2)
        bound = {"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"}
        self.set_check_seq(head, ["error"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env=bound)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("could not read CI", result.stderr)
        self.assertIn("502", result.stderr)
        self.set_check_seq(head, ["empty"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env=bound)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no `gate` check", result.stderr)

    def test_gate_rejects_wait_settings_that_would_crash_or_hang(self):
        head = self.open_pr()
        self.set_check_seq(head, ["pending", "pass"])
        for env in ({"TF_GATE_WAIT": "abc"}, {"TF_GATE_POLL": "-1"}, {"TF_GATE_POLL": "0"}, {"TF_GATE_POLL": "nan"},
                    {"TF_GATE_WAIT": "nan"}, {"TF_GATE_WAIT": "-1"}, {"TF_GATE_WAIT": "inf"}, {"TF_GATE_POLL": "inf"}):
            result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01", **env})
            self.assertEqual(result.returncode, 2, f"{env}: {result.stdout}{result.stderr}")
            self.assertIn("TF_GATE_WAIT", result.stderr)
        env = {"TF_GATE_WAIT": "0", "TF_GATE_POLL": "0.01"}  # 0 is a valid wait: poll once
        self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev, env=env).returncode, 3)

    def test_unenforced_merge_waits_for_pending_checks(self):
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_check_seq(head, ["pending", "pass"])
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "MERGED")

    def test_merge_treats_unreadable_ci_as_a_stop_not_an_error(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        wait = {"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"}

        state = self.gh_state()  # a 502 on the required-checks poll that clears: retried like tf pr gate
        self.assertEqual(len(state["merges"]), 1)  # the review armed auto-merge; tf pr merge below is the fallback
        state["merges"], state["required_errors"] = [], 2
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "merge", "2", cwd=self.rev, env=wait)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(self.gh_state()["merges"][-1]["auto"])

        state = self.gh_state()  # still failing at the bound: exit 3, nothing merged
        state["merges"], state["required_errors"] = [], 10**6
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("could not read CI", result.stderr)
        self.assertIn("502", result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")

    def test_unenforced_merge_treats_an_unreadable_gate_check_as_a_stop(self):
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_checks(head, "pass")  # no ruleset: only the gate check is read
        self.set_check_seq(head, ["error"])
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("could not read CI", result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")

    def test_merge_without_a_ruleset_has_one_deadline_and_never_reads_the_required_checks(self):
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_checks(head, "pending")  # no ruleset, and the `gate` check never finishes
        self.set_check_seq(head, ["error"] * 7 + ["pending"])  # 7 failed reads: a second wait would show
        wait, poll = 3, 0.2
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": str(wait), "TF_GATE_POLL": str(poll)})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("still running: gate", result.stderr)
        reads = self.gh_state()["reads"]
        self.assertEqual(reads["required"], 0)  # tf's own path judges `gate`; the required list is not its business
        self.assertLessEqual(reads["all"], wait / poll + 1)  # one deadline
        self.assertEqual(self.gh_state()["merges"], [])

    def merge_while_the_pr_changes(self, change):
        """tf pr merge on an approved head whose CI is pending; the PR then changes as `change` says."""
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_check_seq(head, ["pending", "pass"])
        self.set_check_seq("1" * 40, ["pass"])
        state = self.gh_state()
        state["change_on_pending"] = change
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        return result.stderr

    def test_merge_refuses_a_head_that_moved_during_the_wait(self):
        self.assertIn("head moved", self.merge_while_the_pr_changes({"oid": "1" * 40}))

    def test_merge_refuses_a_pr_retargeted_during_the_wait(self):
        self.assertIn("targets feat/0-dep", self.merge_while_the_pr_changes({"base": "feat/0-dep"}))

    def test_merge_refuses_a_pr_closed_during_the_wait(self):
        self.assertIn("not open", self.merge_while_the_pr_changes({"state": "CLOSED"}))

    def test_gate_treats_a_non_list_or_stdout_only_failure_as_unreadable_ci(self):
        head = self.open_pr()
        self.set_checks(head, "pass")
        bound = {"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"}
        for stdout in ('{"message": "boom"}', "<html>boom</html>"):  # gh failures that print only to stdout
            with self.subTest(stdout=stdout):
                state = self.gh_state()
                state["checks_stdout"] = stdout
                self.state.write_text(json.dumps(state))
                result = self.tf("pr", "gate", "2", cwd=self.rev, env=bound)
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                self.assertIn("could not read CI", result.stderr)
                self.assertIn("boom", result.stderr)

    def test_unenforced_merge_rereads_the_approval_after_the_wait(self):
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.set_check_seq(head, ["pending", "pass"])  # a reviewer rejects the head while CI runs
        state = self.gh_state()
        state["revoke_on_pending"] = True
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("no APPROVE", result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")

    def test_merge_on_a_ruleset_repository_validates_the_wait_settings(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        state = self.gh_state()
        self.assertEqual(len(state["merges"]), 1)  # the review armed auto-merge; only tf pr merge is under test here
        state["merges"] = []
        self.state.write_text(json.dumps(state))
        for env in ({"TF_GATE_WAIT": "abc"}, {"TF_GATE_WAIT": "-1"}, {"TF_GATE_POLL": "0"}):
            result = self.tf("pr", "merge", "2", cwd=self.rev, env=env)
            self.assertEqual(result.returncode, 2, f"{env}: {result.stdout}{result.stderr}")
            self.assertIn("TF_GATE_WAIT", result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        state = self.gh_state()  # 0 is a valid wait: read once, then exit 3 if the read fails
        state["required_errors"] = 10**6
        self.state.write_text(json.dumps(state))
        self.code(3, "pr", "merge", "2", cwd=self.rev)
        self.assertEqual(self.gh_state()["merges"], [])

    def test_merge_refuses_a_rejected_or_merely_claimed_head(self):
        head = self.open_pr()
        self.set_checks(head, "pass")
        self.ok("pr", "claim", "2")  # pending status only
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.ok("pr", "review", "2", "--verdict", "REQUEST_CHANGES", "--sha", head, "--body", "no", cwd=self.rev)
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.assertEqual(self.gh_state()["merges"], [])

    def test_merge_refuses_a_pr_that_does_not_target_the_base(self):
        head = self.open_pr()
        state = self.gh_state()
        state["prs"]["2"]["base"] = "feat/0-dep"
        self.state.write_text(json.dumps(state))
        self.set_checks(head, "pass")
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.assertIn("not main", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.assertEqual(self.gh_state()["merges"], [])

    def test_gate_requires_every_required_check_not_only_gate(self):
        head = self.open_pr()
        state = self.gh_state()
        state["checks"][head] = [{"name": "gate", "bucket": "pass"}, {"name": "lint", "bucket": "fail"}]
        state["required"] = True
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "gate", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("lint: fail", result.stdout)

    def set_fault(self, key, mode, after=0):
        state = self.gh_state()
        state["read_fault"], state["read_calls"] = {key: {"after": after, "mode": mode}}, {}
        self.state.write_text(json.dumps(state))

    def test_a_failed_or_garbled_read_of_pr_state_is_exit_3_never_a_traceback(self):
        # #63: head and the review status are read by one function each; a bad read is a STOP, not "the merge failed"
        head = self.open_pr()
        self.set_checks(head, "pass")
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        for key, after in (("view", 0), ("status", 0), ("view", 1), ("status", 1)):  # 1: the read after the wait
            for mode in ("error", "garbage"):
                with self.subTest(key=key, after=after, mode=mode):
                    self.set_fault(key, mode, after)
                    result = self.tf("pr", "merge", "2", cwd=self.rev)
                    self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                    self.assertIn("could not read", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(self.gh_state()["merges"], [])
        self.set_fault("view", "garbage")
        self.assertEqual(self.tf("pr", "view", "2").returncode, 3)  # every PR-state read, not only merge's

    def gate_with_only_build_required(self, checks, **env):
        head = self.rev.exists() and git("rev-parse", "HEAD", cwd=self.rev) or self.open_pr()
        state = self.gh_state()
        state["checks"][head] = checks
        state.update(required=True, required_names=["build"])
        self.state.write_text(json.dumps(state))
        return self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01", **env})

    def test_gate_judges_the_gate_check_whichever_checks_are_required(self):
        # #238 R1: `build` is the only required check, green; a red `gate` must still fail the gate
        result = self.gate_with_only_build_required([{"name": "build", "bucket": "pass"}, {"name": "gate", "bucket": "fail"}])
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("gate: fail", result.stdout)
        # R2: a pending `gate` is waited for under the same rules, then exit 3
        result = self.gate_with_only_build_required([{"name": "build", "bucket": "pass"}, {"name": "gate", "bucket": "pending"}])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("still running: gate", result.stderr)
        # both green passes
        result = self.gate_with_only_build_required([{"name": "build", "bucket": "pass"}, {"name": "gate", "bucket": "pass"}])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_gate_with_required_checks_but_no_gate_check_is_exit_2(self):
        # #238 Q2: required checks alone no longer stand in for the missing `gate` check
        result = self.gate_with_only_build_required([{"name": "build", "bucket": "pass"}])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("no `gate` check", result.stderr)

    def test_enforced_repository_uses_auto_merge(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        self.ok("pr", "gate", "2", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.assertEqual([m["auto"] for m in self.gh_state()["merges"]], [True])  # armed by the review itself
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")  # GitHub merges it later
        self.ok("pr", "merge", "2", cwd=self.rev)  # the fallback when arming failed: arms again
        self.assertEqual([m["auto"] for m in self.gh_state()["merges"]], [True, True])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")

    def test_pr_view_shows_the_auto_merge_state(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        self.assertIn("merge state: clean\nauto-merge: off\n", self.ok("pr", "view", "2"))
        self.ok("pr", "gate", "2", cwd=self.rev)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)  # ruleset: arms auto-merge
        self.assertIn("merge state: clean\nauto-merge: on\n", self.ok("pr", "view", "2"))

    def test_ruleset_merge_does_not_wait_for_unfinished_or_red_required_checks(self):
        """With a ruleset GitHub enforces the required checks: tf enables auto-merge at once, whatever their bucket."""
        head = self.open_pr()
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        for bucket in ("pending", "fail"):
            with self.subTest(bucket=bucket):
                self.set_checks(head, bucket, required=True)
                state = self.gh_state()
                state["merges"], state["reads"] = [], {"required": 0, "all": 0}
                self.state.write_text(json.dumps(state))
                result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self.gh_state()["reads"], {"required": 1, "all": 0})  # one read, no waiting
                self.assertTrue(self.gh_state()["merges"][-1]["auto"])

    def approved_head_with_foreign_protection(self, gate_bucket):
        """An approved head whose only ruleset requirement is `build`: no `gate`, no `teamflow/code-review`."""
        head = self.open_pr()
        state = self.gh_state()
        state["checks"][head] = [{"name": "build", "bucket": "pass"}, {"name": "gate", "bucket": gate_bucket}]
        state.update(required=True, required_names=["build"], rule_contexts=["build"])
        self.state.write_text(json.dumps(state))
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        self.assertEqual(self.gh_state()["merges"], [])  # the review armed nothing
        return head

    def test_merge_does_not_trust_a_ruleset_that_lacks_the_gate_and_review_contexts(self):
        self.approved_head_with_foreign_protection("fail")  # `build` is green, `gate` is red
        result = self.tf("pr", "merge", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("gate: fail", result.stdout)
        self.assertEqual(self.gh_state()["merges"], [])  # no --auto, no merge
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "OPEN")

    def test_merge_uses_its_own_path_when_the_ruleset_lacks_the_gate_and_review_contexts(self):
        self.approved_head_with_foreign_protection("pass")
        self.ok("pr", "merge", "2", cwd=self.rev)
        self.assertEqual([m["auto"] for m in self.gh_state()["merges"]], [False])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "MERGED")

    def test_merge_does_not_arm_auto_merge_on_an_unreadable_ruleset(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "ok", cwd=self.rev)
        state = self.gh_state()
        state.update(merges=[], rules_error=True)
        self.state.write_text(json.dumps(state))
        result = self.tf("pr", "merge", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("could not read the ruleset", result.stdout)
        self.assertEqual([m["auto"] for m in self.gh_state()["merges"]], [False])
        self.assertEqual(self.gh_state()["prs"]["2"]["state"], "MERGED")

    def review(self, head, verdict="APPROVE", body="ok"):
        return self.tf("pr", "review", "2", "--verdict", verdict, "--sha", head, "--body", body, cwd=self.rev)

    def test_approve_arms_auto_merge_on_a_ruleset_repository(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        result = self.review(head, body="Closes #9 in the review body, which must not be used")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        merges = self.gh_state()["merges"]
        self.assertEqual(len(merges), 1)  # exactly one, with no tf pr merge after the review
        self.assertEqual(merges[0], {"pr": "2", "auto": True, "subject": "Merge feat/1-v2: feat: v2",
                                     "body": "Closes #1\nReviewed-by: teamflow review", "match": head})
        self.assertIn("success (APPROVE", self.ok("pr", "view", "2"))
        self.assertIn("auto-merge: on", self.ok("pr", "view", "2"))

    def test_approve_that_makes_the_pr_clean_can_merge_it_at_once(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        state = self.gh_state()
        state["auto_merges_when_clean"] = True
        self.state.write_text(json.dumps(state))
        result = self.review(head)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("state: merged", self.ok("pr", "view", "2"))

    def test_approve_on_a_stacked_pr_arms_nothing(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        state = self.gh_state()
        state["prs"]["2"]["base"] = "feat/0-dep"
        state["auto_merges_when_clean"] = True  # arming would merge it into its dependency
        self.state.write_text(json.dumps(state))
        result = self.review(head)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("not main", result.stdout)
        self.assertEqual(self.gh_state()["merges"], [])
        self.assertIn("success (APPROVE", self.ok("pr", "view", "2"))

    def test_approve_arms_nothing_unless_the_ruleset_requires_both_contexts(self):
        head = self.open_pr()
        for contexts in ([], ["gate"], ["teamflow/code-review"]):
            with self.subTest(contexts=contexts):
                self.set_checks(head, "pass", required=True)  # `pr checks --required` is non-empty, as it is with only a gate rule
                state = self.gh_state()
                state["rule_contexts"] = contexts
                self.state.write_text(json.dumps(state))
                result = self.review(head)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn("tf pr merge 2", result.stdout)
                self.assertEqual(self.gh_state()["merges"], [])

    def test_request_changes_arms_nothing(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        result = self.review(head, verdict="REQUEST_CHANGES", body="no")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.gh_state()["merges"], [])
        self.assertIn("failure (REQUEST_CHANGES", self.ok("pr", "view", "2"))

    def test_arming_failure_after_the_verdict_exits_4_and_keeps_the_verdict(self):
        head = self.open_pr()
        self.set_checks(head, "pass", required=True)
        for key in ("merge_error", "rules_error"):  # gh refuses the merge; the ruleset cannot be read
            with self.subTest(key=key):
                state = self.gh_state()
                state[key] = True
                self.state.write_text(json.dumps(state))
                result = self.review(head)
                self.assertEqual(result.returncode, 4, result.stdout + result.stderr)
                self.assertIn("verdict recorded", result.stderr)
                self.assertIn("tf pr merge 2", result.stderr)
                self.assertIn("success (APPROVE", self.ok("pr", "view", "2"))
                self.assertEqual(self.gh_state()["merges"], [])
                state = self.gh_state()
                state.pop(key)
                self.state.write_text(json.dumps(state))

    def test_missing_gh_stops(self):
        bare_path = Path(self.tmp.name) / "nogh"
        bare_path.mkdir()
        for tool in ("git", "python3"):
            (bare_path / tool).symlink_to(shutil.which(tool))
        result = self.tf("mode", env={"PATH": str(bare_path)})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("gh is not installed", result.stderr)

    def test_logged_out_gh_stops(self):
        result = self.tf("issue", "list", env={"FAKE_GH_LOGGED_OUT": "1"})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("not authenticated", result.stderr)


class ForgejoFlow(unittest.TestCase):
    """forgejo mode, with Forgejo played by tests/fake_forgejo.py (read from source, never a live server) and a bare repository."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.bare = base / "forge" / "me" / "repo.git"  # the slug tf parses from the remote's path
        self.main, self.impl, self.rev = base / "main", base / "impl", base / "rev"
        self.state = base / "forgejo-state.json"
        self.fake = FakeForgejo(self.state, self.bare)
        self.addCleanup(self.fake.stop)
        self.env = {"TF_FORGEJO_TOKEN": FORGEJO_TOKEN, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
                    "TF_GATE_WAIT": "0", "TF_GATE_POLL": "0.01"}  # no waiting unless a test asks
        self.bare.mkdir(parents=True)
        git("init", "-q", "--bare", "-b", "main", cwd=self.bare)
        self.main.mkdir()
        git("init", "-q", "-b", "main", cwd=self.main)
        self.config({"forge": "forgejo", "forgejo_url": self.fake.url})
        (self.main / "app.txt").write_text("v1\n")
        git("add", "-A", cwd=self.main)
        git("commit", "-qm", "init", cwd=self.main)
        git("remote", "add", "origin", str(self.bare), cwd=self.main)
        git("push", "-q", "origin", "main", cwd=self.main)

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, data):
        (self.main / ".claude").mkdir(exist_ok=True)
        (self.main / ".claude" / "teamflow.json").write_text(json.dumps(data))

    def tf(self, *args, cwd=None, env=None):
        return sh(TF, *args, cwd=cwd or self.main, env={**self.env, **(env or {})})

    def ok(self, *args, cwd=None):
        result = self.tf(*args, cwd=cwd)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def code(self, expected, *args, cwd=None, env=None):
        result = self.tf(*args, cwd=cwd, env=env)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stderr

    def fj_state(self):
        return json.loads(self.state.read_text())

    def set_state(self, **fields):
        state = self.fake_state()
        state.update(fields)
        self.state.write_text(json.dumps(state))

    def fake_state(self):
        return json.loads(self.state.read_text()) if self.state.exists() else fresh_state()

    def seed_labels(self, *names):
        self.set_state(labels=self.fake_state()["labels"] + list(names))

    def test_forgejo_is_a_known_forge_and_forgejo_url_a_known_key(self):
        config = str(Path(TF).parent / "teamflow-config")
        self.assertEqual(sh(config, "forge", cwd=self.main).stdout.strip(), "forgejo")
        self.assertEqual(sh(config, "forgejo_url", cwd=self.main).stdout.strip(), self.fake.url)
        self.config({})  # the default: no server named
        self.assertEqual(sh(config, "forgejo_url", cwd=self.main).stdout.strip(), "")
        self.config({"forge": "forgejo", "forgejo_url": 5})
        self.assertIn("'forgejo_url' must be a string", sh(config, cwd=self.main).stderr)

    def test_mode_prints_forgejo(self):
        self.assertEqual(self.ok("mode").strip(), "forgejo")

    def test_issue_lifecycle_in_the_output_formats_of_the_other_modes(self):
        self.seed_labels("severity:low", "area:docs")
        created = self.ok("issue", "create", "--title", "Bug", "--body", "It breaks.", "--label", "severity:low")
        self.assertEqual(created.strip(), "https://forge.test/me/repo/issues/1")  # the URL, as github mode prints
        self.ok("issue", "comment", "1", "--body", "Seen on main.")
        view = self.ok("issue", "view", "1")
        self.assertEqual(view, "#1 Bug\nstate: open\nlabels: severity:low\ncreated: 2025-12-01T09:00:00+01:00\n\nIt breaks.\n\n--- comment 2026-01-01T00:00:00Z fake\nSeen on main.\n")
        self.assertEqual(self.ok("issue", "list"), "#1\tBug\tseverity:low\t2025-12-01T09:00:00+01:00\n")
        self.assertEqual(self.ok("issue", "list", "--label", "area:docs"), "")
        self.ok("issue", "close", "1")
        self.assertIn("state: closed", self.ok("issue", "view", "1"))
        self.assertEqual(self.ok("issue", "list"), "")
        self.assertIn("#99 does not exist", self.code(3, "issue", "view", "99"))

    def test_issue_view_and_list_show_the_creation_date(self):
        self.seed_labels("severity:low")
        self.ok("issue", "create", "--title", "Bug", "--body", "b", "--label", "severity:low")
        self.ok("issue", "create", "--title", "Bare", "--body", "b")
        one, two = "2025-12-01T09:00:00+01:00", "2025-12-02T09:00:00+01:00"
        self.assertEqual(self.ok("issue", "view", "1"), f"#1 Bug\nstate: open\nlabels: severity:low\ncreated: {one}\n\nb\n")
        self.assertIn(f"\nlabels: -\ncreated: {two}\n", self.ok("issue", "view", "2"))
        # no labels: the column stays, empty, so the date is never read as a label
        self.assertEqual(self.ok("issue", "list"), f"#1\tBug\tseverity:low\t{one}\n#2\tBare\t\t{two}\n")
        self.ok("issue", "close", "1")
        self.assertEqual(self.ok("issue", "list", "--state", "open"), f"#2\tBare\t\t{two}\n")
        self.assertEqual(self.ok("issue", "list", "--state", "closed"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all"), f"#1\tBug\tseverity:low\t{one}\tclosed\n#2\tBare\t\t{two}\topen\n")
        self.assertEqual(self.ok("issue", "list", "--state", "all", "--label", "severity:low"), f"#1\tBug\tseverity:low\t{one}\tclosed\n")

    def test_issue_view_names_the_author_of_each_comment(self):
        self.ok("issue", "create", "--title", "Bug", "--body", "b")
        state = self.fake_state()
        state["issues"]["1"]["comments"] = [
            {"created_at": "2026-01-01T00:00:00Z", "body": "The human decided X.", "user": {"login": "stranger"}},
            {"created_at": "2026-01-02T00:00:00Z", "body": "No account.", "user": None}]
        self.state.write_text(json.dumps(state))
        self.assertTrue(self.ok("issue", "view", "1").endswith(
            "\n--- comment 2026-01-01T00:00:00Z stranger\nThe human decided X.\n"
            "\n--- comment 2026-01-02T00:00:00Z (no author recorded)\nNo account.\n"))

    def test_issue_body_from_stdin_is_sent_verbatim(self):
        body = "It doesn't `rm -rf /`, and $HOME stays literal.\n"
        result = subprocess.run([TF, "issue", "create", "--title", "t", "--body-file", "-"], input=body, cwd=self.main, text=True,
                                capture_output=True, env={**os.environ, **GIT_ENV, **self.env})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.fj_state()["issues"]["1"]["body"], body)

    def test_issue_edit_adds_and_removes_labels_by_name_and_prints_what_is_left(self):
        self.seed_labels("needs-discussion", "severity:medium", "severity:low", "a", "b")
        self.ok("issue", "create", "--title", "Bug", "--body", "x", "--label", "needs-discussion", "--label", "severity:medium")
        out = self.ok("issue", "edit", "1", "--remove-label", "needs-discussion", "--remove-label", "severity:medium",
                      "--add-label", "severity:low")
        self.assertEqual(out.strip(), "#1: labels: severity:low")
        self.assertEqual(self.ok("issue", "edit", "1", "--add-label", "a", "--add-label", "severity:low", "--add-label", "a").strip(),
                         "#1: labels: severity:low, a")  # no duplicate
        self.assertEqual(self.ok("issue", "edit", "1", "--remove-label", "a", "--remove-label", "nope").strip(),
                         "#1: labels: severity:low")  # a label the Issue lacks is not an error
        deleted = [r["path"] for r in self.fj_state()["requests"] if r["method"] == "DELETE"]
        self.assertIn("/api/v1/repos/me/repo/issues/1/labels/severity%3Amedium", deleted)  # the colon is encoded
        self.assertEqual(self.ok("issue", "edit", "1", "--remove-label", "severity:low").strip(), "#1: labels: -")
        self.assertIn("issue edit needs --add-label or --remove-label", self.code(2, "issue", "edit", "1"))
        self.assertIn("invalid label", self.code(2, "issue", "edit", "1", "--add-label", "a,b"))
        self.assertIn("#99 does not exist", self.code(3, "issue", "edit", "99", "--add-label", "a"))

    def test_issue_list_is_or_over_labels_and_follows_every_page(self):
        self.seed_labels("a", "b", "c")
        for i, label in enumerate(["a", "b", "c", "a", "b", "c", "a"], 1):
            self.ok("issue", "create", "--title", f"Issue {i}", "--body", "x", "--label", label)
        self.set_state(max_items=2, requests=[])  # the server cuts every list into pages of two
        listed = self.ok("issue", "list", "--label", "a", "--label", "b")
        self.assertEqual([l.split("\t")[0] for l in listed.splitlines()], ["#1", "#2", "#4", "#5", "#7"])  # any label, not all
        self.assertEqual(len(self.ok("issue", "list").splitlines()), 7)
        pages = [r["path"] for r in self.fj_state()["requests"] if "/issues?" in r["path"]]
        self.assertTrue(any("page=4" in p for p in pages), pages)  # seven Issues, two a page
        self.assertFalse(any("labels=" in p for p in pages), pages)  # Forgejo's labels= is AND: tf filters itself

    def test_a_missing_token_url_or_server_is_exit_2_naming_the_cause(self):
        self.assertIn("TF_FORGEJO_TOKEN", self.code(2, "issue", "list", env={"TF_FORGEJO_TOKEN": ""}))
        self.config({"forge": "forgejo"})
        self.assertIn("forgejo_url", self.code(2, "issue", "list"))
        self.config({"forge": "forgejo", "forgejo_url": "http://git.example.com"})
        self.assertIn("cleartext", self.code(2, "issue", "list"))
        self.assertEqual(self.fake_state()["requests"], [])  # nothing was sent, token included
        self.config({"forge": "forgejo", "forgejo_url": "http://127.0.0.1:1"})  # nothing listens there
        self.assertIn("cannot reach", self.code(2, "issue", "list"))
        self.config({"forge": "forgejo", "forgejo_url": self.fake.url})
        git("remote", "set-url", "origin", "nowhere", cwd=self.main)
        self.assertIn("owner/repo", self.code(2, "issue", "list"))
        git("remote", "set-url", "origin", str(self.bare), cwd=self.main)
        self.assertIn("401", self.code(1, "issue", "list", env={"TF_FORGEJO_TOKEN": "wrong"}))  # a refused token is an error, not setup

    def test_a_label_the_repository_lacks_is_an_error_not_dropped_in_silence(self):
        # observed live (Forgejo 15.0.12): POST /issues/{n}/labels with an unknown name answers 200 and [], and attaches nothing
        self.seed_labels("a")
        self.assertIn("severity:low", self.code(1, "issue", "create", "--title", "T", "--label", "a", "--label", "severity:low", "--body", "B"))
        self.assertEqual(self.ok("issue", "list").strip(), "#1\tT\ta\t2025-12-01T09:00:00+01:00")
        self.assertIn("severity:low", self.code(1, "issue", "edit", "1", "--add-label", "severity:low"))

    def test_issue_edit_removes_nothing_when_a_label_cannot_be_added(self):
        self.seed_labels("needs-discussion", "severity:low")
        self.ok("issue", "create", "--title", "T", "--body", "B", "--label", "needs-discussion", "--label", "severity:low")
        self.assertIn("decided-by-research", self.code(1, "issue", "edit", "1", "--remove-label", "needs-discussion", "--add-label", "decided-by-research"))
        self.assertIn("\nlabels: needs-discussion, severity:low\n", self.ok("issue", "view", "1"))

    def test_a_token_with_a_line_break_is_exit_2_and_never_printed(self):
        for token in (FORGEJO_TOKEN + "\n", FORGEJO_TOKEN + "\r\n", FORGEJO_TOKEN[:3] + "\n" + FORGEJO_TOKEN[3:]):
            with self.subTest(token=token.encode()):
                result = self.tf("issue", "list", env={"TF_FORGEJO_TOKEN": token})
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("TF_FORGEJO_TOKEN", result.stderr)
                self.assertNotIn(FORGEJO_TOKEN, result.stdout + result.stderr)
                self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.fake_state()["requests"], [])  # nothing was sent

    def test_requests_carry_a_teamflow_user_agent_not_urllibs(self):
        self.code(0, "issue", "list")
        self.assertEqual({r["agent"] for r in self.fake_state()["requests"]}, {"teamflow-tf"})

    def test_a_redirect_is_not_followed_so_the_token_goes_nowhere_else(self):
        self.set_state(redirect=True)
        self.assertIn("302", self.code(1, "issue", "list"))
        self.assertEqual(len(self.fj_state()["requests"]), 1)

    def test_the_slug_comes_from_the_remote_path_not_its_host(self):
        git("remote", "set-url", "origin", "ssh://git@elsewhere.example:8022/me/repo.git", cwd=self.main)
        self.assertEqual(self.ok("issue", "list"), "")  # the API is at forgejo_url; only me/repo is taken from the remote
        git("remote", "set-url", "origin", "git@elsewhere.example:other/thing.git", cwd=self.main)
        self.assertIn("500", self.code(1, "issue", "list"))  # the fake serves only me/repo: the slug was other/thing

    # -- tf pr (#178) --------------------------------------------------------------------------------------------

    GATE_CONTEXT = "gate / gate (pull_request)"

    def open_pr(self):
        self.ok("issue", "create", "--title", "Ship v2", "--body", "Make it v2.")
        git("worktree", "add", "-q", "-b", "feat/1-v2", str(self.impl), cwd=self.main)
        (self.impl / "app.txt").write_text("v2\n")
        git("commit", "-qam", "feat: v2", cwd=self.impl)
        self.ok("pr", "create", "--title", "feat: v2", "--body", "Closes #1", cwd=self.impl)  # PR #2, pushes the branch
        git("worktree", "add", "-q", "--detach", str(self.rev), cwd=self.main)
        self.ok("pr", "checkout", "2", cwd=self.rev)
        return git("rev-parse", "HEAD", cwd=self.rev)

    def post_status(self, sha, context, status):
        state = self.fake_state()
        have = state["statuses"].setdefault(sha, [])
        have.append({"context": context, "status": status, "description": "", "target_url": "https://ci.test/run/1", "index": len(have) + 1})
        self.state.write_text(json.dumps(state))

    def set_gate_seq(self, sha, states):
        self.set_state(gate_seq={**self.fake_state().get("gate_seq", {}), sha: states})

    def review(self, head, verdict="APPROVE", body="ok"):
        return self.tf("pr", "review", "2", "--verdict", verdict, "--sha", head, "--body", body, cwd=self.rev)

    def merge_posts(self):
        return [r for r in self.fj_state()["requests"] if r["method"] == "POST" and r["path"].endswith("/merge")]

    def approved_pr(self):
        head = self.open_pr()
        self.post_status(head, self.GATE_CONTEXT, "success")
        self.assertEqual(self.review(head).returncode, 0)
        return head

    def test_pr_create_list_view_and_checkout(self):
        head = self.open_pr()
        self.assertEqual(self.ok("pr", "list"), "#2\tfeat: v2\tfeat/1-v2 -> main\n")
        self.assertEqual(self.ok("pr", "view", "2"), f"#2 feat: v2\nstate: open\nbranch: feat/1-v2 -> main\nhead: {head}\n"
                         "teamflow/code-review: none\nmerge state: clean\nfiles: app.txt\n\nCloses #1\n")
        self.assertEqual(git("rev-parse", "HEAD", cwd=self.rev), head)  # checkout detached the head
        self.assertEqual(self.fake_state()["prs"]["2"]["head"], "feat/1-v2")  # the branch name, not refs/pull/2/head
        self.code(3, "pr", "checkout", "2")  # never in the main worktree
        self.assertIn("#2 is a PR, not an Issue", self.code(3, "issue", "edit", "2", "--add-label", "x"))
        self.assertEqual(git("status", "--porcelain", cwd=self.impl), "")

    def test_pr_create_refuses_what_the_other_modes_refuse(self):
        self.open_pr()
        (self.impl / "app.txt").write_text("v3\n")
        self.code(3, "pr", "create", "--title", "t", "--body", "b", cwd=self.impl)  # dirty
        self.code(3, "pr", "create", "--title", "t", "--body", "b")  # from the base branch
        self.assertEqual(len(self.fake_state()["prs"]), 1)

    def test_pr_view_merge_state_is_behind_blocked_or_clean(self):
        self.open_pr()
        state = self.fake_state()
        state["prs"]["2"]["mergeable"] = False
        self.state.write_text(json.dumps(state))
        self.assertIn("merge state: blocked", self.ok("pr", "view", "2"))
        (self.main / "late.txt").write_text("x\n")  # the base moves on
        git("add", "late.txt", cwd=self.main)
        git("commit", "-qm", "chore: late", cwd=self.main)
        git("push", "-q", "origin", "main", cwd=self.main)
        self.assertIn("merge state: behind", self.ok("pr", "view", "2"))

    def test_pr_list_states_and_pr_comments(self):
        self.open_pr()
        state = self.fake_state()
        state["prs"]["3"] = {"title": "chore: x", "body": "b", "head": "chore/3-x", "base": "main", "state": "closed", "merged": False}
        state["prs"]["4"] = {"title": "chore: y", "body": "b", "head": "chore/4-y", "base": "main", "state": "closed", "merged": True}
        state["next"] = 5
        state["prs"]["2"]["comments"] = [{"created_at": "2026-01-01T00:00:00Z", "body": "Superseded by #4.", "user": {"login": "bot"}}]
        self.state.write_text(json.dumps(state))
        ids = lambda *args: [l.split("\t")[0] for l in self.ok("pr", "list", *args).splitlines()]
        self.assertEqual(ids(), ["#2"])
        self.assertEqual(ids("--state", "closed"), ["#3"])  # merged PRs are closed on Forgejo: told apart by `merged`
        self.assertIn("#4\tchore: y\tchore/4-y -> main\tmerged", self.ok("pr", "list", "--state", "merged"))
        self.assertEqual(ids("--state", "all"), ["#2", "#3", "#4"])
        self.code(2, "pr", "list", "--state", "bogus")
        head = git("rev-parse", "HEAD", cwd=self.rev)
        self.review(head, "REQUEST_CHANGES", "Fix the thing.")
        self.assertIn("--- 2026-01-01T00:00:00Z bot (comment)\nSuperseded by #4.\n--- 2026-01-02T00:00:00Z fake (review: COMMENT)\nFix the thing.",
                      self.ok("pr", "comments", "2"))

    def test_claim_is_a_pending_status_and_release_abandons_it(self):
        head = self.open_pr()
        self.ok("pr", "claim", "2")
        self.code(3, "pr", "claim", "2")  # pending status = claimed
        self.assertIn("pending (review in progress)", self.ok("pr", "view", "2"))
        self.ok("pr", "release", "2")
        self.assertIn("error (review abandoned without a verdict)", self.ok("pr", "view", "2"))
        self.ok("pr", "claim", "2")
        posted = [r["body"] for r in self.fj_state()["requests"] if r["path"].endswith(f"/statuses/{head}")]
        self.assertEqual([b["state"] for b in posted], ["pending", "error", "pending"])  # a create takes `state`, a read has `status`
        self.assertEqual({b["context"] for b in posted}, {"teamflow/code-review"})

    def test_a_head_with_no_status_yet_reads_as_no_status(self):
        # #437: the server answers "statuses": null for it, which was exit 3 right after a push
        self.open_pr()
        self.assertIn("teamflow/code-review: none", self.ok("pr", "view", "2"))
        self.assertEqual(self.ok("pr", "edit", "2", "--title", "feat: v2b").strip(), "#2: edited title")
        self.assertIn("gate: missing", self.ok("pr", "checks", "2"))
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)  # no gate status ever came: not "unreadable" (3)
        self.assertIn("claimed at", self.ok("pr", "claim", "2"))

    def test_a_status_answer_without_a_list_or_null_is_still_unreadable(self):
        self.open_pr()
        for reply in ({"sha": ""}, {"statuses": {}}, {"statuses": ""}, {"statuses": False}, None):
            with self.subTest(reply=reply):
                self.set_state(read_fault={"status": {"mode": "reply", "reply": reply}}, read_calls={})
                self.assertIn("could not read the statuses", self.code(3, "pr", "claim", "2"))
        self.assertEqual(self.fake_state()["statuses"], {})  # no claim was recorded

    def test_gate_judges_the_gate_status_and_every_required_context(self):
        head = self.open_pr()
        result = self.tf("pr", "gate", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)  # no gate status at all
        self.assertIn(".forgejo/workflows/gate.yml", result.stderr)
        for status, expected in (("pending", 3), ("failure", 1), ("error", 1), ("warning", 1), ("success", 0)):
            self.set_gate_seq(head, [status])
            self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev).returncode, expected, status)
        self.assertIn(f"{self.GATE_CONTEXT}: pass", self.ok("pr", "gate", "2", cwd=self.rev))
        # the branch protection of the template: the review status is ours and never judged, a claim included
        self.set_state(protection_contexts=[self.GATE_CONTEXT, "teamflow/code-review"])
        self.ok("pr", "claim", "2")
        self.ok("pr", "gate", "2", cwd=self.rev)

    def test_gate_matches_required_patterns_like_the_server(self):
        head = self.open_pr()
        self.post_status(head, self.GATE_CONTEXT, "success")
        self.set_state(protection_contexts=["build", "lint*"])
        result = self.tf("pr", "gate", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)  # a pattern no status matches is pending
        self.assertIn("still running: build, lint*", result.stderr)
        self.post_status(head, "build", "success")
        self.post_status(head, "lint-py", "success")
        self.post_status(head, "lint-sh", "pending")  # the worst matching state wins
        self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev).returncode, 3)
        self.post_status(head, "lint-sh", "failure")
        result = self.tf("pr", "gate", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("lint*: fail", result.stdout)
        self.post_status(head, "lint-sh", "success")
        self.ok("pr", "gate", "2", cwd=self.rev)
        # required checks alone never stand in for the gate status, nor does a green gate for a red required check
        self.set_gate_seq(head, ["empty"])
        self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev).returncode, 2)
        self.post_status(head, "build", "failure")
        self.set_gate_seq(head, ["success"])
        self.assertEqual(self.tf("pr", "gate", "2", cwd=self.rev).returncode, 1)

    def test_gate_waits_for_a_pending_status_and_gives_up_at_the_deadline(self):
        head = self.open_pr()
        wait = {"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"}
        self.set_gate_seq(head, ["pending", "pending", "success"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env=wait)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count(f"waiting for: {self.GATE_CONTEXT}"), 1)  # announced once
        self.set_gate_seq(head, ["pending"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("did not finish", result.stderr)
        self.assertIn(f"head: {head}", result.stdout)
        for env in ({"TF_GATE_WAIT": "abc"}, {"TF_GATE_POLL": "0"}, {"TF_GATE_WAIT": "-1"}):
            self.assertIn("TF_GATE_WAIT", self.code(2, "pr", "gate", "2", cwd=self.rev, env=env))

    def test_gate_retries_a_failed_read_and_stops_with_3_when_it_never_clears(self):
        head = self.open_pr()
        self.set_gate_seq(head, ["unreadable", "empty", "success"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.set_gate_seq(head, ["unreadable"])
        result = self.tf("pr", "gate", "2", cwd=self.rev, env={"TF_GATE_WAIT": "0.1", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("could not read", result.stderr)

    def test_pr_checks_is_read_only_and_names_the_failing_status(self):
        head = self.open_pr()
        self.assertIn("gate: missing", self.ok("pr", "checks", "2", cwd=self.rev))
        self.post_status(head, self.GATE_CONTEXT, "failure")
        before = self.fake_state()["statuses"]
        out = self.ok("pr", "checks", "2", cwd=self.rev)
        for text in (f"{self.GATE_CONTEXT}: fail", "link: https://ci.test/run/1", "failed-step log: not available"):
            self.assertIn(text, out)
        self.assertEqual(self.fake_state()["statuses"], before)
        self.set_gate_seq(head, ["unreadable"])
        self.assertIn("could not read", self.code(3, "pr", "checks", "2", cwd=self.rev))

    def test_review_is_a_comment_review_plus_a_status_on_the_reviewed_head(self):
        head = self.open_pr()
        self.code(3, "pr", "review", "2", "--verdict", "APPROVE", "--sha", "0" * 40, "--body", "x", cwd=self.rev)  # a moved head
        self.assertEqual(self.fj_state()["statuses"], {})
        out = self.ok("pr", "review", "2", "--verdict", "APPROVE", "--sha", head, "--body", "**Verdict: APPROVE**", cwd=self.rev)
        self.assertIn("#2: APPROVE recorded at " + head[:12], out)
        self.assertIn("tf pr merge 2", out)
        self.assertEqual(self.fj_state()["reviews"][-1]["state"], "COMMENT")  # the author cannot approve its own PR
        self.assertEqual(self.fj_state()["reviews"][-1]["commit_id"], head)
        self.assertIn("success (APPROVE by teamflow review)", self.ok("pr", "view", "2"))
        self.review(head, "REQUEST_CHANGES", "no")
        self.assertIn("failure (REQUEST_CHANGES by teamflow review)", self.ok("pr", "view", "2"))
        self.assertEqual(len(self.fj_state()["reviews"]), 2)

    def test_approving_a_stacked_pr_says_to_merge_its_dependency_first(self):
        head = self.open_pr()
        state = self.fake_state()
        state["prs"]["2"]["base"] = "feat/0-dep"
        self.state.write_text(json.dumps(state))
        self.assertIn("targets feat/0-dep, not main", self.review(head).stdout)

    def test_merge_merges_at_once_pinned_to_the_reviewed_head_and_never_queues(self):
        head = self.approved_pr()
        out = self.ok("pr", "merge", "2", cwd=self.rev)
        self.assertEqual(out.splitlines()[-1], "#2: merged")  # after the gate's own lines
        self.assertEqual(self.merge_posts()[0]["body"], {
            "Do": "merge", "head_commit_id": head, "delete_branch_after_merge": True,
            "MergeTitleField": "Merge feat/1-v2: feat: v2", "MergeMessageField": "Closes #1\nReviewed-by: teamflow review"})
        for request in self.fj_state()["requests"]:  # A2: in no request, ever
            self.assertNotIn("merge_when_checks_succeed", json.dumps(request["body"]))
            self.assertNotIn("force_merge", json.dumps(request["body"]))
        self.assertIn("state: merged", self.ok("pr", "view", "2"))
        self.code(3, "pr", "merge", "2", cwd=self.rev)  # already merged

    def test_merge_refuses_without_an_approval_for_the_head_or_a_green_gate(self):
        head = self.open_pr()
        self.post_status(head, self.GATE_CONTEXT, "success")
        self.ok("pr", "claim", "2")  # pending only
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.review(head, "REQUEST_CHANGES", "no")
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.review(head)
        (self.impl / "late.txt").write_text("late\n")  # a push after the approval: the new head has no verdict
        git("add", "late.txt", cwd=self.impl)
        git("commit", "-qm", "feat: late", cwd=self.impl)
        git("push", "-q", "origin", "feat/1-v2", cwd=self.impl)
        self.assertIn("no APPROVE", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.assertEqual(self.merge_posts(), [])
        self.ok("pr", "checkout", "2", cwd=self.rev)
        new = git("rev-parse", "HEAD", cwd=self.rev)
        self.review(new)
        self.set_gate_seq(new, ["failure"])
        self.code(1, "pr", "merge", "2", cwd=self.rev)  # tf itself refuses a red gate
        self.assertEqual(self.merge_posts(), [])

    def test_merge_refuses_a_pr_that_does_not_target_the_base(self):
        self.approved_pr()
        state = self.fake_state()
        state["prs"]["2"]["base"] = "feat/0-dep"
        self.state.write_text(json.dumps(state))
        self.assertIn("not main", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.assertEqual(self.merge_posts(), [])

    def test_merge_waits_for_a_pending_gate_then_merges(self):
        head = self.approved_pr()
        self.set_gate_seq(head, ["pending", "success"])
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.merge_posts()), 1)

    def merge_while_the_pr_changes(self, change):
        head = self.approved_pr()
        self.set_gate_seq(head, ["pending", "success"])
        self.set_state(change_on_pending={"pr": "2", "set": change})
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)  # A3
        self.assertEqual(self.merge_posts(), [])
        return result.stderr

    def test_merge_refuses_a_head_pushed_during_the_wait(self):
        self.assertIn("head moved", self.merge_while_the_pr_changes({"oid": "1" * 40}))

    def test_merge_refuses_a_pr_retargeted_or_closed_during_the_wait(self):
        self.assertIn("targets feat/0-dep", self.merge_while_the_pr_changes({"base": "feat/0-dep"}))

    def test_merge_refuses_a_pr_closed_during_the_wait(self):
        self.assertIn("not open", self.merge_while_the_pr_changes({"state": "closed"}))

    def test_merge_rereads_the_approval_after_the_wait(self):
        head = self.approved_pr()
        self.set_gate_seq(head, ["pending", "success"])
        self.set_state(revoke_on_pending=True)  # a reviewer rejects the head while CI runs
        result = self.tf("pr", "merge", "2", cwd=self.rev, env={"TF_GATE_WAIT": "30", "TF_GATE_POLL": "0.01"})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn("no APPROVE", result.stderr)
        self.assertEqual(self.merge_posts(), [])

    def test_merge_refusals_from_the_server_are_exit_3_and_name_behind(self):
        self.approved_pr()
        for reply, text in (({"code": 405, "message": "the head branch is behind the base branch"}, "behind"),
                            ({"code": 409, "message": "head commit changed"}, "head commit changed"),
                            ({"code": 405, "message": "not allowed"}, "not allowed")):
            with self.subTest(reply=reply):
                self.set_state(merge_reply=reply)
                self.assertIn(text, self.code(3, "pr", "merge", "2", cwd=self.rev))
        (self.main / "late.txt").write_text("x\n")  # the base moves on: a bare 405 is read as behind from the comparison
        git("add", "late.txt", cwd=self.main)
        git("commit", "-qm", "chore: late", cwd=self.main)
        git("push", "-q", "origin", "main", cwd=self.main)
        self.set_state(merge_reply={"code": 405, "message": "not allowed"})
        self.assertIn("behind", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.set_state(merge_reply=None, block_outdated=True)  # the server's own check, as with block_on_outdated_branch
        self.assertIn("behind", self.code(3, "pr", "merge", "2", cwd=self.rev))
        self.assertEqual(self.fake_state()["prs"]["2"]["state"], "open")

    def test_a_merge_that_queued_or_failed_is_exit_1(self):
        self.approved_pr()
        self.set_state(merge_reply={"code": 201, "message": "scheduled"})
        self.assertIn("auto-merge", self.code(1, "pr", "merge", "2", cwd=self.rev))
        self.set_state(merge_reply={"code": 500, "message": "boom"})
        self.assertIn("boom", self.code(1, "pr", "merge", "2", cwd=self.rev))

    def stacked_prs(self):
        """PR #2 on main, PR #3 stacked on its branch; #2 approved, its gate green."""
        head = self.approved_pr()
        stacked = self.impl.parent / "stacked"
        git("worktree", "add", "-q", "-b", "feat/2-top", str(stacked), "feat/1-v2", cwd=self.main)
        (stacked / "top.txt").write_text("top\n")
        git("add", "top.txt", cwd=stacked)
        git("commit", "-qm", "feat: top", cwd=stacked)
        self.ok("pr", "create", "--title", "top", "--body", "b", "--base", "feat/1-v2", cwd=stacked)
        return head

    def test_merging_a_dependency_prints_the_stacked_pr_the_server_retargeted(self):
        self.stacked_prs()
        self.assertTrue(self.ok("pr", "merge", "2", cwd=self.rev).endswith("#2: merged\n#3: retargeted to main\n"))
        self.assertIn("feat/2-top -> main", self.ok("pr", "view", "3"))

    def test_merging_a_dependency_warns_when_the_server_did_not_retarget(self):
        self.stacked_prs()
        self.set_state(retarget_children=False)  # an administrator turned RETARGET_CHILDREN_ON_MERGE off
        result = self.tf("pr", "merge", "2", cwd=self.rev)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)  # the PR is merged either way
        self.assertIn("warning: #3 still targets feat/1-v2", result.stderr)
        self.assertNotIn("retargeted", result.stdout)

    def test_a_failed_or_garbled_read_of_pr_state_is_exit_3_never_a_traceback(self):
        self.approved_pr()
        for key, after in (("pr", 0), ("status", 0), ("pr", 1), ("status", 1)):  # 1: the read after the wait
            for mode in ("error", "garbage"):
                with self.subTest(key=key, after=after, mode=mode):
                    self.set_state(read_fault={key: {"after": after, "mode": mode}}, read_calls={})
                    result = self.tf("pr", "merge", "2", cwd=self.rev)
                    self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                    self.assertIn("could not read", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
                    self.assertEqual(self.merge_posts(), [])
        self.set_state(read_fault={"compare": {"after": 0, "mode": "garbage"}}, read_calls={})
        self.assertIn("could not read the comparison", self.code(3, "pr", "view", "2"))
        self.set_state(read_fault={"pr": {"after": 0, "mode": "garbage"}}, read_calls={})
        self.code(3, "pr", "view", "2")  # every PR-state read, not only merge's

    def test_pr_edit_replaces_title_and_body_and_refuses_a_claimed_approved_or_merged_pr(self):
        head = self.open_pr()
        self.assertEqual(self.ok("pr", "edit", "2", "--body", "Closes #1, edited", "--title", "feat: v2b").strip(), "#2: edited body, title")
        self.assertEqual((self.fake_state()["prs"]["2"]["body"], self.fake_state()["prs"]["2"]["title"]), ("Closes #1, edited", "feat: v2b"))
        self.ok("pr", "edit", "2", "--title", "feat: v2c")
        self.assertEqual(self.fake_state()["prs"]["2"]["body"], "Closes #1, edited")  # left alone
        self.assertIn("needs", self.code(2, "pr", "edit", "2"))
        self.ok("pr", "claim", "2")
        self.assertIn("review is in progress", self.code(3, "pr", "edit", "2", "--body", "x"))
        self.review(head, "REQUEST_CHANGES", "no")
        self.ok("pr", "edit", "2", "--title", "after a rejection")
        self.review(head)
        self.assertIn("APPROVE", self.code(3, "pr", "edit", "2", "--body", "x"))
        state = self.fake_state()
        state["prs"]["2"].update(state="closed", merged=True)
        self.state.write_text(json.dumps(state))
        self.assertIn("is merged", self.code(3, "pr", "edit", "2", "--body", "x"))

    def test_pr_diff_shows_the_change_against_the_base(self):
        self.open_pr()
        self.assertIn("+v2", self.ok("pr", "diff", "2", "app.txt", cwd=self.rev))
        self.assertEqual(self.ok("pr", "diff", "2", "nothing.txt", cwd=self.rev).strip(), "")


class WorktreeCmd(unittest.TestCase):
    """tf worktree: list, and with --apply remove, the leftovers of isolated subagents (#372)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.main = base / "main"
        self.main.mkdir()
        git("init", "-q", "-b", "main", cwd=self.main)
        (self.main / "app.txt").write_text("v1\n")
        (self.main / ".gitignore").write_text("__pycache__/\n")
        git("add", "-A", cwd=self.main)
        git("commit", "-q", "-m", "init", cwd=self.main)
        self.agents = self.main / ".claude" / "worktrees"
        self.agents.mkdir(parents=True)
        self.sibling = base / "sib"

    def tearDown(self):
        self.tmp.cleanup()

    def agent(self, name, *extra, ref="HEAD"):
        path = self.agents / f"agent-{name}"
        git("worktree", "add", "-q", *extra, str(path), ref, cwd=self.main)
        return path

    def tf(self, *args, cwd=None, dash_c=None, caller=None):
        # PWD is what the shell would have set: subprocess keeps the test runner's own
        where = cwd or self.main
        cmd = (TF, "-C", str(dash_c)) if dash_c else (TF,)
        return sh(*cmd, "worktree", *args, cwd=where, env={"PWD": str(caller or where)})

    def branches(self):
        return git("branch", "--format=%(refname:short)", cwd=self.main).split()

    def test_a_clean_detached_worktree_is_removable_and_goes_only_with_apply(self):
        path = self.agent("a1", "--detach")
        git("branch", "worktree-agent-b1", cwd=self.main)
        before = git("worktree", "list", cwd=self.main), self.branches()
        dry = self.tf()
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn(f"worktree {path} (detached): removable", dry.stdout)
        self.assertIn("branch worktree-agent-b1: removable", dry.stdout)
        self.assertEqual((git("worktree", "list", cwd=self.main), self.branches()), before)  # nothing changed
        applied = self.tf("--apply")
        self.assertEqual(applied.returncode, 0, applied.stdout + applied.stderr)
        self.assertFalse(path.exists())
        self.assertNotIn("worktree-agent-b1", self.branches())

    def test_a_worktree_on_its_own_agent_branch_goes_with_the_branch(self):
        path = self.agent("a2", "-b", "worktree-agent-a2")
        self.assertEqual(self.tf("--apply").returncode, 0)
        self.assertFalse(path.exists())
        self.assertNotIn("worktree-agent-a2", self.branches())

    def test_a_locked_worktree_is_kept(self):
        path = self.agent("a3", "--detach")
        git("worktree", "lock", "--reason", "claude agent agent-a3 (pid 1 start 1)", str(path), cwd=self.main)
        self.assertIn(f"worktree {path} (detached): kept, locked", self.tf().stdout)
        self.tf("--apply")
        self.assertTrue(path.exists())

    def test_a_dirty_worktree_and_one_with_untracked_files_are_kept(self):
        dirty, untracked = self.agent("a4", "--detach"), self.agent("a5", "--detach")
        (dirty / "app.txt").write_text("changed\n")
        (untracked / "new.txt").write_text("x\n")
        out = self.tf().stdout
        self.assertIn(f"worktree {dirty} (detached): kept, dirty", out)
        self.assertIn(f"worktree {untracked} (detached): kept, dirty", out)
        self.tf("--apply")
        self.assertTrue(dirty.exists() and untracked.exists())

    def test_a_detached_head_holding_a_commit_no_other_branch_holds_is_kept(self):
        path = self.agent("a6", "--detach")
        (path / "app.txt").write_text("v2\n")
        git("commit", "-qam", "work", cwd=path)
        self.assertIn(f"worktree {path} (detached): kept, unique commits", self.tf().stdout)
        self.tf("--apply")
        self.assertTrue(path.exists())

    def test_a_worktree_agent_branch_with_unique_commits_survives_apply_from_a_detached_worktree_on_its_tip(self):
        first = self.agent("a7", "-b", "worktree-agent-a7")
        (first / "app.txt").write_text("v2\n")
        git("commit", "-qam", "work", cwd=first)
        git("checkout", "-q", "--detach", cwd=first)  # the branch is now free, and `branch -d` from here would pass
        out = self.tf().stdout
        self.assertIn("branch worktree-agent-a7: kept, unique commits", out)
        self.assertIn("(detached): kept, unique commits", out)
        self.tf("--apply")
        self.assertIn("worktree-agent-a7", self.branches())
        self.assertTrue(first.exists())

    def test_a_branch_checked_out_in_a_kept_worktree_is_kept(self):
        path = self.agent("a8", "-b", "worktree-agent-a8")
        (path / "new.txt").write_text("x\n")
        out = self.tf().stdout
        self.assertIn("branch worktree-agent-a8: kept, checked out", out)
        self.tf("--apply")
        self.assertIn("worktree-agent-a8", self.branches())

    def test_a_sibling_worktree_outside_the_agent_prefix_is_kept(self):
        git("worktree", "add", "-q", "--detach", str(self.sibling), cwd=self.main)
        other = self.agents / "human"
        git("worktree", "add", "-q", "--detach", str(other), cwd=self.main)
        out = self.tf().stdout
        self.assertIn(f"worktree {self.sibling} (detached): kept, not under the agent prefix", out)
        self.assertIn(f"worktree {other} (detached): kept, not under the agent prefix", out)
        self.tf("--apply")
        self.assertTrue(self.sibling.exists() and other.exists())

    def test_the_dry_run_lists_the_ignored_files_removal_would_delete(self):
        path = self.agent("a9", "--detach")
        (path / "__pycache__").mkdir()
        (path / "__pycache__" / "m.pyc").write_text("x")
        out = self.tf().stdout
        self.assertIn(f"worktree {path} (detached): removable", out)
        self.assertIn("ignored, removal deletes: __pycache__/", out)

    def test_it_refuses_inside_the_agent_worktrees_in_both_modes_and_removes_nothing(self):
        own, other = self.agent("a10", "--detach"), self.agent("a11", "--detach")
        for where in (own, self.agents):
            for args in ((), ("--apply",)):
                with self.subTest(where=where, args=args):
                    result = self.tf(*args, cwd=where)
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn(".claude/worktrees", result.stderr)
        self.assertTrue(own.exists() and other.exists())

    def test_a_worktree_whose_head_reflog_holds_a_commit_no_branch_reaches_is_kept(self):
        # #378: commit, then reset --hard: HEAD is back on main, a status is clean, only the reflog holds the work
        lost, plain = self.agent("a12", "--detach"), self.agent("a13", "--detach")
        (lost / "app.txt").write_text("v2\n")
        git("commit", "-qam", "work", cwd=lost)
        git("reset", "-q", "--hard", "HEAD~1", cwd=lost)
        self.assertIn(f"worktree {lost} (detached): kept, unique commits", self.tf().stdout)
        self.assertIn(f"worktree {plain} (detached): removable", self.tf().stdout)
        self.tf("--apply")
        self.assertTrue(lost.exists())
        self.assertFalse(plain.exists())

    def test_a_standalone_agent_branch_whose_own_reflog_holds_a_commit_no_branch_reaches_is_kept(self):
        # #382: the worktree is gone, the branch tip is back on main, only the branch's own reflog holds the work
        path = self.agent("a15", "-b", "worktree-agent-a15")
        (path / "app.txt").write_text("v2\n")
        git("commit", "-qam", "work", cwd=path)
        git("reset", "-q", "--hard", "HEAD~1", cwd=path)
        git("worktree", "remove", str(path), cwd=self.main)
        git("branch", "worktree-agent-b15", cwd=self.main)
        out = self.tf().stdout
        self.assertIn("branch worktree-agent-a15: kept, unique commits", out)
        self.assertIn("branch worktree-agent-b15: removable", out)
        self.tf("--apply")
        self.assertIn("worktree-agent-a15", self.branches())
        self.assertNotIn("worktree-agent-b15", self.branches())

    def test_it_refuses_when_the_caller_is_an_isolated_agent_even_through_dash_c_to_the_main_worktree(self):
        # #379: the caller's directory is what counts, not the one -C moves to
        own = self.agent("a14", "--detach")
        for args in ((), ("--apply",)):
            with self.subTest(args=args):
                result = self.tf(*args, cwd=own, dash_c=self.main)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("isolated agent", result.stderr)
        self.assertTrue(own.exists())
        self.assertEqual(self.tf(cwd=self.sibling.parent, dash_c=self.main, caller=self.main).returncode, 0)

    def test_it_stops_when_the_main_worktree_is_not_on_the_base_branch(self):
        git("checkout", "-q", "-b", "other", cwd=self.main)
        self.assertEqual(self.tf().returncode, 2)

    def test_it_never_passes_a_forcing_flag(self):
        src = Path(TF).read_text()
        body = src[src.index("def worktree_cmd"):src.index("def closes")]
        for flag in ("--force", '"-D"', "unlock", "prune", '"-f"'):
            self.assertNotIn(flag, body)


class Docstrings(unittest.TestCase):
    def test_checks_docstring_says_what_about_gh_is_unverified_and_its_version(self):
        # #48: what `checks()` assumes about `gh pr checks` was read, never run; the docstring must say so
        loader = importlib.machinery.SourceFileLoader("tf_module", TF)
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("tf_module", loader))
        loader.exec_module(module)
        doc = " ".join(module.GitHub.checks.__doc__.split()).lower()
        for text in ("not verified", "2.102.0", "json at exit 8", "no [required] checks reported"):
            with self.subTest(text=text):
                self.assertIn(text, doc)


class Usage(unittest.TestCase):
    def test_every_command_that_takes_a_body_file_says_it_may_be_stdin(self):
        out = sh(TF, "--help", cwd=tempfile.gettempdir()).stdout
        for command in ("issue create", "issue comment", "pr create", "pr edit", "pr review"):
            with self.subTest(command=command):
                line = next(l for l in out.splitlines() if l.strip().startswith(f"tf {command} "))
                self.assertIn("--body-file", line)
                self.assertIn("stdin", line)

    def test_the_issue_list_usage_line_names_its_columns(self):
        out = sh(TF, "--help", cwd=tempfile.gettempdir()).stdout
        line = next(l for l in out.splitlines() if l.strip().startswith("tf issue list "))
        self.assertIn("number, title, labels, creation date", line)

    def test_the_issue_view_usage_line_says_what_a_comment_shows(self):
        out = sh(TF, "--help", cwd=tempfile.gettempdir()).stdout
        line = next(l for l in out.splitlines() if l.strip().startswith("tf issue view "))
        for text in ("time and author", "local records hold no author"):
            self.assertIn(text, line)

    def test_the_dash_c_usage_line_says_relative_paths_resolve_from_it(self):
        out = sh(TF, "--help", cwd=tempfile.gettempdir()).stdout
        line = next(l for l in out.splitlines() if l.strip().startswith("tf [-C PATH]"))
        self.assertIn("relative", line)

    def test_the_exit_3_sentence_states_the_one_second_gate_wait(self):
        out = " ".join(sh(TF, "--help", cwd=tempfile.gettempdir()).stdout.split())
        rule = out[out.index("Exit 3 is a STOP"):]
        for text in ("one exception", "`CI did not finish within`", "`tf pr gate` once more", "second exit 3 is a STOP"):
            with self.subTest(text=text):
                self.assertIn(text, rule)


if __name__ == "__main__":
    unittest.main()
