# Install and set up

## Install

```
/plugin marketplace add Ribhu-Labs/teamflow
/plugin install teamflow@teamflow
```

On Claude Code 2.1.339 or later that installs at user scope, without asking:
teamflow is on in every project on this machine. For one repository, run
`claude plugin install teamflow@teamflow --scope project` in it (recorded in
the committed `.claude/settings.json`) or use `--scope local` (recorded in
`.claude/settings.local.json`, for you only). A committed project-scope entry
does not download the plugin: each collaborator runs the `--scope project`
command once per clone, after adding the marketplace. (Read in the Claude Code
docs, [discover-plugins](https://code.claude.com/docs/en/discover-plugins),
"Choose an install scope"; not run.) If teamflow is installed only for other
projects, the manager does not start: `--agent 'teamflow:manager' not found`,
followed by the agents that are available (observed under `-p`, Claude Code
2.1.352). `claude plugin list` shows each install's scope and status.

teamflow depends on `ponytail@ponytail` (the simplicity-auditor's engine) and
`mattpocock-skills@mattpocock`. Installing teamflow installs both from their
own marketplaces. A copy synced from claude.ai (`ponytail@synced`) does not
satisfy the dependency; install the marketplace copy.

To try a local checkout without installing:

```bash
claude --plugin-dir /path/to/teamflow \
       --plugin-dir ~/.claude/plugins/marketplaces/ponytail \
       --plugin-dir ~/.claude/plugins/marketplaces/mattpocock
```

## Set up a repository

A plugin can't change project settings, so `tf setup` applies what it
can't: the gate and PR template, `.gitignore` entries and
`.claude/teamflow.json`; with
`--forge github` also the CI workflow, labels, repository settings and the
branch ruleset, and with `--forge forgejo --url <server URL>` the Forgejo CI
workflow, labels and branch protection (token and scopes: [forge-modes.md](forge-modes.md)). It is a dry run unless given `--apply`, never overwrites a
file, never commits, and is safe to run again. Prepare the setup on a
branch, like any other change:

```bash
git worktree add ../myrepo-setup -b chore/teamflow-setup
cd ../myrepo-setup
tf setup                      # dry run; add --forge github, or --forge forgejo --url <server URL>
tf setup --apply
```

Then add the project's lint and test steps to `scripts/gate.sh` (in GitHub
mode also the toolchain to `.github/workflows/gate.yml`, in Forgejo mode to
`.forgejo/workflows/gate.yml`), commit, and merge
the branch the way you merge today. teamflow's own review flow starts once
this is on the base branch. The `teamflow:setup` skill walks through it and
lists the checks that the team works.

A repository set up before the PR template had its `## Risk and how to revert`
section does not get it from a plugin update, since `tf setup` leaves an
existing file alone: copy the section from teamflow's
`templates/pull_request_template.md` into `.github/pull_request_template.md`.

**Auto mode.** A manager session reported on 2026-10-27 (Claude Code
version not recorded; not re-run here) that auto mode refused `tf issue
close` ("[External System Writes]") until `"Bash(tf *)"` was in
`permissions.allow`, and refused reviewer `tf pr merge` runs ("[Merge Without
Review]") even with the rule in the shared file, cause unverified. A count
over that project's session transcripts (a research-lead, reported on #227;
not re-run here) found plain `tf pr merge <N>` refused 0 times and run 21
times, and `tf pr merge <N>` with more on the same line (for example `; echo
"exit=$?"`) refused 10 times and run 42 times. That is a correlation, not an
established cause. The rule for running each `tf` command as its own Bash call
is in the workflow skill (`skills/workflow/SKILL.md`, "Issues and PRs: `tf`",
*Command form*). The reasons and rule syntax were not checked against Claude
Code's docs. In GitHub mode with the ruleset, `tf pr review --verdict
APPROVE` now arms auto-merge itself (Forgejo mode arms nothing: the reviewer runs `tf pr merge`), so the reviewer runs no merge command on
the normal path (decided on #227; the merging actor is now the
reviewer of the round, the code reviewer or audit-lead, whose prompts carry the
same steps, read, not run; a code review round under the manager has not been run). Auto mode reads the command
text, not what `tf` runs inside it, and whether it treats `tf pr review`
differently from `tf pr merge` is untested. If auto mode stops your sessions,
add the rule to an existing `permissions.allow` in the repository root where
you start the manager. Two consequences of the rule `Bash(tf *)`, both
unverified (decided on #127):

- It may override the auto-mode classifier's separate guard on merges. That
  guard refused `tf pr merge 116` in #117; whether an allow rule disables it
  is unverified.
- It matches by command name, so any executable named `tf` earlier on PATH
  (Terraform, for example, linked as `tf`) may be auto-allowed with any
  arguments. How Claude Code resolves the name, and whether the plugin `bin/`
  directory is the only `tf` on a session's PATH, are unverified.

Where to put the rule:

- `.claude/settings.json` is committed, so every worktree and collaborator
  gets the rule. It matches every `tf` subcommand, `tf pr merge` and `tf
  setup --apply` included; that it lets a merge pass is unverified. teamflow's
  own repository carries it here; whether it also needs `settings.local.json`
  is untested.
- `.claude/settings.local.json` is per user and uncommitted; a later worktree
  has no copy (checked in a scratch repository), and `tf setup` does not
  gitignore it.

The choice is yours. Other cases are untested.

**Trust the folder first.** Claude Code applies the `permissions.allow` rules of
the committed `.claude/settings.json`, `Bash(tf *)` included, only after you
accept the workspace trust dialog for that repository. `claude -p` and SDK
sessions never show the dialog: in a repository you have not trusted they
skip the rules and print a `this workspace has not been trusted` warning to
stderr. So before an unattended run, start `claude` once interactively in the
repository and accept the dialog. The trust is stored for the repository root
and covers its worktrees; trusting only a parent folder does not count. An
untracked `.claude/settings.local.json` does not need this step under `-p`.
(Read in the Claude Code docs,
[permissions](https://code.claude.com/docs/en/permissions), "Project allow
rules and workspace trust"; not run.)

**Settings** live in `.claude/teamflow.json`; defaults apply for anything
unset, and `teamflow-config` prints the effective values:

```json
{ "forge": "local", "remote": "origin", "forgejo_url": "", "base": "main", "tdd": "required",
  "teamflow_auto_approve": "low", "needs_discussion": "human",
  "loop": { "exit_severity_threshold": "medium", "max_open_issues_to_continue": 0 } }
