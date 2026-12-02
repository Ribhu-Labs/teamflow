# Running under Pi

The instructions below were written for Claude Code. You are running in Pi
with the pi-subagents package. Read every Claude Code mechanism they name as
its Pi equivalent here. Where they disagree with this section, this section
wins.

- **Spawning.** `Agent(teamflow:<role>)` means the `subagent` tool with
  `agent: "teamflow.<role>"` (a dot, not a colon, e.g. `"teamflow.impl-lead"`)
  and the brief as `task`. Launch one agent per call; for parallel workers,
  make several calls in one turn. Leave `async` at its default (background).
  The spawn table is enforced as on Claude Code; a refused launch is final,
  not something to retry under another name.
- **Waiting and resuming.** A child's final message is its report. A
  background child's completion arrives as a message that starts your next
  turn: end your turn instead of polling or sleeping. `SendMessage(to:
  "<agent ID>")` to resume a child means `subagent({action: "resume", id:
  "<run id>", message: "..."})`. The id is the **run** id from the launch
  receipt or completion notice, not the mission id.
- **Reporting.** `SubagentHandback` does not exist: end your turn with the
  report as your final message. `SendMessage(to: "team-lead")` mid-task does
  not exist either: if you are blocked, make the blocker your final message.
- **Worktrees.** Where an agent file says `isolation: worktree`, launching
  it gives it its own managed worktree, a sibling of the repository
  checkout; you need not pass anything. The launch fails while the main
  worktree has uncommitted or untracked files: say so in your report rather
  than working around it.
- **Tools.** `Read` means `read`; `Grep` and `Glob` mean `bash` (`rg`,
  `find`); `Edit`, `Write`, `MultiEdit` mean `edit` and `write`. Read-only
  roles do not have `edit` or `write` and must not write files through
  `bash` either. `WebSearch` and `WebFetch` mean the web tools if you have
  them; otherwise say what you could not check.
- **Skills.** "the `teamflow:workflow` skill" is the `teamflow-workflow`
  skill: read its `SKILL.md` in full before your first step. Other skills
  named (`ponytail:*`, `mattpocock-skills:*`) are used if installed under
  that name without the prefix, else skipped.
- **`tf`.** `tf` and `teamflow-config` are on `PATH`. Configuration is
  still `.claude/teamflow.json`: that is teamflow's file on every harness.
- **Claude-only steps.** `claude --agent …`, `claude plugin …`,
  `/reload-plugins` and `.claude-plugin/` release steps do not apply; say so
  in your report instead of running them. `maxTurns` is not enforced.
