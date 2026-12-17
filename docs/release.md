# Release

A merged change reaches the agents only after a release. Sessions run the
installed copy under `~/.claude/plugins/cache/`, not the repository, and with
marketplace auto-update off, as on the maintainer's install, nothing moves
that copy forward on its own. The release rule itself (when a release is
needed, the bump, the sequencing, the release line) is stated once, in
[`skills/workflow/SKILL.md`](../skills/workflow/SKILL.md), Handoffs, "Release".
What follows is what a human does.

- **Where the version lives.** `version` in `.claude-plugin/plugin.json`,
  and nowhere else. It must stay: without it `claude plugin validate
  --strict` failed on a scratch copy.
- **Reaching the agents.** When the manager reports a release, run
  `claude plugin update teamflow@teamflow --scope project`, then start a
  fresh manager session. Agents never run the update, since it changes your
  install. For an auto-approved run the manager states the update in its
  final report and waits for no answer. Otherwise it asks you to confirm or
  skip it before review.
- **Not tested.** Not verified here: these points come from the Claude Code
  docs, which a research-lead session read and this page did not re-check
  (the manifest's `version` overriding the marketplace entry's, the cached
  copy staying until the string changes, whether auto-update is on by default
  for a marketplace, and the update command's behaviour), and from one
  scratch-copy run of `claude plugin validate --strict` without `version`.
  Whether `/reload-plugins` refreshes subagent definitions is untested, so a
  fresh session is required. No live impl-lead or manager has run the release
  sequencing, the four release-line forms (a version line can also accompany
  a named unmerged PR), the manager's check of the line, or the main-worktree
  update. The Queued merge procedure (`tf pr gate`, then `tf pr view`,
  with one re-read) has not been run live either, nor
  `tf pr gate` on an already-queued auto-merge, nor the full
  `behind` round (`behind` itself was observed once, on a scratch repository:
  see the next bullet).
- **Arming on APPROVE: one scratch run on GitHub (spike #226).** `tf pr review`
  arming auto-merge, exit 4, and the no-arm notes are tested against a fake
  `gh` (`tests/test_tf.py`, `test_approve_*` and related), and now also ran on
  2026-12-17 against `Ribhu-Labs/teamflow-scratch` (public, set up with
  `tf setup --forge github --apply`: the first dry run and apply created the
  labels and files and reported the ruleset as waiting for
  `.github/workflows/gate.yml` on `main`; after the setup commit was pushed to
  `main` with a plain `git push`, as there was no ruleset yet and no PR could
  target an empty repository, the second `--apply` printed `create ruleset
  'teamflow: reviewed and gated'`). Version: `gh version 2.107.0
  (2026-12-10)`, which the implementer read with `gh --version`, against the
  brief, which had said not to call `gh`; the human decided on #226
  (2026-12-17) that this line stays, and the rule that agents never call `gh`
  directly is unchanged. The implementer ran every command
  below through `tf`; PR numbers are the scratch repository's; each
  experiment PR was approved by `tf pr review --verdict APPROVE` in a role
  exception from the human (#226, 2026-12-17). A hook was merged first
  (scratch PR #2): `scripts/gate.sh` fails while a file named `FAIL` exists,
  so a red gate holds an armed auto-merge open. One run each, UTC times:
  1. *Arm on a fresh PR* (scratch PR #1). `TF_GATE_WAIT=0 tf pr gate 1` at
     20:10:01, seconds after `tf pr create`: exit 3, `gate: pending`, the
     `gate` check `state: QUEUED`. So the check existed already; "before any
     check exists" was not reproduced, because the check appears within
     seconds. `tf pr review 1 --verdict APPROVE` at 20:10:16 (the gate still
     pending or just finished, not read between): exit 0, `auto-merge
     requested`. The next `tf pr view 1` showed `state: merged`, so how long
     it stayed armed was not observed.
  2. *Push after arming* (PR #3, red gate). Armed at 20:13 (exit 0,
     `auto-merge: on`, `merge state: blocked`). A plain push of a new commit
     at 20:14:20: `tf pr view 3` showed a new head, `teamflow/code-review:
     none`, `auto-merge: on`. Still armed.
  3. *Merge of the base into the branch* (PR #3). Scratch PR #4 merged first;
     the merge of `origin/main` into `exp/a` was pushed at 20:15:53: `auto-merge: on`,
     `merge state: blocked`. Still armed. `merge state: behind` was not seen
     on PR #3 (it read `unknown` after PR #4 merged and `blocked` after the
     push). It was seen on PR #6 (item 7): `behind`, with `tf pr gate 6`
     exit 0, `gate: pass`.
  4. *`failure` status, fix push, APPROVE* (PR #3). `tf pr review 3 --verdict
     REQUEST_CHANGES` on head 62353f9: exit 0, `teamflow/code-review:
     failure`, `auto-merge: on`. The fix push (FAIL removed, head e341a78,
     gate `pass`) showed `teamflow/code-review: none`, `auto-merge: on`, still
     open. `tf pr review 3 --verdict APPROVE --sha e341a78...` at 20:17:31:
     exit 0, and the PR read `merged` within 20 s. Not separable: `tf pr review`
     arms at every APPROVE, so this cannot show that GitHub merges without
     re-arming. Only the armed state before the APPROVE, `on`, was observed.
  5. *`error` status* (PR #3). `tf pr claim 3`, then `tf pr release 3`: the
     status read `error (review abandoned without a verdict)`, `auto-merge:
     on`. Still armed. What the error status would do to a PR whose head is
     otherwise approved was not run.
  6. *Second `--auto`* (PR #3, head f15720b, red gate). After the arming
     APPROVE (exit 0), `TF_GATE_WAIT=60 tf pr merge 3` twice: both exit 0,
     `auto-merge enabled; GitHub merges once every required check passes`, and
     `auto-merge: on` after each. A no-op as far as `tf` shows. The re-arm at
     the head after the fix push (item 4, exit 0) also succeeded.
  7. *Stacked PR.* Not run as asked: `tf pr review` on a stacked PR arms
     nothing (`#6 targets exp/d, not main: auto-merge not enabled`, exit 0),
     and `tf pr merge 6` refused with exit 3 (`targets exp/d, not main: merge
     its dependency first`), so an auto-merge armed against the dependency's
     branch cannot be made through `tf`. Observed instead: after PR #5 (the
     dependency) merged, PR #6 read `exp/s -> main` (GitHub retargeted it;
     whether the branch was deleted was not read), `auto-merge: off`, `merge state: behind`. `tf pr
     merge 6` then armed it (exit 0, `auto-merge: on`, still `behind`, open).
     A push merging `origin/main` into it (head 1cad74d, 20:20) left `auto-merge:
     on`, `teamflow/code-review: none`, `merge state: blocked`.
     `tf pr review 6 --verdict APPROVE` on that head exited 4: `GraphQL: Base
     branch was modified. Review and try the merge again. (mergePullRequest)`;
     the next `tf pr view 6` showed `state: merged`. This is the same sequence
     the manager recorded on this repository's PR #406. What merged it (the
     earlier arm, pinned to the old head, or the failed call) was not
     observed.
  8. *`--match-head-commit` after the head moves.* Every arm `tf` makes pins the
     head it read (`bin/tf`, `merge_args`). PR #3 was armed at head f15720b and
     the head moved three times (items 2, 3, 4) with `auto-merge: on` shown
     throughout; the PR then merged at the head e341a78 after a fresh arm that
     exited 0. PR #6 likewise merged at 1cad74d after an APPROVE whose arm failed (exit 4, item 7).
     Whether the original pin keeps blocking, refuses or is replaced was not
     separated, since `tf` cannot approve a head without arming it again, and
     `tf` does not show the pinned commit.
  Not run: R3 (`gh api repos/<slug>/rules/branches/<base>` on a repository with
  no rules: no raw `gh`; the scratch repository had a ruleset by the time the
  question could be asked). Not run: whether an armed auto-merge survives a
  force-push, a close and reopen, a retarget while armed, or a conflict
  (outside R1). Unverified, as before: that `--auto` merges an already-clean PR
  at once (PR #1 read `merged` at the first `tf pr view` after arming, a few seconds
  later, which fits but does not show it); the rules endpoint on a
  repository without ruleset support (the first dry run, with the repository
  private, reported `rulesets unavailable ... HTTP 403` in the human's
  relay on #226, and `tf pr review`'s handling of that was not run); and
  classic branch protection, which `tf` does not detect. The `tf pr merge`
  paths for a ruleset lacking a context or unreadable are tested only against
  the fake `gh`. One repository, one run per item, CI finishing in about ten
  seconds: not a statement about other repositories or timings.

- **Forgejo mode, tested against a fake.** `tf` on Forgejo was written from the
  v15.0.11 source and tested against `tests/fake_forgejo.py`; one run on
  2026-12-09 on one scratch repository (Forgejo 15.0.12) covered setup labels,
  every `tf issue` verb and `tf pr` up to a merge (PR #363). Unverified: a real
  CI pass, branch protection, `behind`, stacked-PR retargeting; the workflow
  rules' `behind` path for Forgejo (`skills/workflow/SKILL.md`, *Forgejo
  `behind`*) has not been run.

No tag, changelog or extra gate step is needed; `git log` is the record.
