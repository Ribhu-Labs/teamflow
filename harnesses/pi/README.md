# teamflow on Pi (local, experimental)

Runs the same agents and workflow skill on [Pi](https://pi.dev) with the
pi-subagents package, built from this checkout's `agents/` and `skills/`
rather than copied. Nothing here is packaged or released; it runs from a
local checkout of teamflow. Needs `pi` and `pi install npm:pi-subagents`.

```bash
harnesses/pi/teamflow-pi install /path/to/repo   # once per repo, and after pulling teamflow
cd /path/to/repo && /path/to/teamflow/harnesses/pi/teamflow-pi   # Pi as the manager
```

`install` writes `.pi/agents/teamflow/*.md` (one pi-subagents agent per
agent but the manager) and `.agents/skills/teamflow-workflow/SKILL.md`. It
overwrites only files a teamflow installer wrote, so it shares the skill
file with the Codex adapter. Pi reads both only in a trusted project.
Commit them: an agent that runs in its own worktree cannot be launched
while the main worktree has untracked files. The launcher runs `pi` with
`manager.ts` loaded, the manager's instructions appended to the system
prompt and teamflow's `bin/` on `PATH`; any arguments pass through
(`--approve`, `-p …`, `--model …`).

Every role and the manager get [NOTES.md](NOTES.md) ahead of their Claude
Code instructions: it maps each Claude Code mechanism to Pi. Agents register
as `teamflow.<role>`. Configuration stays `.claude/teamflow.json`.

## How the guarantees map

| Claude Code | Pi |
|---|---|
| `Agent(...)` lists and `hooks/check-spawn` | the manager is the main session; `manager.ts` asks `check-spawn` here, which reads `hooks/check-spawn`'s table, before every `subagent` call. Leads carry that table as `allowedAgents`, which pi-subagents enforces |
| `disallowedTools: Edit, Write` | `excludeTools: edit, write`; `bash` can still write, as on Claude Code |
| `isolation: worktree` | `teamflow.ts`, loaded in every teamflow child, sets `worktree: true` on any launch of those roles: a pi-subagents managed worktree beside the checkout, removed when the child ends |
| `model`, `effort`, `maxTurns` | not set: roles inherit the session's model; no turn cap. `timeoutMs` is set to 24 hours, since pi-subagents otherwise stops a run after 30 minutes |
| `claude --agent teamflow:manager` | `teamflow-pi` |

The manager's own tools are not narrowed: it can `edit`, which Claude Code
denies it.

## What was run

On 2026-12-02, Pi 1.7.0, pi-subagents 0.90.0, `thinkingmachines/Inkling-2-Mini`
on a vLLM server, in a throwaway Python repo after `tf setup --forge local
--apply`, `teamflow-pi --approve -p …` with stdin closed (`pi -p` waits on
an open stdin):

- `subagent` `list` showed all ten agents as `teamflow.<role>`, the
  read-only ones excluding `edit` and `write`.
- The main session: `command -v tf` found teamflow's `bin/tf`; launching
  `teamflow.implementer` was refused by `check-spawn`.
- review-lead started in a managed worktree, found `tf` on `PATH` (it runs
  in the background runner process), and was refused `teamflow.implementer`
  by pi-subagents' `allowedAgents`.
- security-reviewer, launched by review-lead, started in its own worktree
  and had no `write` or `edit` tool. Both worktrees and their branches were
  gone after the run.

Then, in the same repo, the goal "add `reading_time(text, wpm=200)` with
tests", one headless `teamflow-pi --approve -p` run (38 minutes):

- One full cycle ran: research-lead filed the Issue, impl-lead's plan was
  auto-approved (all `severity:low`), an implementer opened the PR,
  review-lead ran the five specialists, recorded APPROVE and merged with
  `tf pr merge`; the reviewers filed one out-of-diff Issue. The manager
  resumed impl-lead twice with `action: "resume"`, and each background
  completion started the manager's next turn.
- The code was on `main` and the gate green afterwards, checked directly;
  no worktree or branch was left behind. The cycle's sessions show no
  refused launch and no timeout.

Not run: the post-merge review loop, a second review round, GitHub mode, and
the interactive TUI.
