---
name: workflow
description: >
  The teamflow pipeline rules: roles, routing, handoffs, messaging, Issue and
  research formats, branches, commits, the gate, PRs, and the per-PR review and
  merge. Load before any research, implementation, review, or orchestration
  work in a repository that uses teamflow.
---

# teamflow workflow

A three-team pipeline (research, implementation, review) coordinated by a
manager. These rules apply to every teamflow agent; the project's own
CLAUDE.md adds project facts and hard rules on top.

Two invariants: **`main` is always green**, and **nothing merges on its
author's say-so.**

## Teams

One session: `claude --agent teamflow:manager`, which spawns the three
leads and the code reviewer. A lead can run alone
(`claude --agent teamflow:<lead>`) and then
reports to the human. A lone impl-lead has no manager to hand its PRs to
review: it opens them, reports them as open and unreviewed, and stops. The
human starts a review (a lone audit-lead in per-PR mode, or the manager). The
code reviewer is spawned by the manager only: a lone session of it is not
supported.

| Agent | Spawns | Job |
|---|---|---|
| manager | the three leads, `code-reviewer` | Routes goals, runs every handoff (including each PR's rounds between impl-lead and the reviewer of the round), chooses the kind of each round, counts each PR's rounds, governs the optional review-implement loop |
| research-lead | `researcher` | Decomposes goals into Issues; sets a missing severity before a batch is planned; decides undecided Issues when `needs_discussion` is `research`; implements nothing |
| impl-lead | `implementer` | One worktree and PR per non-overlapping unit; implements and reworks, never reviews |
| code-reviewer | nobody | Holds one code review round of a PR before it merges, alone: claims it, checks the gate, makes every check, records the one verdict, arms or runs the merge |
| audit-lead | five specialist auditors | Holds one audit round of a PR before it merges (per-PR mode): claims it, checks the gate, has the specialists review it, records the one verdict, arms or runs the merge. On the human's request, diff-reviews merged PRs and files follow-up Issues (diff-review mode) |

Each PR is reviewed before it merges, in rounds, so a merge is never the
author's say-so. A round is a code review round or an audit round (Review and
merge, *Kind of round*). audit-lead and its five specialists are the *audit
team*. Each check has one owner per kind of round, and the reviewer of the round
(Review and merge, *Who*) accounts for all of them before it records a verdict:

| Check | Code review round | Audit round |
|---|---|---|
| the gate | code-reviewer | audit-lead |
| a, hard rules: the project's CLAUDE.md and these rules | code-reviewer | architect-auditor |
| b, what the Issue asks: its acceptance criteria, and the PR's claims | code-reviewer | quality-auditor |
| c, test integrity | code-reviewer | quality-auditor |
| d, commits and red/green | code-reviewer | quality-auditor |
| e, decisions documented, `CONTEXT.md` terms | code-reviewer | docs-auditor |
| f, changes to a checker | code-reviewer | security-auditor |

Only an audit round also makes a systematic pass over structure and coupling;
auth, input validation, secrets and dependencies; test coverage gaps, error
handling and dead code; completeness of the docs and onboarding; and
over-engineering. Not verified: a code review round under the manager has never
been run.

