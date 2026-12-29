# Run

One session, started from the repository root:

```bash
claude --agent teamflow:manager     # then state your goal
```

The manager spawns research-lead, impl-lead, audit-lead and the code reviewer as
subagents, and research-lead and impl-lead spawn their workers; audit-lead
spawns the five specialists, and the code reviewer spawns nobody. Every handoff
runs through the manager, including each PR's
review rounds: impl-lead opens a PR and returns, the manager spawns a fresh
reviewer for it, and the manager resumes impl-lead with the verdict.
A PR is reviewed and merged before the batch is reported; a
post-merge review (the manager's route "Review what we just built") runs only
if you ask. A lead can still be started alone, for example
`claude --agent teamflow:impl-lead`, and then reports to you in that session;
a lone impl-lead has no manager to hand its PRs to, so it reports them open
and unreviewed. Starting the code reviewer alone is not supported: it is
spawned by the manager. Per-PR review and the optional loop are read in
`skills/workflow/SKILL.md` and `agents/`, not run live (see **What was run**).
The workflow rules live in the `teamflow:workflow` skill. Subagents preload
it; the manager and the leads load it as their first step.

```mermaid
flowchart TD
    Goal["Goal, or Issue numbers, from the human"] --> Manager["manager: routes every handoff"]
    Manager -->|"goal or task with no Issue"| Research["research-lead and researchers: file Issues and a tracking Issue"]
    Manager -.->|"Issue numbers given (optional)"| Prep
    Manager -.->|"Review what we just built (optional)"| Post
    Manager -.->|"a PR the implementation team did not open (optional)"| MR
    Research --> Prep
    Prep["before planning, only for Issues that need it: a fresh research-lead sets a missing severity and, if needs_discussion is research, decides undecided Issues"] --> Plan
    Plan["impl-lead, plan only: returns the plan table"] --> Approve{"plan approval"}
    Approve -->|"human approves"| Exec
    Approve -->|"plan covered by teamflow_auto_approve: manager auto-approves"| Exec
    Exec["fresh impl-lead executes the plan: implementers, one worktree each, open PRs"] --> Round

    subgraph prloop ["PR loop, one per PR"]
        Round["manager chooses the kind of the round, then a fresh reviewer: claim, gate, checks, one verdict. Code review round: one code reviewer. Audit round (severity:high Issue, on request, or audited before): audit-lead and five specialist auditors"] --> Verdict{"verdict"}
        Verdict -->|"REQUEST_CHANGES"| Rework["impl-lead's implementer reworks"]
        Rework --> Round
        Verdict -->|"APPROVE"| Merge["the reviewer of the round arms or runs the merge"]
    end

    Verdict -.->|"fifth round without a merge, or a dispute"| Human["escalate to the human"]

    MR["merge-review, outside the PR loop: a round of either kind, chosen in the same way: claim, gate, checks, one verdict"] --> MRV{"verdict"}
    MRV -->|"APPROVE: the reviewer of the round arms or runs the merge; no release step, no loop check"| Done
    MRV -.->|"REQUEST_CHANGES: manager relays it to the human"| Author["the author reworks and pushes"]
    Author --> MR
    Merge --> Rel{"shipped path changed?"}
    Rel -->|"yes"| Release["release unit bumps the version after the other units merge; manager asks the human to run the plugin update"]
    Rel -->|"no"| Next
    Release --> Next{"post-merge review asked for?"}
    Next -.->|"yes (optional)"| Post
    Next -->|"no"| Done["Done: manager reports to the human"]
    Post["audit-lead, diff-review mode: files new Issues"] --> Loop{"manager's loop check"}
    Loop -->|"continue: next iteration plans exactly the new Issues"| Prep
    Loop -->|"no new Issues, or the loop stops"| Done
```

The diagram is drawn from `skills/workflow/SKILL.md` and `agents/manager.md`;
where the two differ, the workflow rules win. Per-PR review and the optional
loop are read in those rules, not run live (see **What was run**, below). The
diagram leaves out the backlog run.

**Two kinds of review round.** The manager chooses the kind before each round. The
rule is in `skills/workflow/SKILL.md`, Review and merge, *Kind of round*; what
follows is read there and in `agents/`. **A code review round under the manager has
not been run.**

- **Code review round**, the normal one: one fresh code reviewer (`opus`) checks the
  gate, the project's rules, what the Issue asks, the tests, the commits and
  red/green, documented decisions, and changes to a checker. It makes no systematic
  pass over structure, security, coverage gaps, docs completeness or
  over-engineering.
- **Audit round**: audit-lead with five specialists, who share those checks and make
  that pass too. A PR gets one when it closes an Issue labelled `severity:high`, or
  when you ask. After its first audit round, all later rounds of that PR are audit
  rounds until it merges.
- **To ask for one,** tell the manager "audit PR #N" or "audit Issue #N" (for each PR
  that closes it), or add it to a goal. It takes effect at the next round that
  starts: a running reviewer is not stopped, and no audit round starts on a head that
  is already approved. An audit round merges on `APPROVE` like any other. If the PR
  has merged by then, the manager offers the post-merge review.
- **A recommended audit.** The code reviewer can recommend an audit in its report. The
  manager tells you and changes nothing by itself.
- Both kinds count toward the same limit of five rounds. Every verdict comment starts
  with `Round: code review` or `Round: audit`, and the head it is for.

**Clear the backlog.** Give the manager that goal ("clear the backlog") and it
works through the open Issues without being given their numbers. The rules are in
`skills/workflow/SKILL.md`, *Backlog run*, and the steps in `agents/manager.md`.
**This route has not been run**; what follows is read in those files. The settings
that go with it, and what still needs you, are in [setup.md](setup.md), "Run with
the least input".

- **What it takes.** At the start it lists the open Issues with exactly one
  `severity:` label, no `needs-discussion` and no open PR that closes them. An
  Issue with other labels but no severity gets one from a research team first. An
  Issue with no labels at all is skipped and listed for you: on a public
  repository anyone can open one. With `needs_discussion` set to `research`
  ([setup.md](setup.md), "Undecided Issues"), research teams first decide the
  `needs-discussion` Issues, in groups of up to four, and the ones they decide can
  be taken too, except where they decide against the work.
- **How it goes.** Batches of up to four Issues, dependencies first, then by
  severity, then oldest first. Each batch is planned, reviewed, merged and
  released like any other, and each Issue is attempted once. An Issue that cannot
  be implemented now gets a comment with the reason.
- **What it still asks.** Plan approval follows `teamflow_auto_approve`
  ([setup.md](setup.md), "Plan approval"). At the default `low`, a batch with a
  higher severity or a sensitive file waits for you.
- **What it parks.** Where another run would escalate to you or wait (a fifth
  round without a merge, a disputed finding, a refused command, for example), this
  one leaves the PR open, writes the reason on the Issue, leaves out what depends
  on it, and goes on. The report lists everything parked and what you can do.
- **What still stops it.** A critical security problem, a batch that filed more
  `severity:high` Issues than it closed, and a broken setup. An interrupted run
  does not go on by itself either: it stops and asks (**Restart**, below).
- **Leftover worktrees.** You are not asked. If every PR of the run was reviewed
  and merged, the manager runs `tf worktree --apply`; otherwise it keeps the
  leftovers and lists them. `--apply` also deletes the ignored files in the
  worktrees it removes, and it can remove the worktree of a finished agent that
  another Claude Code session in this repository could still resume. So run no
  other session there meanwhile if that matters to you.
- **When it ends.** When each listed Issue has an outcome, with one report. That
  is not an empty backlog: Issues still undecided stay open, and problems that reviews
  file on the way wait for the next run. The plugin update stays yours too.
- **Not known.** How many batches fit in one session (the manager's prompt sets
  `maxTurns: 200`).

**Undecided Issues.** An Issue with `needs-discussion` waits for you: a plan that
holds one is never auto-approved, and the manager names it when it asks. With
`needs_discussion` set to `research`, a fresh research team decides it before the
batch is planned. The manager records the decision as a comment that starts
`Decided by the research team, not by the human.`, swaps `needs-discussion` for
`decided-by-research`, and tells you, without waiting for an answer. What the team
cannot decide stays with you, and so does an Issue where it decides against the work:
that one keeps `needs-discussion` beside the new label. The final report lists every such decision with the
PRs built on it. The rules are in `skills/workflow/SKILL.md`, Issues, *Deciding
team*; what you give up and how to overrule a decision are in
[setup.md](setup.md), "Undecided Issues". **This has not been run**, not even as a
trial.

**What was run.** On 2026-11-03, Claude Code 2.1.308, `claude -p` from a
checkout of this branch (details under Headless). Observed: the plugin loads
from the checkout; with `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` the manager
stops at startup, names the variable and spawns nothing; the spawn hook
allows manager to impl-lead and impl-lead to implementer, and denies
review-lead (now `audit-lead`) to implementer. One interactive run, with the human at the
terminal in auto permission mode (Claude Code 2.1.308, a checkout at
a554110), went from goal to a merged PR: the manager had a plan-only
impl-lead return the plan and asked; after "yes, approved" it spawned a fresh
impl-lead with the table verbatim; that lead spawned the implementer (depth
2), which opened PR #246; the lead spawned a fresh code-reviewer in an
isolated worktree (an earlier pipeline, in which impl-lead spawned an earlier
`teamflow:code-reviewer`; its prompt was deleted, git history keeps it, and
today's code reviewer has another prompt and is spawned by the manager), which
recorded APPROVE on head 60d47f7; #246 merged (merge
64e3f42 on `main`, local and origin), #240 closed, and the run stopped after
implementation. The lead's report reached the manager only after the
reviewer was done: it ended its turn while each worker ran and was resumed
when the worker finished. That timing comes from hook events and is observed
for one run only; later sessions had leads that handed back before their
workers had reported (#319), so it is not evidence the wait always holds. **Not run:** the subagent panel, the update path,
`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`, a restart, a code review round under the
manager (only the old code-reviewer path above ran), an audit round (audit-lead
and its five specialists, as merged on `main`), a post-merge review and its
loop, a
backlog run, a decision pass (`needs_discussion` at `research`), a three-layer
spawn chain (the design needs none), and a headless
run to a merged PR (see Headless). The spawn hook's table was read in
`hooks/check-spawn` for the new layout; the observed hook allows above are
from before it.

**Requirements.** The versions and defaults are from the Claude Code docs and
the research on Issue #21, not tested with teamflow, except that the depth
stop was observed.

- Claude Code 2.1.304 or later.
- Leave fork mode on: do not set `CLAUDE_CODE_FORK_SUBAGENT=0`. It is on by
  default from v2.1.302.
- Nesting needs `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` at 2 or more: the
  manager, a lead, its worker. No handoff needs a third layer, because every
  handoff runs through the manager (`skills/workflow/SKILL.md`, Teams, *Spawn
  depth*); a three-layer chain was never run (the spike, #259, was closed as
  not needed). The variable is 3 by default from v2.1.219. The manager stops
  at startup if it reads `1` (observed under `-p`, above).

**Models.** The manager runs on the session's model: the agent file says
`model: inherit`, so a project's (or your) `model` setting picks it, and
`claude --agent teamflow:manager --model <model>` overrides that for one run
(observed under `-p`, Claude Code 2.1.345, #385). With no setting and no
remap variable it ran on the account default, `claude-opus-5-5` on the account
tested. What `ANTHROPIC_DEFAULT_OPUS_MODEL` does to a manager on `inherit` was
not run (see setup.md, Models). The leads and the code reviewer carry the alias
`opus`, the workers `sonnet`; a manager on `inherit` does not
change them. How to pin all three to full IDs, and what that costs (auto mode
can turn off on some models), is in [setup.md](setup.md), Models.

**Restart.** The manager's rules for a process start, `--resume` included
(`agents/manager.md`, Startup), in order: it first closes any still-open
tracking Issue it recorded. Then, with no stored goal, it takes your goal as
new (rule B). If its last message was a question to you, your message answers
it and it carries on (rule C, which is how `claude -p --resume <session id>
"yes"` works). If a non-auto-approved iteration has an unconfirmed release,
it asks you to confirm or skip the update (rule U). Otherwise it stops and
asks what to do, showing the goal, the iteration, the recorded PRs and
releases, the decisions research made, a backlog run's progress, `tf pr list` and the worktrees (rule D). Not
run live, beyond the headless resume described below.

**Headless (`claude -p`).** Run on 2026-11-03 with Claude Code 2.1.308,
from a checkout of this branch: `--plugin-dir` for the checkout and for
`ponytail` (`mattpocock-skills` came from its user-scope install), `PATH` with the checkout's `bin/` first, the prompt on stdin.
The plan-then-resume path ran as far as the first worker. **A headless run
from goal to merged PR is not verified.**

- Both dependencies, `ponytail` and `mattpocock-skills`, must load. In the
  live runs only `ponytail` got its own `--plugin-dir`; `mattpocock-skills`
  loaded from its user-scope install (observed). Read `plugin_errors` in the
  `init` event. With only teamflow's
  `--plugin-dir`, from another path, teamflow failed with
  `dependency-unsatisfied` (`ponytail@ponytail`) and the run still exited 0
  (seen in a clone on 2026-11-02).
- Permission prompts can't be answered, so pass `--permission-mode` or
  `--allowedTools`.
- The project's own allow rules (`Bash(tf *)` in `.claude/settings.json`) are
  skipped until you have trusted the repository in an interactive session
  (read in the Claude Code docs, not run; [setup.md](setup.md), "Trust the
  folder first").
- **Workers cannot work under `-p` as observed.** Claude Code refused a Bash
  command that `cd`s into a directory and then runs git, even with
  `Bash(cd *)` and `Bash(git *)` in `--allowedTools`; it treats that as a
  safety check. The implementer's first command, `cd <worktree> && ...`, was
  refused, so nothing was implemented, reviewed or merged in that run. Only
  an interactive session can approve such a command. In the interactive
  auto-mode run above, the workers' `cd <worktree> && git ...` commands ran.
  Headless runs stop at the first worker `cd`; an interactive session gets
  past it. This records the implementer prompt as it was in those runs. Since
  PR #352 (read in `agents/implementer.md`, Startup) the prompt reaches its
  worktree with `git -C` and `tf -C`, not a chained `cd`, and (read in
  `agents/implementer.md`, Completion, since PR #361) it runs the gate as
  `<worktree-path>/scripts/gate.sh`, one plain call. A headless run with the
  current prompt was not run.
- **No stored state under `-p`.** `Write` of `.manager-state.json` was
  refused as "a sensitive file", even with `Write` in `--allowedTools`, and a
  path rule (`Write(.manager-state.json)`) was refused too ("you haven't
  granted it yet"). By decision on Issue #21, a headless run keeps its state
  only within a session and its `--resume`. A fresh headless run finds
  nothing stored, so, with no stored goal (`agents/manager.md`, Startup rule
  B), it treats its prompt as a new goal. Not run live.
  Interactively, in auto mode, `Write` of `.manager-state.json` failed three
  times ("The server-side auto mode classifier gave no verdict (it skipped
  this action) ... This is a hard failure"). It succeeded only after the
  human switched the session to the default permission mode and approved the
  write prompt (the switch is in the transcript; that it was done to approve
  the write is inferred). So under auto mode, expect to switch or approve
  each time the state file is written. In that run the manager held the
  approved plan until the state file was written, its own judgement.
- A plan that needs approval ends the run at the question. Continue with
  `claude -p --resume <session id> "<answer>"`. Observed: the manager sent
  impl-lead the plan-only brief, got the table back, declined auto-approval
  for an Issue with no `severity:` label, and ended on the question. On
  `--resume "yes"` it spawned a fresh impl-lead with "Plan approved", and
  that lead spawned the implementer. A lead spawned in the background gives
  the manager a new turn when it finishes, so expect several `result` events
  in stream-json.
- Set `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` above your longest expected lead
  run. The documented default, `600000`, ends the idle wait and drops the
  partial result, and `0` waits indefinitely. This is from the Claude Code
  docs, not tested with teamflow.
- Leads return after their workers interactively (one run, see **What was
  run**). Under `-p` or the SDK that is not verified: a scratch `-p` run
  (Claude Code 2.1.331, haiku, no plugins, fork mode left at its default, not
  verified whether on) gave the subagents no `SubagentHandback`, took the
  lead's first plain-text turn end as its report, and sent both workers'
  reports to the main thread. Teamflow does not support `-p` with fork mode
  off. A restarted run stops and asks, except a
  fresh headless restart, which keeps no state and starts at Phase 0.

**After an update,** start a fresh `claude --agent teamflow:manager`; never
`--resume` the pre-update session. The resumed session keeps the old prompt
in its history while the new agents and `tf` load. That is from the Claude
Code docs, untested.

**Agent teams.** `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` is not recommended.
Leave it off, and if it is on and the leads behave differently, set it to `0`.
Observed in one manager session with the flag on (Claude Code 2.1.311,
read from its transcript, #318): the 10 spawns by leads that passed a `name`
to `Agent` came back as teammates ("will receive instructions via mailbox"),
without the `SubagentHandback` tool, and their final reports reached no one;
the leads got results only by asking each teammate to resend by `SendMessage`.
Unnamed spawns in that session behaved normally. `hooks/check-spawn` now
denies an `Agent` call by a teamflow agent whose input has a non-empty `name`
or `team_name`, so a lead cannot make this mistake whatever the flag says.
The `name` field is read from those transcripts; `team_name` is from the
Claude Code agent-teams docs and not verified against a recorded event. The
hook does not check the manager's own main-thread spawns.

**Settings file.** After a `-p` run that behaves as if a setting is missing,
run `claude doctor` to see what it dropped. Under `-p`, a broken
`.claude/settings.json` gets no dialog: Claude Code skips it and continues
(settings.md:206). A managed settings document that cannot be parsed as a
JSON object instead stops Claude Code at startup, under `-p` too
(errors.md:5921, 5935). A schema problem in a parseable managed document does
not (errors.md:5937). The cites are pages of the Claude Code docs at
`https://code.claude.com/docs/en/`. `tf setup` no longer checks
`.claude/settings.json`; this line replaces that check.
