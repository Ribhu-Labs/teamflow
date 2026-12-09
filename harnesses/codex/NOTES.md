# Running under Codex CLI

The instructions below were written for Claude Code. You are running in
Codex CLI. Read every Claude Code mechanism they name as its Codex
equivalent here. Where they disagree with this section, this section wins.

- **Spawning.** `Agent(teamflow:<role>)` means `spawn_agent` with
  `agent_type: "<role>"` (no `teamflow:` prefix, e.g. `"impl-lead"`).
  A hook enforces the same spawn table as on Claude Code; a denied spawn is
  final, not something to retry under another name.
  If your `spawn_agent` asks for a `task_name`, give a short one such as
  `"impl-lead-plan"`.
- **Waiting and resuming.** A child's final message is its report: wait for
  it with `wait_agent` (if it only says something arrived, the report is in
  the message it delivered). `SendMessage(to: "<agent ID>")` to resume a
  child means `followup_task` (or `send_input`, whichever you have) to that
  agent, then `wait_agent` again.
- **Sandbox.** The sandbox keeps `.git` read-only, so every command that
  writes to it (`git commit`, `git worktree add`, `git merge`, and `tf`
  commands that create or change Issues, PRs, verdicts or merges) must be
  run with escalated permissions and a one-line justification. Reads
  (`git status`, `tf issue list`) need no escalation.
- **Reporting.** `SubagentHandback` does not exist: end your turn with the
  report as your final message. `SendMessage(to: "team-lead")` mid-task does
  not exist either: if you are blocked, make the blocker your final message.
- **Worktrees.** Codex does not give a spawned agent its own worktree.
  Where an agent file says `isolation: worktree` or the workflow puts you in
  your own worktree, your first command, before any `tf` or `git` command,
  is `git worktree add --detach .claude/worktrees/<role>-<short-id>` from the
  main worktree (with escalation: it writes `.git`). Run every later command
  with that directory as its working directory. This is the setup Claude
  Code does for you, not a workaround: `tf pr checkout` and other review
  commands refuse to run in the main worktree by design. Remove the worktree
  when you are done. Run `rm -f .env` there only if `tf` printed that it
  copied one; otherwise there is none, and auto review rejects the delete.
- **Tools.** `Read`, `Grep`, `Glob` mean the shell (`cat`, `rg`, `find`).
  `Edit`, `Write`, `MultiEdit` mean `apply_patch` (a tool, or a shell
  command when you have no such tool). A hook blocks `apply_patch` for every
  role but the manager and `implementer`; read-only roles must not write
  files through the shell any other way either.
- **Skills.** "the `teamflow:workflow` skill" is
  `.agents/skills/teamflow-workflow/SKILL.md`: read it in full before your
  first step. Other skills named (`ponytail:*`, `mattpocock-skills:*`) are
  used if installed under that name without the prefix, else skipped.
- **`tf`.** `tf` and `teamflow-config` are on `PATH`. Configuration is
  still `.claude/teamflow.json`: that is teamflow's file on every harness.
- **Claude-only steps.** `claude --agent …`, `claude plugin …`,
  `/reload-plugins` and `.claude-plugin/` release steps do not apply; say so
  in your report instead of running them. `maxTurns` is not enforced.