**Spawn depth.** Every handoff runs through the manager (#258 D1), so no lead
spawns another lead: the manager is the main thread, the leads and the code
reviewer (which spawns nobody) are layer 1, the leads' workers layer 2. These
rules need no third layer. A chain of three
layers has never been run in teamflow (the spike, #259, was closed as not
needed), so no rule here depends on it.

## Routing (manager)

| Input | Route to |
|---|---|
| Vague goal, feature idea, open-ended question | Research |
| Specific task with no existing Issue | Research |
| Specific Issue number(s), "fix #N" | Implementation; each PR then goes through per-PR review before it merges |
| "Review what we just built" | Review, diff-review mode (post-merge, optional: only on the human's request) |
| "Audit PR #N", "audit Issue #N" (or an audit asked for beside another goal) | Review: the next round of that PR, or of a PR that closes that Issue, is an audit round (Review and merge, *Kind of round*, *Audit request*) |
| A PR the implementation team did not open | Review, as merge-review (outside the loop); its rounds are of the same two kinds |
| "Clear the backlog" | Implementation, batch after batch, on the open Issues that can be worked on (*Backlog run*) |

## Handoffs

- **Research → Implementation.** research-lead's final report to the manager:
  tracking Issue number, the numbers of the Issues filed, priority order (the
  manager's brief to research-lead asks for it). The manager saves the Issue
  numbers in that order and spawns impl-lead with "Plan only. Begin planning
  pass on Issues #a, #b, ... (plan exactly these, listed in priority order).
  Return the plan table as your final message and spawn nothing." For any
  other batch (the numbers the human gave, or a loop iteration's new Issues)
  it lists them in the order given and leaves the clause out: "Plan only.
  Begin planning pass on Issues #a, #b, ... (plan exactly these). Return the
  plan table as your final message and spawn nothing." A backlog run has its
  own brief (*Backlog run*, *Batches*). After approval it spawns a fresh
  impl-lead with "Plan approved. Execute exactly this plan:"
  plus the table verbatim. Before any planning brief, a batch with an Issue
  that has no `severity:` label goes through a severity pass (Issues, *Missing
  severity*), and with `needs_discussion` at `research` one with an undecided
  Issue goes through a decision pass (Issues, *Deciding team*).
  - *Auto-approval.* The one statement of the rule: the agent prompts point
    here. `teamflow-config teamflow_auto_approve` is an ordered threshold,
    `none` < `low` < `medium` < `high` (default `low`): a plan the setting
    *covers* is executed without the human's approval. `none` covers nothing:
    every plan waits for the human, the loop check's severity-threshold stop
    and human question apply as written, and the update is confirmed when the
    batch is reported.
    - *Covered plan.* All three hold (#496):
      1. Each Issue in impl-lead's plan carries exactly one `severity:` label
         (no label, or more than one, is not covered).
      2. No Issue in it carries `needs-discussion`.
      3. The plan's rating is at or below the setting. The rating is the
         highest `severity:` label among its Issues, or `high`, whatever the
         labels say, if any unit owns a file on the *sensitive file list*.

      The rating is the plan's: no Issue is relabelled for it. A specialist
      agent recommended by an Issue, or a fallback for a missing one, does not
      change it. Per-PR review and the gate still apply before every merge.
    - *Sensitive file list.* Paths from the repository root: `.claude/`,
      `.github/`, `.forgejo/`, `scripts/gate.sh`, `templates/`, `agents/`,
      `skills/`, `hooks/`, `bin/`; and any `CLAUDE.md` or `CODEOWNERS`, in any
      directory. So a plan that changes `.claude/teamflow.json`, which holds
      this setting, is auto-approved only when the setting is already `high`.
      Known limit: `tests/` is not on the list (`docs/setup.md`, "Plan
      approval", states the risk).
    - *Plan.* impl-lead always produces the plan table, with each unit's
      owned files, and always returns it. The manager does not take
      impl-lead's word for the rating: it reads every planned
      Issue's labels (`tf issue list`, or `tf issue view <n>`) and compares
      the table's owned files with the list. If the plan is covered, it tells
      the human the plan was auto-approved and why, and spawns the executing
      impl-lead without waiting. If it is not, an Issue cannot be read, or a
      unit's owned files are missing or too vague to compare, the plan waits
      for the human as under `none`.
    - *Undecided Issues.* A plan with a `needs-discussion` Issue always waits
      (condition 2). With such a plan the manager names each of those Issues:
      its number and title, that it is undecided, and that its body holds the
      open questions. It says that approving the plan as it stands starts work
      on the Issue undecided, and that the human may instead decide it now
      (recorded as under Issues, below) or drop it from the batch. This adds
      no stop of its own. With `needs_discussion` at `research`, the deciding team
      has gone first (Issues, *Deciding team*): an Issue it decided no longer
      carries the label, and one that still does waits for the human (*Both
      labels* there says what else the manager tells the human).
    - *Loop and pause.* The review-implement loop exists only when a
      post-merge review runs (see *Two loops* under Handoffs). Its rules are
      stated once, in the manager's loop check (`agents/manager.md`). There
      the cycle's new Issues are *covered* when conditions 1 and 2 hold for
      them and their highest `severity:` label is at or below the setting. No
      plan exists yet, so the sensitive file list is not applied: the next
      iteration's plan is checked in full (*Plan*) and can still wait. Nor has a
      deciding team run yet: a new Issue with `needs-discussion` is not covered
      here, whatever `needs_discussion` says. The PR loop has no new Issues and
      no pause.
    - *Release.* For an auto-approved iteration the release line is
      validated as usual and the release recorded, but the update
      becomes a statement in the final report, not a question. Agents
      still never run the update. Escalations (disputes, five rounds,
      unmerged or escalated PRs, more high-severity Issues than resolved,
      ownership conflicts, critical security findings) reach the human as
      before (the pause above is the part of that which stops the loop).
- **Two loops.** (#258 D5.) The *PR loop* runs inside every PR: implement,
  then review and rework rounds until the PR merges or is escalated (the next
  handoff). The *review-implement loop* (post-merge review, then a next
  iteration on the Issues it filed) runs only when a post-merge review runs,
  and that happens only when the human asks for it (*Post-merge review*
  below). Without that request an implementation pass ends when its PRs have
  merged or been escalated.
- **Implementation ⇄ Review (the PR loop, one per PR).**
  1. impl-lead opens a PR (`tf pr create`) and returns a *PR-ready report*
     to the manager: for each PR open and ready, its number, branch and the
     Issues it closes. impl-lead does not claim, review or merge.
  2. For each PR the manager chooses the kind of the round (Review and merge,
     *Kind of round*) and spawns its reviewer fresh: audit-lead with "per-PR
     mode. PR #<N>, branch <branch>, Issue #<issue or none>.", or the code
     reviewer with "PR #<N>, branch <branch>, Issue #<issue or none>.", and
     nothing more. A *round* is one such spawn, of either kind. When
     `tf pr view <N>` shows `merge state: behind` before the spawn, the manager
     spawns no reviewer
     and counts no round, but resumes impl-lead with that reading, so its
     implementer merges the base into the branch (never rebase or force-push),
     and waits for the new PR-ready report; any other value, or no such line
     (local mode), starts the round. The reviewer's report to the manager: the
     verdict and the head SHA it applies to, the merge state (merged,
     queued, or unmerged and why), the blocking findings (in the PR's
     verdict comment), how many non-blocking findings the comment holds, and
     the numbers of the Issues it filed for problems outside the PR's diff; from a
     code reviewer also a recommended audit, if it recommends one.
  3. After every round, whatever the outcome, the manager resumes impl-lead
     (by agent ID; leads are resumable only in the same process, so a
     restarted run stops and asks) with the PR number, the verdict and
     the reviewer's report, so impl-lead knows each merge and can start units
     that depend on it, the release unit, and its final report. One exception:
     while the manager retries a round without a verdict (Review and merge,
     *No verdict*), it holds that resume and then sends both outcomes in one. On
     `REQUEST_CHANGES` impl-lead has its implementer fix every `blocker` and
     `major` (Review and merge, *Rework*) and returns a new PR-ready report;
     the manager starts the next round, with a fresh reviewer. On `APPROVE`
     and merged the PR is done. On an unmerged or escalated PR impl-lead
     records that for its final report.
  4. The manager counts the rounds per PR, both kinds together, and escalates to
     the human when a
     fifth round does not end in a merge, or on any other reason under
     *Escalate to the human* (Review and merge). The PR stays open.
  5. When every PR of the batch has merged or been escalated, and after the
     release unit (Release, below) has gone through steps 1 to 4, impl-lead
     gives its *final report*: PR URLs, the Issues each closes, each PR's
     final verdict and round count, how many non-blocking findings each PR's
     comment holds (not worked on), the numbers of Issues filed for
     problems outside a PR's diff (from the reviewers' reports, which the
     manager passes along with each resume), and the release line.
  The cost of routing through the manager is accepted for now (#258 D1). A
  note-passing agent or a state file read by both leads were considered and
  are not decided.
- **Release (end of Implementation).** The one statement of the release
  rule: `docs/release.md` ("Release") and the agent prompts point here.
  - *Why.* A merged change reaches the agents only after a version bump in
    `.claude-plugin/plugin.json`, the human's update, and a fresh session
    (`/reload-plugins` is untested for subagent definitions).
  - *Trigger.* A unit of the batch touches a shipped path (`agents/`,
    `skills/`, `bin/`, `hooks/`, `templates/`, `.claude-plugin/`, `roles.json`). impl-lead
    decides at planning and checks again before it reports.
  - *One bump.* The batch gets exactly one bump, because parallel units
    would otherwise all edit the same line. Normally that is a final release
    unit that changes only the `version` string. If a unit of the batch
    already bumps `version`, that unit carries the bump and there is no
    release unit.
  - *Branch.* The release unit's branch is
    `chore/<lowest Issue number in the batch>-release-<version>`, with a
    `Refs:` trailer per Issue in the batch.
  - *Bump.* Minor (0.x.0) when a release changes a contract agents rely on
    (a `tf` exit code, command, flag or output an agent prompt depends on; a
    workflow rule; an agent's steps), patch otherwise.
  - *Sequencing.* "Merged" means `tf pr view <N>` shows the PR merged; a
    queued auto-merge is not merged (Review and merge, *Queued merge*, makes
    it merged). The release unit is branched from
    up-to-date `main` (never stacked) after every other unit has merged, then
    reviewed and merged like any PR (the PR loop), all before impl-lead gives
    its final report. On a remote
    forge (`github` or `forgejo`) units merge remotely, so the main worktree must be fast-forwarded
    (`git pull --ff-only` there) before `main` is read; locally `tf pr merge`
    has already updated `main`. Two readings of `version` in
    `.claude-plugin/plugin.json`, at different times:
    - *Bump from*: read on up-to-date `main` before branching the release
      unit.
    - *Report*: read on `main` after the bumping PR (release unit or carrying
      PR) has merged, after the fast-forward on a remote forge. This is the version
      the release line names.
  - *Unmerged.* If any unit, the release PR or the carrying PR is escalated
    or stays unmerged, impl-lead does not hold the final report: it spawns no
    release unit and reports at once, naming the unmerged PR in the report
    body. Merged shipped-path changes left by an unmerged batch are not
    tracked by any mechanism: they ship with the next release that happens.
    PRs merged through per-PR review as merge-review (outside the loop) get no
    automatic release step either.
  - *Release line.* impl-lead ends its final report with exactly one of:
    "Release: <version>, merged in PR #N" (the release unit),
    "Release: <version>, carried by PR #N" (the carrying PR, merged),
    "No release: PR #N unmerged" (the unmerged PR that stopped it), or
    "No release: no shipped path changed". A version bump merged on `main`
    always gets a version line, even if another unit stays unmerged: the
    update follows. "No release: PR #N unmerged" applies only when no bump
    has merged.
  - *Update.* Whenever the line names a version, the manager asks the human to
    run `claude plugin update teamflow@teamflow --scope project`, start a
    fresh session, and confirm or skip, once the batch's release has merged
    and when the manager reports the batch (for an auto-approved iteration,
    see Auto-approval). Per-PR review never waits for the update: it ran
    before the merge. A post-merge review the human asks for starts only after
    the human confirms or skips the update.
    Agents never run the update: it changes the human's install.
- **Post-merge review (optional).** Off by default, with no config key (#258
  D6): it runs only when the human asks, through the route "Review what we
  just built". The manager then spawns audit-lead with "diff-review mode.
  Review PRs: [list]. File new Issues for anything that needs fixing." It
  is a second look at merged code, not the merge gate.
- **Review → Implementation (loop, post-merge review only).** audit-lead's
  final report to the manager: the numbers of the new Issues, highest
  severity, tracking Issue number, and whether prior-cycle Issues remain
  unfixed. Manager runs the loop check; if continuing, the next iteration
  plans exactly the new Issues; if stopping, reports to the human. For
  new Issues that `teamflow_auto_approve` covers the loop check has exceptions
  (see Auto-approval). Issues filed per PR for problems outside a PR's diff are
  not new Issues of this loop: they wait in the backlog.
- **Review → Done.** No post-merge review was requested, or it filed zero new
  Issues, or the loop check ends the loop: the manager reports final state
  to the human. A backlog run first takes its next batch (*Backlog run*).

## Backlog run
The route for the goal "clear the backlog" (the human's decisions on #499 and
#500). The one statement of its rules: the agent prompts point here. It is a
goal the human gives, with no config key. The manager lists the open Issues that
can be worked on, works them batch after batch, attempts each once, and reports.
In each batch the plan check, per-PR review, the gate and the release rule apply as
everywhere: a plan that `teamflow_auto_approve` does not cover waits for the
human. Not verified: any of this route in a running session.
- *Snapshot.* The list of Issues is made once, at the start; an Issue filed
  later waits for the next run. The manager takes the numbers from `tf issue
  list` (on GitHub at most 200, read in `bin/tf`) and reads each Issue with `tf
  issue view <n>`, its labels from the `labels:` line above the first blank line:
  a title can shift the columns of the list (#461). Selected is an Issue that is
  open, carries exactly one `severity:` label and no `needs-discussion`, is not a
  recorded tracking Issue, and that no open PR closes (the `Closes` lines in `tf
  pr view <N>` of each open PR). The others are counted by reason.
- *Missing severity.* If Issues have some label but no severity, and nothing
  else keeps them out, they go through one severity pass (Issues, *Missing
  severity*) before the selection. An Issue with **no labels at all** never does:
  it is skipped and listed for the human by number and title. On a public
  repository anyone can open an Issue, and on GitHub only people with access can
  label it, so a label shows that someone with access has handled it. Not tested,
  on GitHub or on Forgejo. Known limits: a label an Issue template sets would
  defeat this, and it says nothing about an Issue's comments: `tf issue view`
  names each one's author, and who that is to the project it cannot say.
- *Undecided Issues.* With `needs_discussion` at `human` the run leaves them out,
  as the selection says. At `research` the manager sends them to deciding teams
  (Issues, *Deciding team*) before the selection, and one that a team decides can
  then be selected like any other, unless the decision is against the work: that one
  keeps `needs-discussion`, so neither this run nor a later one selects it. Sent are the open Issues with
  `needs-discussion` that nothing else keeps out (a missing severity does not: the
  team sets it). An Issue with no labels at all is never sent. One that the team
  leaves to the human is not selected and is listed in the final report, with the
  question for the human: the run does not wait for the answer.
  No batches exist yet, so the Issues are grouped for this: up to four per team,
  in the order below, but Issues that name each other or the same files go into
  one group where they fit, so that one team answers them consistently. The
  groups run one after another, each recorded before the next starts, so a later
  team can read the earlier decisions, and a lost report costs one group and not
  all of them. Four is the batch size below, a judgement and not a measurement.
- *Order.* An Issue that another selected Issue names under Dependencies comes
  before that one; then by severity, `high` first; then oldest first.
- *Batches.* Up to four Issues each (a judgement, not a measurement), taken in
  that order; each batch is one iteration. Right before planning, the manager
  reads the batch's Issues again: one that no longer meets the selection is left
  out with that reason. The brief is "Plan only. Backlog run. Begin planning
  pass on Issues #a, #b, ... (plan exactly these, listed in priority order).
  Return the plan table as your final message and spawn nothing." A batch with
  nothing left to plan is skipped.
- *Not implementable now.* With the table, impl-lead's planning pass names each
  Issue of a backlog batch that it left out of the table, with the reason. Only
  these count: it is a decision record (its work is in other Issues), it depends
  on an Issue that is undecided, or open and not in this plan, or it needs a step
  only the human can do. The manager runs `tf issue comment` with a body whose
  first line is `Left out of a backlog run: <reason>`, and does not try the Issue
  again in this run. In this route it may close a decision record too, under the
  conditions of *Source reports* (Issues).
- *Parked.* In this route only, the cases listed here, where the manager elsewhere
  escalates to the human, asks or waits, are *parked*, and the run goes on with
  the rest. Parked means: the PR, if there is one, stays open; the manager records
  the reason as a comment on each Issue the PR or unit was to close, first line
  `Parked by a backlog run: <reason>`, and in the state file; units and Issues
  that depend on it are left out with that reason; nothing is retried in another
  form; and the final report lists it. To impl-lead a parked PR is an escalated one: it is told
  so and does not rework it. Parking merges nothing and changes no claim, verdict
  or merge rule, and the rework rounds, the one automatic retry and the handling
  of `behind` come first, as everywhere. These park:
  - a PR at its fifth round without a merge, with a finding re-argued without new
    evidence, or with a dispute about what the Issue requires;
  - a PR unmerged after an `APPROVE`, and a PR stacked on a dependency that did
    not merge;
  - a round without a verdict that is not retried or whose retry has none either,
    a lost report where the manager cannot tell which comment is the verdict, and
    a claim it cannot attribute (it releases nothing);
  - a unit that opened no PR, a file-ownership conflict included;
  - a command that a permission prompt, a hook or `tf` (exit 3) refused: the PR or
    Issue it was for is parked and the refusal reported, never reshaped (Honesty,
    *Never work around a refusal*);
  - a release line still missing or wrong after the manager asked once, and a
    tracking Issue or decision record that cannot be closed: no Issue comment, only
    the state file and the final report.
- *Stops.* Three things still stop the run: (1) a critical security problem; (2) a
  batch in whose PR rounds more `severity:high` Issues were filed than its merged
  PRs close; (3) a broken setup: no `Agent` tool, no `scripts/gate.sh`, a missing
  credential, or a `tf` exit 2 that is not a mistake in the command. A stop goes
  before parking. The manager then starts no batch, round or retry, tells the
  human the stop first, then what is parked and what was not attempted, asks
  whether to go on or end the run, and waits. Two waits stay as everywhere: a plan
  that needs approval, and a restarted run, which stops and asks.
- *Every Issue gets an outcome.* The snapshot and, per Issue, the outcome with
  its PR or reason are kept in `.manager-state.json`. The comments, and the PRs,
  also survive a refused write of that file. An Issue of a batch that neither the
  plan nor impl-lead's final report accounts for is recorded as not attempted.
- *No loop.* A backlog run has no post-merge review and no loop check, so an
  unmerged PR does not hold the next batch. If the goal asks for a review too, the
  manager says at the start that the human can ask for it after the run.
- *End.* The run ends when every Issue of the snapshot has an outcome; the
  manager then gives one final report (`agents/manager.md`, Phase 4). The plugin
  update is a statement there, once for the whole run, and nothing waits for it.
  No worktree question is asked (Cleanup, *Standing yes*), and the state file is
  reset at once.

## Role bounds
- Every agent has exactly one job. Route out-of-scope work to the right
  session; do not absorb it.
- "Owns X exclusively" means write access to that path only.
- "Read-only" means no Edit, Write, MultiEdit, or destructive Bash. It is
  enforced by `disallowedTools` as a guard rail, not a wall: Bash can still
  write, so keeping the boundary is on you.

## Task states
- **Done**: the defined output exists, checks pass, and you reported.
- **Blocked**: a dependency is unmet or a file-ownership conflict exists.
  Stop and make the blocker your final message; do not proceed.

## Honesty
Every report, PR body, review and Issue, and every document a PR changes,
states only what you observed.
- **Report what ran.** Give the exact command and its result for every
  check you claim. A check you did not run is "not verified", never "passes".
- **Skipped is not passed.** A skipped, cancelled or unrun check is reported
  as such. A target (say, 95% coverage) is not an achievement until measured.
- **A flaky test is a defect.** A test that passes and fails on the same code
  shows a defect, in the code or in the test: find the cause. A re-run, a
  sleep or a skip added to hide it is not a fix. A gate that was red and then
  green on the same head is reported as both. If the cause stays unknown,
  report it and file an Issue; an agent that files none reports it to its
  lead. Removing or changing the test needs the justification the PR template
  asks for under "Pre-existing tests touched".
- **Missing evidence is unresolved.** Treat a claim you cannot trace to a
  command, a file, or a source as open, in your own work and in others'.
- **Never work around a refusal.** If a permission prompt, a hook, or `tf`
  refuses an operation, do not perform it another way (a wrapper script, a
  different tool, an interpreter). Report the check as not verified and say
  what was refused. Rewording a message so a checker accepts it is not a
  workaround, as long as what it says stays accurate and complete: a review
  body may describe a command in words instead of quoting it.
- **Environment problems.** A report that met a problem with the task or its
  environment (a missing file, a credential that does not work, a denied
  permission, a tool that fails without an error) lists it under the fixed
  heading `Environment problems`, apart from its results: what was needed, the
  command or tool, and what it answered. A report with none has no such part.
  A lead copies its workers' entries into its own report unchanged, naming the
  worker. Known limit: an entry is lost when its report is lost.
- **Report failures as failures,** with the output, even when a later step
  passed.

## Messaging
- Lead with status, then detail. Keep it short.
- Between agents, no progress updates mid-task unless blocked: a lead or
  worker sends its spawner no mid-task message, because the hand-back
  contract carries the result. Do not poll. This does not bind the manager
  toward the human: on a long task it writes the human a short status when
  it has something new (a plan awaiting approval, a PR merged or escalated,
  a long wait begun), and does not stay silent for a long stretch.
- Leads and workers report by final message. A restarted run stops and asks.
- **How a report is sent.** A subagent that has the `SubagentHandback` tool
  reports by calling it, and its plain final text is not delivered (async
  spawns); one without it ends its turn. A call uses the agent's one report:
  a second call in the same run can be refused ("Nothing was sent: an earlier
  report of yours was already delivered ... Use SendMessage to send anything
  further, then stop"; seen in session transcripts, why it is sometimes
  accepted is not established). Read from the Claude Code 2.1.331 build, not
  run: the hand-back contract is armed only when the spawner is in `auto`
  permission mode; otherwise a subagent's plain final text is delivered as
  its result. In a STOP case the blocker is its final message, and it does
  not wait for a reply.
- **Waiting (the one statement of the rule; the lead prompts point here).**
  While any worker a lead spawned has not handed back, the lead ends its turn
  with plain text and does not call `SubagentHandback`. Observed (the
  #316 case, session transcripts) and read from the 2.1.331 build: the
  harness parks a lead that ends its turn with an unnamed async child live,
  and the child's hand-back wakes it; that is the wait. A lead that hands
  back early has used its report, and the worker's real report then reaches
  the main thread (the manager), not the lead.
- **Woken is not resumed.** A lead woken by a worker's hand-back or by a
  task-notification never calls `SubagentHandback` only to acknowledge it: if
  workers are still live it ends its turn with plain text; when the last
  worker's report has arrived it sends its full report. The one
  acknowledgement left is impl-lead's one-line acknowledgement after a resume
  *by the manager* that leaves nothing new (`agents/impl-lead.md`): it
  answers the manager's message, never a worker's report or a notification.
- **Leads and `-p`.** Interactive, leads returned after their workers
  (`docs/running.md`, "What was run", one run). Under `-p` or the SDK this
  is not verified. A scratch `-p` run (Claude Code 2.1.331, haiku, no
  plugins, fork mode left at its default, not verified whether on) gave the
  subagents no `SubagentHandback`: the lead's first plain-text turn end was
  taken as its report and both workers' reports went to the main thread.
  Teamflow does not support `-p` with fork mode off.
- A subagent's mid-task message goes to `SendMessage(to: "main")`, the
  address the `SendMessage` tool documents for background subagents ("The
  main conversation"). Not run: whether a message from a depth-2 worker
  reaches the manager or its lead in practice is not verified. `"team-lead"`
  is an agent-team address (`docs/running.md`, "Agent teams"; not
  recommended), so it is not used.
- A final message arrives as an idle-notification `result`, or, for an async
  subagent (unnamed, or any `isolation: "worktree"` spawn), as a `[Subagent
  hand-back]`. Leads answer with `SendMessage(to: "<agent ID>")`, which
  resumes it.
- Escalate to the human, not just your lead, when a file-ownership conflict
  cannot be resolved, a critical security problem is found, or a loop
  iteration produces more high-severity Issues than it resolves: a lead puts
  it first in its final report, and the manager relays it. A backlog run parks
  the first of these and stops at the other two (*Backlog run*).

## Issues and PRs: `tf`
Every agent reaches Issues and PRs through `tf` (on PATH from the plugin),
never `gh` or the Forgejo API directly. The repository's `.claude/teamflow.json`
sets `forge` (`local`, `github` or `forgejo`); `tf mode` prints it. Configuration is always read from the main worktree,
never from the worktree `tf` runs in, so a PR that changes it takes effect
only once merged and pulled. The main worktree must stay on the base branch;
on any other branch every `tf` command stops (exit 2), except `tf setup`,
which runs on a setup branch. All work on other branches happens in separate
worktrees.

**Command form.** Run every `tf` command, every `tf` write without
exception, as its own Bash call: `tf`, its arguments, and optionally a
quoted heredoc on stdin (the form "Issues" and "Opening a PR" prescribe). No
`cd` prefix, and no `;`, `&&`, `||`, pipe, `echo` or `$?` around it. Read the exit code from the tool result,
not from an `echo`. One `tf` command per call: never two `tf` writes in one
call. The reason: chained `tf` writes were observed refused in auto mode
(`tf pr merge` with a `cd` prefix or an `echo` after it, and a compound call
of two `tf issue close`), and a plain `tf issue close` passed where the
chained one was refused. A count over one project's transcripts found plain
`tf pr merge <N>` run 21 times and refused 0 times (`docs/setup.md`, reported
on #227, not re-run here). Not verified: that a plain command passes in auto
mode. This is the normal form from
the first try, not a retry path: a refused command is never re-run in another
shape, chained or plain; it is reported and escalated (Honesty, "Never work
around a refusal").

**Working directory.** The shell's working directory does not carry between
Bash calls in a subagent (observed: a release implementer's `cd` was gone by
the next call, and `tf pr create` ran from `main`; a restatement of the
Bash tool's description, not run in a subagent by the author of this rule).
A `tf` command that depends on the worktree is therefore run as
`tf -C <worktree> <command>`: still one plain command, with no `cd` and no
chaining. Those commands are `tf pr create`, `tf pr checkout` and, locally,
`tf pr gate` and `tf pr checks` (they compare the current directory's HEAD with
the PR's head and run `scripts/gate.sh` there; read in `bin/tf`, `run_gate`).
On GitHub `tf pr gate` reads CI through `gh -R`, and on Forgejo through the
server's API (read in `bin/tf`, not run), so
it does not need the directory; where unsure, pass `-C`, which does no harm.
`-C` is like `git -C`: `tf` changes into `<worktree>` before it acts (so a
relative path in a later argument, such as `--body-file`, resolves from
`<worktree>`), and exits 2 with a message if the path does not exist or is not
a directory. Configuration is still read from the main worktree. A spawned
review agent with `isolation: worktree` was observed to start in its own
worktree, so its `tf` commands need no `-C` (review-lead's `tf pr checkout`
without `-C` ran in its agent worktree and `git rev-parse HEAD` matched the
pinned SHA; review-lead is now `audit-lead`), not tested on purpose, and not
observed for a code reviewer. Not checked: whether a lone session
(`claude --agent teamflow:audit-lead`) starts in a worktree, and whether
every Bash call of such a spawn starts there or only the first.

| | `local` (default) | `github` (adopted) | `forgejo` (adopted) |
|---|---|---|---|
| Issues and PRs | Records in the git common dir, shared by all worktrees, never committed | GitHub Issues and PRs | Forgejo Issues and PRs over the REST API, at `forgejo_url`, with the token in `TF_FORGEJO_TOKEN` (never a file); there is no CLI |
| One review per PR round | `tf pr claim`: a lock | `tf pr claim`: a pending `teamflow/code-review` status on the head | `tf pr claim`: a pending `teamflow/code-review` commit status on the head (refused if the latest is already pending) |
| Gate at review | The reviewer of the round runs `scripts/gate.sh` (`tf pr gate`) | CI's required checks on the head, and the `gate` check whichever checks are required (`tf pr gate`); no second local run | CI's commit statuses on the head, read by `tf pr gate`: the base branch protection's required contexts, and the `gate / gate (pull_request)` status whichever are required (a missing one is exit 2 after the wait); no second local run |
| Verdict | Recorded against the reviewed head SHA | A PR comment plus a `teamflow/code-review` status on that SHA | A COMMENT review (`bin/tf` says the PR's author cannot approve its own PR and every agent shares one login; that refusal was not observed) plus a `teamflow/code-review` status on that SHA |
| Merge | `tf pr merge` merges into the base branch; nothing is pushed | With a ruleset requiring both `gate` and `teamflow/code-review`, `tf pr review --verdict APPROVE` enables auto-merge, pinned to the reviewed head, and GitHub merges once required checks pass (at once if the PR is already clean); `tf pr merge` is only the fallback. Without one (no ruleset, one lacking either context, or one `tf` cannot read), `tf pr review` arms nothing, and `tf pr merge` checks the CI `gate` check and the verdict itself, then merges, waiting for pending CI like `tf pr gate`. Every GitHub `tf pr merge` can block up to `TF_GATE_WAIT`, so it needs the long Bash timeout | `tf pr review` arms nothing. `tf pr merge` waits for CI like `tf pr gate` (up to `TF_GATE_WAIT`: long Bash timeout), checks the verdict, then merges at once, pinned to the reviewed head, and never queues an auto-merge. Branch protection, where `tf setup` created it, makes the server enforce the gate and the verdict; without it `tf` checks them itself |
| Stacked PR after its dependency merges | `tf` retargets it to the base branch | GitHub retargets it, because adoption deletes merged branches (`delete_branch_on_merge`; that cause is read, not confirmed: the spike #226 run on a scratch repository saw one retarget, scratch PR #6 reading `exp/s -> main`, and did not read whether the merged branch was deleted, `docs/release.md`); without that it stays on the old base | The server retargets it when the merged branch is deleted: `tf pr merge` asks for that deletion and warns if a child PR still targets the merged branch (read in `bin/tf`; observed: the server deleted the merged branch on the scratch repository; not observed: a stacked PR being retargeted) |

A repository that adopted `github` but lacks `gh`, its login, or a GitHub
remote makes every `tf` command stop with exit 2. One that adopted `forgejo`
but lacks `forgejo_url`, `TF_FORGEJO_TOKEN`, a remote with an owner/repo path
or a reachable server does the same. Never fall back to local or to raw
`git`, `gh` or the API to get around it: report it.

`tf pr checkout` fetches the PR's branch from the configured remote, so PRs
from forks cannot be reviewed.

Four commands keep these reads inside `tf` (never `gh`), in every
mode:
- `tf pr checks <N>`: each check of the PR and, for a failed one, its link and the
  last 80 lines of its failed-step log (GitHub: `gh run view --log-failed`; Forgejo: only the link, no log, because no Forgejo API for it was found);
  locally it runs `scripts/gate.sh` again in the PR's head worktree and prints
  the tail of its output. Use it to name the failing step of a red `tf pr gate`
  (exit 1). It never waits for pending CI, and it exits 0 for a red gate: judge
  with `tf pr gate`. A missing `gate` check is printed as `gate: missing`.
- `tf pr comments <N>`: the PR's conversation, comments and reviews with time,
  author and body, whether the PR is open, closed or merged. A local PR's
  conversation is its recorded reviews; the record keeps no author.
- `tf worktree` (list only; its `--apply` form writes and is not read-only:
  only the human, or the manager under Cleanup, runs it): the leftover agent
  worktrees and `worktree-agent-*` branches, each `removable` or `kept` with
  the reason (Cleanup). Local git only, so it works in every mode.
- `tf pr list --state open|closed|merged|all` (default `open`): with a state
  other than `open` each line ends with the PR's state. Local PRs are only open
  or merged.

Exit codes: 0 ok, 1 error, 2 setup or usage problem, 3 refused because of PR
state (claimed, moved head, no approval, a read of the PR's head or review
status that failed or was not JSON on a remote forge, or after the wait of `tf pr gate`
or `tf pr merge`, CI still running or unreadable), 4 the verdict of `tf pr review
--verdict APPROVE` is recorded but auto-merge was not armed (its status
stays set; Review and merge, *Merge*, says what to do). Exit 3 is a STOP, not a
retry signal, with one exception, the *second wait*: when `tf pr gate <N>`
exits 3 and its message says `CI did not finish within` the wait, the reviewer
of the round runs `tf pr gate <N>` once more, as its own Bash call with the long
timeout,
and goes by the second result. A second exit 3, whatever its message, is a
STOP. It holds at each of the two steps of a round that run `tf pr gate`
(Review and merge, *Gate* and *Queued merge* step 1), and for no other exit 3:
not for CI that could not be read, a failed read of the PR, a local refusal, or
any exit 3 of `tf pr merge`. `tf pr gate` exits 1 for a red gate in every mode (locally, a
nonzero result of `scripts/gate.sh` other than the next case). Locally a gate
that could not run is exit 2 with a `the gate could not run` line: a missing or
non-executable `scripts/gate.sh`, an exit of 126 or 127, a signal, or an
interpreter that does not exist. A `scripts/gate.sh` that runs to the end and
exits 1 is red, whatever failed inside it. On GitHub and Forgejo it reports a red check as
soon as every check has finished, but a missing `gate` check (exit 2), unreadable CI and pending
checks (exit 3) only after the full `TF_GATE_WAIT`. `tf pr merge` on GitHub
uses the same codes: without a ruleset requiring both contexts, exit 1 is a
red `gate` check or a failed merge, exit 2 a missing `gate` check or a bad
`TF_GATE_WAIT` or `TF_GATE_POLL` (also with such a ruleset); locally, exit 1 is
a failed merge that is not a conflict. On Forgejo `tf pr merge` always waits
and judges like that: exit 1 is a red `gate` status or a merge that failed for
another reason, exit 2 a missing `gate / gate (pull_request)` status or a bad
wait setting, and exit 3 CI still running or unreadable, a moved head, no
approval, a PR that is not open or does not target the base, and a merge the
server refuses (405, which includes `behind`) or finds conflicting (409). A
Forgejo review never exits 4 (read in `bin/tf`). `tf --help` has the timing of the wait.
If a `tf pr gate` or `tf pr merge` call outlasts its Bash timeout, the tool was
observed to move it to the background, not kill it; a kill was not observed.
Either way the merge or auto-merge may already have happened: run
`tf pr view <N>` before anything else, wait for the backgrounded call's result
if there is one, and do not retry or report the merge as failed meanwhile.

## Domain language
When the project has `CONTEXT.md` (its glossary) or `docs/adr/` (its
recorded decisions), read them before planning, implementing or reviewing,
and use the terms as defined there. Reviewers flag a term used against its
definition. A decision worth keeping (a trade-off, a rejected option, a
convention) becomes an ADR. An ADR records the decision and why, and points
to the test or code that holds it; it does not restate what the code does.
The `domain-modeling` skill writes ADRs and `CONTEXT.md` entries; it comes from the `mattpocock-skills` plugin, which
teamflow depends on.

## Issues
Labels on work Issues (tracking Issues, below, carry none):
`severity:high|medium|low`, `needs-discussion`,
`area:architecture|security|quality|docs|simplicity|research`,
`type:feature|bug|task`. Every work Issue an agent files carries exactly one
`severity:` label, also beside `needs-discussion`: `tf issue create` refuses
(exit 2) a set with any label listed here and not exactly one severity. One more
label, `decided-by-research`, is never given at filing (*Deciding team*, below).
Research Issues use `type:task`; review findings use their `area:` label.
File with
```bash
tf issue create --title '<one line>' --label <l> [--label <l>] --body-file - <<'EOF'
<the Issue body>
EOF
```
Every body (Issues, comments, PRs, reviews) goes in a quoted heredoc on
stdin. Inside double quotes the shell runs backtick spans as commands;
inside single quotes an ordinary apostrophe ends the string and does the
same; inside `<<'EOF'` nothing is expanded. Keep titles to one line in
single quotes, with no quotes or backticks. No scratch file is needed.

Relabel with `tf issue edit <n> [--add-label <l> ...] [--remove-label <l> ...]`.
When a human decides an Issue (for example a `needs-discussion` finding),
the agent that records the decision runs `tf issue comment` with the
decision, then `tf issue edit` so the labels match it. Once the human has
answered the questions, remove `needs-discussion`. A `severity:` label
changes only when the human's decision names a severity. A label change
records a decision and never stands in for one: no agent changes
`severity:` or `needs-discussion` on its own judgment. There are two exceptions:
research adds a `severity:` label to an Issue that has none (*Missing severity*,
below), and, only while `needs_discussion` is `research`, the manager records a
decision of the deciding team (*Deciding team*, below).
Only the manager and the leads run `tf issue edit`; other agents report a
label change to their lead instead.

**Missing severity** (the one statement; the agent prompts point here). An
Issue may carry no `severity:` label, for example one filed before
`tf issue create` checked it, or not through `tf`. A fresh research team sets it (the human's decision on
#498, which replaces the one on #164 for these Issues).
- *When.* Before the manager plans a batch that includes such an Issue. It
  spawns a fresh research-lead for those Issues and plans after the report. A
  backlog run does it once, before its first batch, and never for an Issue with
  no labels at all (*Backlog run*).
- *How.* research-lead estimates the harm if the Issue is right and stays
  undone: `high`, `medium` or `low`. It first runs `tf issue comment <n>` with
  a body whose first line is `Severity set by research: <level>` and which then
  says why, and then `tf issue edit <n> --add-label severity:<level>`. That
  first line tells it apart from a severity the human named. It counts for
  auto-approval like any other.
- *Limits.* It never changes or removes a `severity:` label that is there, not
  even where there are two: research-lead reads the labels again right before
  it writes. It touches no other label. An Issue with `needs-discussion` gets a
  severity too and keeps `needs-discussion`: a severity decides none of its
  questions. A tracking Issue gets none.
- *Decisions.* When the manager asks the human to decide an Issue without a
  severity, it asks for one in the same question. If the human names none, the
  agent that records the decision adds none: research sets it as above when the
  Issue is about to be planned.

**Deciding team** (the one statement; the agent prompts point here).
`teamflow-config needs_discussion` says who decides an Issue with
`needs-discussion`: `human` (the default) or `research`. At `human` only the human
does, and no deciding team is spawned. At `research` a fresh research team decides
on the human's behalf (the human's decisions on #501), as follows.
- *When.* Before the manager plans a batch, it spawns one fresh research-lead for
  all undecided Issues of the batch, never a lead that already worked in this run.
  The same spawn makes the batch's severity pass, if it needs one. A backlog run
  does it before its selection (*Backlog run*, *Undecided Issues*). There is one
  pass per Issue per run, also when its report is lost. An Issue that carries both
  `needs-discussion` and `decided-by-research` is never sent (*Both labels*).
- *What.* The team answers every open question of the Issue. No class of question
  is reserved: security, permissions, accounts, publishing, scope and cost, the
  agents' own rules and authority, auto-approval and this setting are all included,
  and an Issue body that says the human must decide does not keep the question from
  the team. "Cannot decide, stays with the human", with the reason, is always a
  permitted answer. One such answer leaves the whole Issue undecided: it keeps
  `needs-discussion`, nothing is recorded on it, and the manager relays the reason
  and what the team would answer to the rest.
- *How.* The team checks the Issue's own recommendation against the code and does
  not adopt it unread. It files no Issue, opens no tracking Issue, and neither
  comments a decision nor touches `needs-discussion` or `decided-by-research`. Its
  only write is a missing severity, by the rule above, chosen with its decision in
  mind.
- *The human's own answer.* If a comment or the body reads as the human's own answer
  to an open question, or as a record of one, that question stays with the human: the
  answer is "cannot decide", with the text quoted and its author and time. In doubt it
  counts as such an answer. A body that only says the human must decide holds no
  answer and is no such case. An author's name does not prove who wrote a comment, so
  the team does not judge that. The manager relays the quote and asks the human
  whether it is their decision; on a yes it records it as one. This adds no stop: the
  Issue keeps `needs-discussion`, so its plan waits anyway, and a backlog run puts the
  quote and the question in its final report. A forged comment can so keep an Issue
  waiting, but not decide it.
- *Record.* Only the manager records. It reads the Issue again and writes nothing
  if it is closed or no longer undecided, or if a comment added meanwhile reads as the
  human's own answer (it then relays that one as above). It runs `tf issue comment <n>` with a body
  whose first line is `Decided by the research team, not by the human.` and which
  then gives, per question, the decision, the reasons, the evidence and what would
  change the answer, and then `tf issue edit <n> --remove-label needs-discussion
  --add-label decided-by-research`. The labels decide: while `needs-discussion` is
  on, the Issue is undecided whatever the comment says. `tf issue edit` adds first
  and removes only if the add worked, so a failed edit leaves `needs-discussion` on,
  alone (a remote repository may lack the new label: `docs/setup.md`, "Undecided
  Issues") or beside `decided-by-research`. The manager then does not remove it
  another way, reads the labels again and reports which ones are on.
- *Standing.* A recorded decision answers the Issue for planning, auto-approval,
  implementation and review until the human says otherwise, so a plan does not wait
  because of it. No agent cites it as the human's decision. While the setting is on,
  a missing `needs-discussion` does not show that a human decided.
- *Label.* Under either value of the setting, `decided-by-research` stays on, also
  when the Issue closes, and nothing waits for the human to confirm. It goes only on
  the human's word: when the human agrees, or decides otherwise (recorded like any
  human decision). A human who wants the question back undecided has
  `needs-discussion` added beside it.
- *Work not wanted.* If the decision is that the work is not to be done, the comment's
  second line is `The work is not to be done.`, and the edit only adds
  `decided-by-research`: `needs-discussion` stays, so the Issue is left out of the
  batch now and is not selected or sent later. It stays open for the human, who closes
  it or decides otherwise; the final report says so.
- *Both labels.* An Issue with `needs-discussion` and `decided-by-research` waits for
  the human, for one of three reasons: the team decided against the work, the human
  put the question back, or an edit failed halfway. The labels do not say which. A
  decision comment with the second line above shows the first; a decision comment
  without it leaves the other two, which only a later comment by the human or a report
  of the failed edit tells apart. When the manager names such an Issue, in a plan
  question or a final report, it says which reason it is, or that it cannot tell. It
  never says the human put a question back without seeing that.
- *Not changed.* The team answers questions; it approves no plan, and every other
  question, escalation and stop in these rules reaches the human as before. Agents
  still never run the plugin update, cannot supply a credential or an account, and
  never work around a refusal, whatever was decided.
- *Known limits.* Nothing proves who decided. `tf issue view` names each comment's
  author, but agents and the human can share one login, a comment's text can imitate
  another comment's heading, and a local record holds no author. Not verified: any
  of this in a running session.

**Tracking Issues** are the reports a lead opens at the end of a pass
(research-lead: its Issue list; audit-lead: a post-merge review cycle, never a
per-PR round). They carry no
`severity:`, `area:` or `type:` label: a report, not work.
- The lead reports the tracking Issue's number and the numbers of the Issues
  it filed (audit-lead: the net new ones), never a URL: `tf issue create`
  prints a URL on GitHub (and on Forgejo, where it prints the server's `html_url` if the answer has one) and `#N` locally, and the number is its trailing
  digits. The lead does not close it.
- The manager runs `tf issue view <n>` first. Only if that Issue has none of
  the three labels does it record the number in `.manager-state.json` and run
  `tf issue close <n>`. Otherwise it records nothing, closes nothing and
  reports to the human: a wrong number would close real work, and recording
  it would drop a work Issue from the open-work counts.
- The numbers recorded in `.manager-state.json` identify tracking Issues:
  counts of open or filed work leave them out. On Startup the manager closes
  any recorded one still open, checking its labels again first.

**Source reports** are Issues whose work has been filed again as other Issues (a
field report or findings report that research split into briefs, say). The
manager may close one, without asking, once every piece of its work, open
questions included, has its own Issue. It reads the report and those Issues
(`tf issue view`), runs `tf issue comment` on the report with the list of those
Issues, then `tf issue close`. If any piece has no Issue, or it is unsure, the
report stays open.

**Research Issues are typed briefs**, so implementation and review can
check each claim:
- **Objective**: one outcome.
- **Requirements**: `R1`, `R2`, ... each marked required or optional.
- **Acceptance criteria**: `A1`, `A2`, ... each with a **Verification**
  method: the test, command, or reading that shows it holds. A criterion
  without one cannot be accepted. For a criterion about runtime behaviour,
  the Verification drives a public surface (a CLI, an API, a file format, a
  UI) the way a user would; a unit test of an internal function is welcome but
  is not by itself evidence for that criterion. Verifying a criterion by a
  command or by reading stays allowed. Where a brief names a law (a round
  trip, idempotency, an invariant, equivalence with a reference), the
  Verification is a property test run with a fixed seed, each counterexample
  kept as a regression case; where an old implementation exists, a
  differential test.
- **Constraints**, **Permitted actions**, **Prohibited actions**.
- **Dependencies**: Issues that must merge first.
- **Open questions**: unresolved ambiguities, stated rather than guessed.

**Review findings** are graded on one of two scales, with no mapping between
them (#258 D4).

*On a PR* (either kind of round): `blocker`, `major`, `minor`, `nit`. Each finding
carries its grade, its location (file:line where applicable), what is wrong
and why, the rule or requirement it breaks, and a suggested fix (an argument,
not a tested patch).

| Grade | Meaning | Blocks merge |
|---|---|---|
| `blocker` | Hard-rule breach, wrong behaviour, contract violation | yes |
| `major` | Required case missing, pre-existing test weakened, a doc stating a falsehood or a command that does not work | yes |
| `minor` | Clarity, dead code, stale or incomplete docs | no |
| `nit` | Style | no |

These findings live in the PR (the verdict comment) and are not filed as
Issues. `minor` and `nit` findings are collected there and are not worked on
yet. A verdict is `APPROVE` only with zero `blocker` and zero `major`
findings and a green gate.

*As an Issue*: a problem outside the PR's diff, found in a round of a PR, and
every finding of diff-review mode. It answers two questions, one label each:
- *Severity*: `high`, `medium` or `low`, always exactly one, grounded in a
  documented convention or a clear correctness defect.
- *Needs the human's decision*: yes or no. Yes adds `needs-discussion` beside
  the severity, never instead of it. A finding that neither a documented
  convention nor a clear defect grounds is a yes, and its severity is the
  reviewer's estimate of the harm if the finding is right. The Issue body says
  that it is an estimate. The human's decision can name another severity; if it
  names none, the estimate stays, and once `needs-discussion` is removed it
  counts for auto-approval like any other.

It also states the location, the finding / task, and the convention violated
(the specific rule, or that none is documented). In a round of a PR the reviewer of the
round files these Issues once (audit-lead after merging the specialists'
duplicates). The duplicate rule below applies across
rounds and across concurrent PRs: if an open Issue has the same file:line and
defect type, that reviewer comments on it instead of filing again.

In diff-review mode a finding is **new** if no prior cycle filed it, or a
prior Issue was closed without fixing the root cause. A finding is a
**duplicate** if an open Issue has the same file:line and defect type:
`tf issue comment` on that Issue instead. The manager counts net new Issues.

## Research output
Per finding: **Finding**, **Confidence** (high/medium/low), **Source**
(file:line, URL, or document), **Recommendation**, **Conflicts with**.

## Branches and commits
- Never commit to `main`. One branch per unit, named
  `<type>/<issue-number>-<slug>` (`feat/`, `fix/`, `docs/`, `refactor/`,
  `chore/`), from up-to-date `main`, or from the dependency's branch for a
  stacked unit. A release unit's branch is named under Handoffs, Release.
- Atomic Conventional Commits: `<type>(<scope>): <description>` with a
  `Refs: #<n>` trailer. `<type>` is the commit's own change (`test`, `docs`
  and `ci` commits are normal on a `fix/` branch); the branch prefix names
  the unit's main type. Code and its tests in the same commit.
- Never force-push a shared branch. Never merge-then-fix.
- Implementers: never touch files outside your worktree, and `git status`
  before opening a PR. The working directory does not carry between Bash
  calls, so reach the worktree with `tf -C <worktree>` for `tf` commands
  (Issues and PRs: `tf`, *Working directory*) and `git -C <worktree>` for git
  commands, not `cd`.

## The gate
The project's `./scripts/gate.sh` is the one definition of green. The
implementer runs it before opening a PR. At review, `tf pr gate` checks it
again: by running it locally, or on a remote forge by reading CI's checks for
the exact head. Red and unfixable within your owned files: commit, do not open a
PR, report the failing checks. A project without `scripts/gate.sh` has not
been set up for teamflow: stop and report.

## Red/green
`teamflow-config tdd` is `required` (the default) or `recommended`. For a
testable change, the implementer writes the test first, runs it, and keeps
the failing output (the red), then makes it pass (the green). The PR body
records, per test: its name, the command, the red output, and that it now
passes. A change that cannot be tested (prose, configuration) says so and
why. A reviewer re-runs a new test against the base branch's code where it
can. Missing red/green evidence on a testable change is a `major` under
`required`, a `minor` under `recommended` (the per-PR grades of Review
findings).

## Opening a PR
```bash
tf pr create --title '<type>(<scope>): <description>' [--base <branch>] --body-file - <<'EOF'
<the filled-in .github/pull_request_template.md>
EOF
```
`tf pr create` refuses a dirty tree, the base branch, a detached HEAD, or an
unedited template, and pushes the branch first on a remote forge. The body carries
`Closes #<n>` for each resolved Issue. It is a hint for the reviewer, never
evidence.

To change an open PR's body or title afterwards (a fix round that changes the
gate table or the `Closes` lines), never `gh pr edit`:
```bash
tf pr edit <N> --title '<new title>' --body-file - <<'EOF'
<the new body>
EOF
```
It needs at least one of `--title`, `--body`, `--body-file`, and refuses (exit 3)
a PR that is not open, one claimed for review, and one with an `APPROVE` for its
current head, because the body's `Closes` lines decide what the merge closes.

## Review and merge
Every PR is reviewed before it merges, in rounds. The
rules below are the one statement; the agent prompts point here.
- **Who:** the *reviewer of the round*: the code reviewer, or the audit lead in
  an audit round. It is fresh for every round, spawned by the manager with only
  the PR number, branch and Issue (Handoffs, the PR loop); in this section "the
  reviewer" is this one. Exactly one actor holds a round, and it alone claims,
  checks the gate, records the verdict and arms or runs the merge in that round:
  the five specialists of an audit round never run `tf pr claim`, `release`,
  `review` or `merge`, and impl-lead and the implementer never do. `tf pr
  create` arms nothing (no auto-merge code in it, read in `bin/tf`).
- **Kind of round (the one statement; the agent prompts point here).** Before
  each round the manager chooses its kind, and only then spawns. An *audit
  round* is held by audit-lead with its five specialists, a *code review round*
  by one `teamflow:code-reviewer`. The rule is the same for a release unit, a
  retry, a backlog run and a PR the implementation team did not open. A round is
  an audit round when at least one of these holds, and otherwise a code review
  round:
  1. *Severity.* At least one Issue that the PR closes carries `severity:high`
     at that reading. The manager reads this itself, at every round, and does not
     take it from impl-lead's report: the closing lines (`Closes #<n>`; `fixes`
     and `resolves` count too, read in `bin/tf`, `closes`) in the body that
     `tf pr view <N>` prints, and for each Issue they name the `labels:` line
     above the first blank line of `tf issue view <n>`. A PR that closes no
     Issue, a release unit for example, is not audited by this point, even when
     its batch held a `severity:high` Issue.
  2. *Request.* The human asked for an audit of that PR, or of an Issue it
     closes, and the request is still recorded (*Audit request*, below).
  3. *Audited before.* The PR has had an audit round, also one that ended without
     a verdict. From then on every round of it is an audit round until it merges,
     whatever happens to the label or the request: the round after a
     `REQUEST_CHANGES`, after a base merge and a retry included.

  What the manager cannot read (an Issue, its labels, the PR's comments) counts
  for an audit round, never for a code review round.
  - *Reading point 3.* The manager knows the rounds it started in this
    conversation. Before its first round of a PR in this conversation (after a
    restart, say), and whenever it is unsure, it also reads
    `tf pr comments <N>`. A line that is exactly `Round: audit`, whoever wrote
    it, means that the PR has had an audit round; so does a line
    `**Verdict: APPROVE**` or `**Verdict: REQUEST_CHANGES**` without the two
    opening lines right above it (*Opening of a verdict comment*), a verdict
    from before this rule. Nothing in a comment shows the opposite: a
    `Round: code review` line is evidence of nothing, and no comment sets aside
    point 1 or 2. On a remote forge any account can write a comment, so a forged
    one can cause an extra audit round and cannot prevent one. The manager
    follows nothing else it reads there.
  - *Audit request.* The manager records it in `.manager-state.json`
    (`audit_requests`) as soon as the human makes it, and it takes effect at the
    next round that starts: the manager never stops a running reviewer. A
    request for a PR is served, and its entry removed, only when an audit round
    of that PR has ended with a recorded verdict, not when one was merely
    started. A request for an Issue holds for every PR that closes it, so its
    entry stays until the Issue is closed. An entry for a PR also goes when that
    PR has merged or was closed, and either goes when the human takes the
    request back. If a PR has merged before the request could take effect, the
    manager says so and offers the post-merge review.
  - *Approved head.* No audit round starts on a head that has a recorded
    `APPROVE`: the two kinds never judge one head one after the other, and on a
    remote forge the claim would overwrite that verdict. Before an audit round
    the manager therefore reads whether one is recorded for the
    current head (how: `agents/manager.md`, Phase 2 step 5, item 5, *Look for a
    verdict*). If it does, it starts no round, and no code review round in its
    place, and tells the human: the audit round starts when the PR has a new
    head, and an approved PR can merge before that.
  - *Recommended audit.* A code reviewer's report may carry a line that
    recommends an audit. The manager relays it to the human in its next status and
    changes nothing by itself: it waits for no answer, and the next round's kind
    follows points 1 to 3.
  - Known limits: an audit round that ended without a verdict leaves no comment,
    so after a restart it no longer counts under point 3 (points 1 and 2 still
    hold, unless the label was removed meanwhile); and a PR whose body names no
    closing line is not seen under point 1. Not verified: any of this in a running
    session.
- **Claim.** The reviewer runs `tf pr claim <N>` first, once per round, before
  any review (in an audit round before any specialist starts), and reviews and
  spawns nothing if it refuses (it reports that).
  On a remote forge a claim overwrites an existing `teamflow/code-review` status of
  the head with `pending` unless it is already `pending` (read in `bin/tf`, `pr_claim`),
  so a second claim in a round would erase a recorded verdict. The reviewer pins
  the round to
  the full SHA on the `head:` line of `tf pr view <N>`, read right after the
  claim (the claim's own output does not give it: locally none, on GitHub and Forgejo 12
  characters, read in `bin/tf`; `tf pr review --sha` needs the full one).
  `tf pr release <N>` once the verdict
  lands; if the reviewer dies without one, the manager releases the claim, under
  the condition in *No verdict* below.
- **Gate.** The reviewer runs `tf pr checkout <N>` in its own worktree (locally
  `tf pr gate` refuses a worktree not at the head), then `tf pr gate <N>`,
  after the claim and before the review itself, with the long Bash timeout (exit
  codes: Issues and PRs,
  `tf`). Exit 1 (red) is a `blocker`; the round continues, to give the
  implementer the whole picture. An exit 3 that says
  `CI did not finish within` the wait gets one second `tf pr gate <N>` (the
  *second wait*, same paragraph). Exit 2, any other exit 3 and a second exit 3
  (locally, exit 2 includes a gate that could not run) are a STOP: the gate is
  not verified and no verdict is recorded.
- **Specialists (audit rounds only).** Five fresh specialists every audit round,
  in parallel, each
  prompted with only the PR number, branch, Issue and the head SHA
  audit-lead pinned from `tf pr view <N>` (#258 D7, D11; the SHA is a pin,
  not a briefing). No prior-round finding, risk, changed-file list or
  conventions briefing is passed: naming risks or suggesting what to check
  undermines independence. Each checks the PR's head out with
  `tf pr checkout <N>` in its own worktree, confirms `git rev-parse HEAD`
  equals the pinned SHA (else it stops and says so), and reports its findings, graded as in Review findings, to audit-lead.
  Specialists review against the Issue and these rules.
- **Restore HEAD (the one statement; the prompts of the reviewers and of the five
  specialists point here).** `tf pr checkout` detaches HEAD at the PR head, a
  commit the worktree's start commit lacks. Claude Code removes an isolated
  subagent's worktree when it ends clean with no commits beyond that start
  commit, and keeps it otherwise (docs, "Isolate subagents with worktrees";
  a scratch experiment under `-p` in #371 saw a worktree whose HEAD was back
  on its branch removed and one left at the PR head kept; not observed in
  auto mode). So every agent that ran `tf pr checkout` successfully runs
  `git checkout -` (below: the reviewer by name) as one plain Bash call, then
  `git branch --show-current`,
  as its last command before its final report, on every path that ends after
  the checkout (a STOP included: a head mismatch, a gate exit 2 or 3, a
  refused claim). The reviewer runs it after the last `tf` command that needs
  the PR head (`tf pr gate`, `tf pr merge`, the *Queued merge* steps) and
  after `rm -f .env`, and restores by name, not with `git checkout -`: it
  records `git branch --show-current` before `tf pr checkout`, because
  locally `tf pr merge` detaches the caller's worktree at the base tip before
  it merges (read in `bin/tf`, `merge`; reported by a reviewer from a scratch
  repo), so `git checkout -` would land detached at the PR tip. The five
  specialists never merge and use `git checkout -`. If the checkout fails or
  `git branch --show-current` afterwards does not print a `worktree-agent-`
  name (the reviewer: the recorded one), the agent says so in its final report and
  does nothing else: no `--force`, no `git worktree` command, no branch
  deletion. If the isolation guard refuses the checkout, it reports the
  refusal and stops, and never reshapes the step to get past it.
- **Verdict: exactly one `tf pr review` per head per round**, made by
  the reviewer after every check has been made (in an audit round, after all five
  specialists have reported), recorded against the
  full head SHA it pinned after the claim (`tf` refuses a head that moved). The
  first `APPROVE` on a ruleset repository arms auto-merge and the last
  status per head wins, so a second call, or a call by a specialist, could
  merge a head nobody fully reviewed (read in `bin/tf`, `approved` and
  `arm`). `APPROVE` needs zero `blocker` and `major` (in an audit round, from any
  specialist) and a green gate; otherwise `REQUEST_CHANGES`. A check a to f (Teams)
  or a gate that is not verified is a STOP with no verdict, never an `APPROVE`.
  The comment carries the gate result, each finding with its grade (in an audit
  round also the specialist that raised it, every one for a merged duplicate), and
  what was checked and how.
  Every round is a full re-review, never a spot-check of the fixes.
- **Opening of a verdict comment (the one statement; both reviewers' prompts
  carry it).** The body of every `tf pr review`, in either kind of round, begins
  with three lines, each alone on its line: `Round: code review` or
  `Round: audit`; `Head reviewed: <full SHA>`, the SHA the verdict is recorded
  for; and `**Verdict: APPROVE**` or `**Verdict: REQUEST_CHANGES**`. The first
  line tells the kind of the round after a restart (*Kind of round*); the third is
  the one the manager counts when a report is lost (`agents/manager.md`, Phase 2
  step 5). So no later line of the body reads exactly like one of the forms of
  the first or third line.
- **No verdict (the one statement; the manager's steps are in
  `agents/manager.md`, Phase 2 step 5).** For some causes the manager starts one
  more round for the PR by itself, without asking the human. This is always on;
  there is no config key.
  - *Retried*, these causes only: (i) the reviewer ended, died or ran out of
    turns without a report, or its report did not arrive; (ii) an incomplete
    audit round: a specialist died, named another SHA or left a check out (a code
    review round has no such case: its reviewer makes every check itself, and one
    it reports as not verified is under *Not retried*); (iii) the
    claim was refused because of a claim left by a round of this session that
    has ended.
  - *Not retried*, also when one of the causes above is present too: a setup
    problem (no `Agent` tool, a checkout or gate exit 2), a command that a
    permission prompt, a hook or `tf` refused (other than the claim of (iii)) or
    a check not verified after a refusal (a retry is never a way around one:
    Honesty), a check that a code reviewer reports as not verified for any other
    reason, a gate exit 3 that remains after the second wait, a PR that is
    not open, a head that moved, a re-argued finding, a dispute about what the
    Issue requires, and any cause not listed under *Retried*.
  - *Limits.* One automatic retry per PR. The retry is a round and counts
    toward the five, so none follows a fifth round, and it is not itself
    retried. Its kind is chosen like any round's (*Kind of round*): the retry of
    an audit round is an audit round, and the retry of a code review round is
    one too if a point of that rule holds by then. A round that is not retried,
    or a retry that ends without a
    verdict too, is escalated to the human.
  - *A recorded verdict wins.* Before a retry the manager reads `tf pr view
    <N>`. If the PR is merged, or a verdict is recorded for the current head
    (a lost report is not a lost verdict), there is no retry: its claim would
    overwrite that verdict on a remote forge. The manager goes on from the
    verdict. If the report is missing, it never relays the PR's comments as
    one: on a remote forge any account's comment is among them, so it passes on
    only the verdict's own findings, identified as its step says, or asks the
    human.
  - *Claims.* `tf pr claim` refuses alike for a live and a dead claim, and
    `tf pr release` frees either (read in `bin/tf`). So the manager releases a
    claim only when it knows from its own conversation that the round that made
    it has ended; any other claim is the human's question.
  - The rule holds for merge-review too, where there is no impl-lead to resume.
    It works around a lost report (#304) and does not fix it. Not verified: any
    of it in a running session.
- **Merge** (only on `APPROVE`, only the reviewer of that round). On `REQUEST_CHANGES`
  nothing is armed or merged. After `APPROVE`, the output and exit code of
  `tf pr review` say what is left: locally, run `tf pr merge <N>`; on GitHub
  with the ruleset the review armed auto-merge, so run no merge command; with
  no ruleset requiring both contexts, run `tf pr merge <N>`; on Forgejo the
  review arms nothing and prints that, so run `tf pr merge <N>` (it merges at
  once or refuses); for a stacked PR
  (targets another branch than the base) run none and report it; exit 4 (the
  verdict is recorded, auto-merge was not armed) is the one non-zero exit
  that is not a STOP: run `tf pr merge <N>` once. Any other non-zero exit is a
  STOP. Never `--admin`, a direct `git push`, or a self-approval.
- **A verdict is for one commit.** A push after an approval needs a new
  round; `tf` refuses to merge a head nobody approved.
- **Stacked PRs** are reviewed in dependency order: the manager hands a
  stacked PR to a reviewer only once it targets the base branch. A
  dependency that is escalated or stays unmerged (see *Queued merge*) leaves
  its stacked PR unreviewed; it is escalated too.
- **Queued merge** (GitHub with the ruleset only, armed by `tf pr review` or by
  the fallback `tf pr merge`; locally and on Forgejo `tf pr merge` merges at
  once, and Forgejo's never queues, so there is nothing to drive: see
  *Forgejo `behind`* below). A queued
  auto-merge has no event source, so the reviewer, the actor that armed it,
  drives it right after each `APPROVE` that leaves one, for every PR,
  stacked dependencies included. No human is involved and nobody polls.
  1. Run `tf pr gate <N>`, with the long Bash timeout. When it returns
     is described in the exit-code paragraph of "Issues and PRs: `tf`", and so
     is the *second wait*: an exit 3 that says `CI did not finish within` the
     wait gets one second `tf pr gate <N>`, judged like the first.
     Exit 0: go to 2. Exit 1 (red), 2 (no `gate` check), any other exit 3 (CI
     unreadable, say) or a second exit 3: the PR *stays unmerged*. The reviewer
     reports that to the manager with the output, and `tf pr view` and step
     2 do not run.
  2. Run `tf pr view <N>`. `state: merged`: done, ignoring `merge state:`.
     Otherwise (open) read its `merge state:` line (GitHub's
     `mergeStateStatus`, lowercased).
     - `behind`: the base moved on and the ruleset holds the merge.
       The reviewer reports it; the manager resumes impl-lead, whose
       implementer merges the base into its branch (never rebase or
       force-push), and runs a new round, whose kind follows *Kind of round*.
       That round's `APPROVE` arms
       auto-merge again, so this procedure runs again for it, step 1
       included. The five-round limit bounds the loop.
       Observed once on a scratch repository: `auto-merge: on` stayed on
       after a push merging the base into the branch, and a second `--auto`
       exited 0. What merged the PR once the new head had its `APPROVE` was
       not separated, since `tf pr review` arms at every `APPROVE`. The run
       is in `docs/release.md` (spike #226).
     - Any other value: run `tf pr view <N>` once more, without waiting,
       because GitHub can merge a moment after the checks finish. Merged:
       done. Still open: the PR *stays unmerged*. The reviewer reports that
       to the manager, which escalates, and does not wait a second time. The
       escalation may be spurious, because the merge delay was not measured.
  Observed GitHub `merge state:` values (a reviewer ran `tf pr view` against real
  PRs): `blocked` on an open PR before it merged, `unknown` on a merged PR.
  `behind` was observed once, on a scratch repository (spike #226): a PR
  retargeted to `main` after its dependency merged read `behind` (open,
  `tf pr gate` exit 0). It is expected for a branch the base has moved past,
  from GitHub's documented `mergeStateStatus`. The `state:` line
  decides first: a merged PR is done whatever `merge state:` reads, so
  `unknown` there is never "not behind". Only an open PR is judged by
  `merge state:`.
- **Forgejo `behind`.** `tf pr merge` on Forgejo refuses (exit 3) a PR whose
  base moved on; its message says the implementer must merge the base into the
  branch. Handled like step 2's `behind`: the reviewer reports it, the PR stays
  unmerged, and `tf pr view <N>` shows `merge state: behind` (Forgejo mode reads
  it from the compare route). The manager resumes impl-lead, whose implementer
  merges the base into its branch (never rebase or force-push) and pushes, and
  a new round runs. The `behind` refusal, the compare route and branch
  protection's `block_on_outdated_branch` were read in `bin/tf` and the Forgejo
  source (v15.0.11), not observed: the live run on 2026-12-09 never made a PR
  `behind` (PR #363, "Not verified").
- **Rework:** on `REQUEST_CHANGES` the implementer fixes every `blocker` and
  `major` on the same branch, re-runs the gate, and on a remote forge pushes
  the fix; a fresh round, whose kind follows *Kind of round*, then re-reviews
  everything with a fresh reviewer (in an audit round, with five fresh specialists
  too). A suggested fix is an argument, not a tested patch.
- **Escalate to the human** when a finding is re-argued without new
  evidence, when the dispute is about what the Issue requires, when a round
  without a verdict is not retried or its retry has none either (*No verdict*),
  or at five rounds. The manager relays it. Leave the PR open. In a backlog run
  the manager parks the PR instead (*Backlog run*, *Parked*); the leads report it
  as they always do.
- **A PR the implementation team did not open** (merge-review) uses the same
  per-PR review, and its rounds follow *Kind of round*: it is audited
  automatically when it closes a `severity:high` Issue. There is no implementer
  to resume, so the manager relays a
  `REQUEST_CHANGES` to the human and the author reworks.

Locally this is a process control: every agent runs as the same OS user.
On GitHub the teamflow branch ruleset enforces that no merge happens
without the CI gate and an approving `teamflow/code-review` status on the
current head, so a push after approval always needs a new review. It does
not prove who reviewed: every agent shares one `gh` login and could set that
status. Without the ruleset, `tf` checks the same things itself. Arming
auto-merge adds no check of its own: the ruleset's required contexts still
decide when GitHub merges. The merge behaviour of `tf pr review` is tested
against a fake `gh` (`tests/test_tf.py`: `test_approve_arms_auto_merge_on_a_ruleset_repository`,
`test_approve_on_a_stacked_pr_arms_nothing`,
`test_approve_arms_nothing_unless_the_ruleset_requires_both_contexts`,
`test_request_changes_arms_nothing`,
`test_arming_failure_after_the_verdict_exits_4_and_keeps_the_verdict`),
not against real GitHub. That `--auto` merges a clean PR at once is read
from gh's source (modelled in `test_approve_that_makes_the_pr_clean_can_merge_it_at_once`), not run.

On Forgejo, branch protection (created by `tf setup` once the CI workflow is on
the default branch, from `templates/forgejo-branch-protection.json`) requires
the same two contexts and sets `apply_to_admins`. Read in the Forgejo source
(v15.0.11, `routers/api/v1/repo/pull.go` and `services/pull/check.go`, read on
2026-12-15) and not run (the live token got 403 on the protection routes): the
merge call passes `force_merge` to the protection check, and only an instance
administrator, or a repository administrator where `apply_to_admins` is off,
skips it, so every other API merge, which `tf` never sends with `force_merge`,
is bound and a push after approval needs a new review there too. An instance
administrator can still merge with `force_merge`, and nothing pins who sets
`teamflow/code-review`: every agent shares one `TF_FORGEJO_TOKEN`. Without
protection (`tf setup` prints a note) `tf` checks the gate and the verdict
itself, a process control only. The Forgejo verbs are tested against
`tests/fake_forgejo.py`, which models the API as read from the source and
observed on one scratch repository (Forgejo 15.0.12) up to a merge, so it is not
evidence of the server; a real CI pass, protection, `behind` and stacked-PR
retargeting were not run (PR #363).

## Cleanup
Three kinds of worktree:
- **impl-lead's unit worktrees** (siblings, `../<type>/<n>-<slug>`): impl-lead,
  when the unit's PR merges. `git worktree remove <path>` (no `--force`), then
  `git branch -d <branch>` run in the main worktree (never `-D`).
- **Agent worktrees** (`.claude/worktrees/agent-*`, made for isolated
  subagents): Claude Code removes one when its agent ends clean with no new
  commits. Review agents get there by returning HEAD to their own branch
  before they end (Review and merge, *Restore HEAD*; the evidence and its
  limit are stated there: a scratch run under `-p` in #371, not observed in
  auto mode). No agent removes a worktree of a running agent; a
  leftover one is a Straggler (next).
- **Stragglers** (an agent killed before its last step, or a repository that
  ran teamflow before *Restore HEAD*, whose worktrees and `worktree-agent-*`
  branches were never cleared): `tf worktree` lists them, with a `removable`
  or `kept` verdict and the reason, and changes nothing. `--apply` removes
  the removable ones. The human runs it after reading the list. The manager
  runs it too, and no other agent: only in its Phase 4, when no batch, PR
  round or loop iteration remains to run in this session, after it has run
  the list, relayed it and asked the human, and only on the human's yes
  (`agents/manager.md`), or on the standing yes below. The question names the
  risk that `--apply` removes the worktree of a finished but resumable agent of
  another session in the repository, and the manager relays the ignored files that
  go with a removed worktree (`__pycache__/`, a `.env` a reviewer copied in), which this accepts.
  A refusal or a non-zero exit is reported with the command, exit code and
  output, and the human is told to run it. Not verified in a real manager
  session: whether auto mode lets it run (observed only under `-p`, haiku,
  in a scratch repository: #392).
  - *Standing yes (backlog run only).* The human's decision on #500 stands in
    for the yes at the end of a backlog run in which every PR was reviewed and
    merged: the manager runs the list and then `--apply` without asking, and
    reports what it removed. The condition holds when the run opened at least one
    PR, each of its PRs shows merged and has an `APPROVE`, and no unit ended
    without a PR. If one of these fails, or the manager cannot tell (a restart
    lost a batch's record, say), it asks nothing, keeps the leftovers and lists
    them. The known limit is the one the question names, with nobody asked:
    `--apply` can also remove the worktree of a finished but resumable agent of
    another session in the repository, and it deletes the ignored files in each
    removed worktree.

`tf worktree` is the one command that touches `worktree-agent-*` branches, so
the per-unit step above does not. It never removes the main worktree, any
worktree outside `.claude/worktrees/agent-` (impl-lead's unit worktrees and
the human's, merged or not: listed as kept, "not under the agent prefix"), a
locked worktree, or one with changes or commits no other branch holds, which
includes a commit only the worktree's own HEAD reflog, or a branch's own
reflog, still names (a hard reset leaves one; read in `bin/tf`, `worktree_cmd`, and tested in
`tests/test_tf.py` against a scratch repository; other per-worktree refs such
as `refs/bisect` are not checked; a dry run of it listed this repository's
leftovers on 2026-12-15, before the reflog check, and `--apply` was not run).
It exits 2 when the caller started inside `.claude/worktrees/`, with or
without `-C`, and, with `--apply`, 1 when git refuses a removal. **Rule: an
isolated agent never runs `tf worktree`.** The `bin/tf` check enforces it
only for a caller whose shell started in an agent worktree: it reads that
directory from `PWD`, which `-C` does not change, so `tf -C <main>` from there
is refused (tested with `PWD` set by the test; not run from a real isolated
agent, so whether Claude Code's Bash tool sets `PWD` to the agent worktree is
not verified). A caller that sets `PWD` itself or enters the main worktree
with `cd` first gets past it, and no agent prompt carries the bar: the rule
still stands. No agent but the manager, under the conditions above, runs
`--apply`, and a lone lead never does. No agent runs `--force`,
`git branch -D`, `git worktree unlock` or `git worktree prune`.