```

`forge` is `local`, `github` or `forgejo`; `forgejo_url` (the server's base
URL, `tf` appends `/api/v1`) matters only for `forgejo`, and the token is never
in this file: it is `TF_FORGEJO_TOKEN` in the environment. `tdd` is `required` or `recommended`: how strictly reviewers grade missing
red/green evidence. `teamflow_auto_approve` and `needs_discussion` are described
next.

**Plan approval** (`teamflow_auto_approve`) is `none`, `low` (default),
`medium` or `high`: the highest rating a plan may have and still be executed
without your approval. A plan is rated by the highest `severity:` label among
its Issues, and counts as `high` whatever the labels say when it changes a file
on the sensitive file list (among others `.claude/`, `.github/`,
`scripts/gate.sh`, `agents/`, `skills/` and `bin/`). An Issue with no
`severity:` label does not by itself make the plan wait: before planning, a
research-lead gives it one, says so in a comment that starts `Severity set by
research: <level>`, and that level counts like any other. The exception is an
Issue with no labels at all in a backlog run, which is neither rated nor planned
(`skills/workflow/SKILL.md`, *Backlog run*). The plan waits for
you at every value when an Issue still has no `severity:` label after that,
has more than one, or carries `needs-discussion` (with `needs_discussion` at
`research`, one the research team did not decide); `none` makes every plan
wait. The rules, the full list and what still reaches you are in the workflow
skill (`skills/workflow/SKILL.md`, Handoffs, Auto-approval, and Issues,
*Missing severity*). What to know about the setting, above all before you raise
it:

- **Update the plugin first.** A `teamflow-config` that does not know `medium`
  and `high` exits 2 on them, and so does every `tf` command that reads the
  configuration (run with 0.38.0: `teamflow-config`, `tf mode` and
  `tf issue list`, with `medium` set).
- **What you give up.** For a covered plan you no longer see, before work
  starts, how the goal was split into Issues, which severities the agents
  chose, or a recommended specialist agent. If you asked for a post-merge
  review, it also starts without the pause for the plugin update, and its loop
  goes on to covered Issues with a notice instead of a question. At `high`,
  severity no longer holds any plan back.
- **Agents rate your unlabelled Issues too, also at the default.** At `low`, an
  Issue you filed without a severity that research rates `low`, in a plan that
  touches no sensitive file, is worked on without your approval (in a backlog
  run, only if it has some other label). The manager
  tells you which severity was set, but does not wait for an answer. To keep
  such a plan waiting, give the Issue a `severity:` label above the setting, or
  `needs-discussion` (which holds it only while `needs_discussion` is `human`), or
  set `none`.
- **It overrides `loop.exit_severity_threshold`** for new Issues it covers: at
  `medium`, the loop can go on to a post-merge review cycle's new
  `severity:medium` Issues, where the default threshold (`medium`) ends the
  run if no `severity:high` Issue is open. The two keys run in
  opposite directions: `high` stops the loop soonest in that key, and asks you
  least in this one. At `high` the loop still asks you before it goes on from
  a cycle that filed as many `severity:high` Issues as it resolved, and at
  every value it stops for you when a cycle filed more.
- **`tests/` is not on the list**, a risk this project accepts as relatively
  low. `scripts/gate.sh` runs the tests, so a change that weakens or deletes
  one changes what a green gate means. A plan that changes only `tests/` and
  other unlisted files is rated by its Issues' labels, so it can be
  auto-approved without you seeing it. Per-PR review, which includes a
  test-integrity check, and the gate still apply before every merge.

These are instructions to the manager, not checks in code. This flow has not
been run live, `medium` and `high` included.

**Undecided Issues** (`needs_discussion`) is `human` (default) or `research`: who
decides an Issue labelled `needs-discussion`. At `human` only you do. At `research`
a fresh research team decides it for you before the manager plans it, in a backlog
run before the run selects its Issues. It can also set a missing severity, and
never changes one that is there. The rules are in the workflow skill
(`skills/workflow/SKILL.md`, Issues, *Deciding team*).

To turn it on, in this order:

1. **Update the plugin first**, for everyone who works in the repository. A
   `teamflow-config` that does not know the key exits 2, and so does every `tf`
   command that reads the configuration (run with 0.38.0: `teamflow-config`, `tf
   mode` and `tf issue list`, with the key set).
2. **Create the new label.** On a repository already set up for GitHub or Forgejo,
   run `tf setup --forge github --apply` (or `--forge forgejo`) again: it adds
   `decided-by-research` and leaves the labels that exist (tested against the fakes
   in `tests/`, not on a server). Without `--forge` it runs in local mode and
   creates none. If the label is missing, the label edit fails, the Issue keeps
   `needs-discussion` and stays undecided (tested against the fakes, not on a
   server). Local mode needs no such step.
3. Set `"needs_discussion": "research"` in `.claude/teamflow.json` on the base
   branch. A key in `.claude/settings.local.json` has no effect: `teamflow-config`
   does not read that file.

What you give up at `research`:

- **No subject is kept for you.** The team can decide security, permissions,
  accounts, publishing, scope and cost, and an Issue whose body says that only you
  may decide.
- **That includes its own authority.** It can decide questions about the agents'
  rules, about auto-approval and about this setting.
- **You may see it only afterwards.** A plan built on its decisions does not wait
  for you if `teamflow_auto_approve` covers it ("Plan approval", above), so the work
  can merge before you have read the decision. The manager tells you each decision
  when it is made and lists them all in its final report; it waits for no answer. To
  see every plan before work starts, set `teamflow_auto_approve` to `none`.
- **You cannot prove who decided.** The comment and the label are a convention that
  the agents follow. `tf issue view` names the author of each comment, but where
  you and the agents share one login that name cannot tell you from an agent.
  Comments in local mode have no recorded author. On a public repository a
  stranger's comment is among what the team reads: its author name shows, but text
  inside a comment can imitate another comment's heading.
- **A missing `needs-discussion` no longer means that you decided.** Look for
  `decided-by-research`.

What stays: the team may answer "cannot decide", and then the Issue waits for you
as before. If you have answered a question in a comment but the label is still on,
the team leaves it to you too: the manager quotes the comment and asks whether it is
your decision, in a backlog run in the final report. To have an answer count at once,
tell the manager. If the team decides against the work, nothing is built and the
Issue stays open with both labels, for you to close or to decide otherwise. Review and the gate apply to every PR. Agents never run the plugin
update, cannot supply a credential or an account, and do not work around a refused
command. A critical security problem and the other escalations still reach you.

**Find and overrule its decisions.** `tf issue list --state all --label
decided-by-research` lists them (on GitHub at most 200). It also prints nothing
when the label does not exist, so an empty list is not proof that there were none.
The label stays until you tell the manager that you agree; nothing waits for that.
To overrule one:

- *Before it is planned:* tell the manager your decision, which it records like any
  other. To take the question back without an answer, add `needs-discussion` and
  leave `decided-by-research` on: an Issue with both waits for you and is not sent to
  the team again. Say so in a comment, because the labels look the same where the
  team decided against the work or a label edit failed halfway.
- *With a PR open:* close the PR on the forge (`tf` has no command for it), then as
  above.
- *After the merge:* file a follow-up Issue and revert through a PR that is
  reviewed like any other (`tf` has no command that reopens an Issue or reverts).

These are instructions to the agents, not checks in code. None of it has been run
live, and no trial compared the team's decisions with a human's. #501 lists cases
where the human departed from what research had recommended, so expect answers that
are not yours.

**Models.** The agent files name a tier, not a model version (`agents/*.md`,
frontmatter `model`; checked by `tests/test_agents.py`): the leads
(research-lead, impl-lead, audit-lead) and the code reviewer are `opus`, the
workers (researcher,
implementer and the five auditors) are `sonnet`, and the manager is
`inherit`, so it runs on the session's model. A project that wants exact
versions pins them in its `.claude/settings.json`. A prompt never chooses a
spawned agent's model, and `.claude/teamflow.json` has no model key:

```json
{
  "model": "claude-opus-5-5",
  "env": {
    "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5-5",
    "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-5"
  }
}
```

The two variables pin the `opus` and `sonnet` aliases, so every lead, the code
reviewer and every worker run on the full ID named. `model` pins the manager: a
full ID there is
never remapped, and `claude --agent teamflow:manager --model <full ID>`
overrides it for one run. The IDs above are examples; use IDs your account can
run. What a research pass observed (Claude Code 2.1.345, `claude -p`, a scratch
plugin and project, Issues #384 and #385; interactive sessions were not run):

- With the variables set, `opus` and `sonnet` agents ran the exact IDs named,
  at spawn depths 1 and 2, in default and auto mode, from project settings
  `env` and from the shell. With the same variable in both, the project
  settings value won (tested for the sonnet variable only).
- A manager on `inherit` ran the full ID in the project's `.claude/settings.json`
  `model`, unchanged; with no `model` set and no remap variable set it ran `claude-opus-5-5`,
  this account's default (another account's default may differ). `--model` won over
  the settings value.

What this costs you:

- **Project-wide.** The variables apply to every Claude Code session opened in
  the project, your own included (read in the Claude Code docs, not observed).
  A session on an alias (`/model opus`, or `model` set to an alias) is
  remapped too; a full ID is not. A main thread with no `--agent`, no
  `--model` and no `model` set ran the `ANTHROPIC_DEFAULT_OPUS_MODEL` target,
  not the account default (observed under `-p`, Claude Code 2.1.345, #384 Q4,
  one account; not observed interactively). The manager on `inherit` and your
  own sessions with no `model` set are expected to follow it the same way,
  because the default resolves through the `opus` alias, but no run set the
  variable for them (not verified).
- **A project `model` is yours too.** A `model` key in the project's
  `.claude/settings.json` sets the model of every session opened in the
  project with no `--model`, not only the manager's. Observed under `-p`
  only: a main thread with no `--agent` ran the settings `model` (#384 Q4);
  interactive sessions were not run.
- **Tied to the alias family.** "Leads" here means every `opus` agent, the code
  reviewer included, and "workers"
  every `sonnet` agent. Mapping an alias to a model of another family was not
  run.
- **A wrong value fails.** A typo, or an alias such as `haiku` as the value,
  fails every agent of that tier with a 404 ("There's an issue with the
  selected model"); no fallback model is used (observed). A retired ID ran as
  the current Opus without an error in one probe, so a stale ID can go
  unnoticed.
- **Unset means the account's current models.** Without the variables,
  `opus` and `sonnet` resolve to whatever the account's aliases point at, not
  to a pinned version, and a session with no `model` runs the account default. Before
  this change the agent files named `claude-opus-5-5` and
  `claude-sonnet-5-5`.
- **Auto mode can turn off.** In the probes a session silently fell back from
  auto to default permission mode on `claude-haiku-4-5` (every run),
  `claude-opus-4-5-20251101` (every run) and `claude-haiku-4-5-20251001` (2 of
  3 runs). teamflow relies on auto mode, so after pinning,
  check that the session is still in it: under `-p` the stream's
  `init.permissionMode` reads `auto`; interactively `/status` is the
  expected place and was not tried. Whether the agents on a pinned ID keep auto
  mode in a real run was not checked beyond these probes.
- Not run: `settings.local.json`, user or managed `env`, the precedence for the
  opus variable, remapping `haiku`, and a real interactive session.

**Effort.** Every agent file sets `effort: high`. `CLAUDE_CODE_EFFORT_LEVEL` in
the environment overrides that for all of them, so leave it unset unless you
mean to change every agent (read in the Claude Code docs,
[sub-agents](https://code.claude.com/docs/en/sub-agents), frontmatter `effort`;
not run).

**Migrating:** `loop.max_iterations` and `loop.human_checkpoint` are removed.
A `.claude/teamflow.json` that still sets either makes `teamflow-config`, and
so every `tf` command that reads the config, exit 2 with `unknown key '...'`
(the test covers `teamflow-config` directly); delete the key. `tf setup` is the
exception: it does not call `teamflow-config`, reading only `forge` from the
file, so it does not exit 2 on a removed key (it does exit 2 on invalid JSON).
No iteration cap remains, by a human decision. Each PR has its own loop
(implement, then review and rework rounds until it merges or is escalated, in a
backlog run parked, at five rounds); the review-implement loop runs only after a post-merge review
you asked for. When that loop ends or pauses is in the manager's loop check
(`agents/manager.md`); these rules have not been run live. Post-merge review
has no config key: it is off unless you ask (#258 D6).

`tf` and `teamflow-config` read the file from the main worktree, which must
stay on the base branch (`tf` stops otherwise; `tf setup` is the exception,
it runs on a setup branch), so a PR under review can't change the rules its
own review runs under. Work on other branches in separate worktrees.

## Run with the least input

No single key does this. Two settings, each usable alone, and a goal you type add
up to it. In `.claude/teamflow.json`, beside the keys you already have:

```json
{ "teamflow_auto_approve": "medium", "needs_discussion": "research" }
```

Then start the manager and give it the goal "clear the backlog"
([running.md](running.md), "Clear the backlog"). `teamflow-config` accepted this
block, and `high` in it (exit 0, run on 2026-12-29 in a scratch repository). The
rest of this section is read in `skills/workflow/SKILL.md` and `agents/manager.md`
and **has not been run**.

**Turn it on in this order,** going on when you are content with the step before.
The order is a judgement, not a measurement.

1. Trust the folder and settle auto mode ("Trust the folder first" and "Auto
   mode", above), update the plugin, and create the new label ("Undecided
   Issues", above, steps 1 and 2).
2. Give the goal with both settings at their defaults. You still see every plan
   rated above `low`.
3. Set `needs_discussion` to `research`. While `teamflow_auto_approve` is `low`,
   you see any plan rated above `low` that builds on a research decision before work starts.
4. Set `teamflow_auto_approve` to `medium`. A plan rated `high` still waits for
   you, one that changes a listed sensitive file included. `high` removes that wait
   too. teamflow's own repository stays below `high` until #477 is done.

**Changing or undoing a setting.** The manager reads both at its start, so a
session that is already running keeps the old values: merge the change, update the
main worktree, and start the manager again. Going back to `human` does not take back
what research decided: those decisions stand, and keep their label, until you say
otherwise ("Find and overrule its decisions", above).

**What still needs you, whatever the settings:**

| What | What the run does |
| :--- | :--- |
| The plugin update and a fresh session | Agents never run the update. The final report names the version if one was released; until you act, merged agent and skill changes do not reach the running agents. |
| Claude Code's permission prompts and auto mode | No key in `teamflow.json` changes them. A refused command is reported and not tried another way; a backlog run parks what it was for and goes on. |
| Workspace trust | "Trust the folder first", above. |
| A credential or an account | Agents cannot supply one. A missing credential stops a backlog run. |
| A plan the setting does not cover | It waits for your answer, in a backlog run too. At `high` that is still a plan with an Issue that is undecided or has no single severity, or one the manager cannot check. |
| An Issue research leaves to you or decides against, and in a backlog run one with no labels at all | It is not worked on unless you say so. A backlog run lists it and goes on. |
| A critical security problem, or more `severity:high` Issues filed than resolved | A backlog run stops and asks. Any other run brings the first to you, and asks about the second after a post-merge review ("Plan approval", above). |
| A broken setup | A backlog run stops and asks. |
| A stuck PR (five rounds, a disputed finding) | A backlog run parks it and goes on; any other run escalates it to you. |
| An interrupted run | The next start stops and asks what to do. |

No class of question is on this list: at `research` the team may decide any subject.

**Risks that grow with these settings.** Per-PR review and the gate still apply
before every merge. Beyond that:

- **Changes you did not see planned.** At `medium` this leaves out the sensitive
  files. At `high` it includes them: a plan can change `scripts/gate.sh`,
  `.github/`, `agents/`, `skills/` or `.claude/teamflow.json` unseen. teamflow sets
  up no protection of single paths on the forge (#477, open).
- **A run that changes its own settings.** Only at `high` can such a plan go ahead
  without you. The change has no effect before its PR is merged, because the file is
  read from the main worktree, and the manager reads it at its next start.
- **Labels decide more.** Any agent with a shell can change them; only a written rule
  says who may (#165, accepted for now). The sensitive file list does not depend on
  labels.
- **No iteration cap and no run budget** (decided on #187 and #440 Q14). A backlog
  run attempts each Issue it listed at the start once. The loop after a post-merge
  review ends by the manager's loop check ("Migrating", above).
- **`tests/`** is a known, relatively low risk: "Plan approval", above, last point.
- **Research decisions** you may see only afterwards: "Undecided Issues", above,
  "What you give up".
- **Leftover worktrees** go without a question after a backlog run in which every PR
  was reviewed and merged. What that can delete is in [running.md](running.md),
  "Clear the backlog".
