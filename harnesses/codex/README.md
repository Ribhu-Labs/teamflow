# teamflow on Codex CLI (local, experimental)

Runs the same agents and workflow skill on Codex CLI, built from this
checkout's `agents/` and `skills/` rather than copied. Nothing here is
packaged or released; it runs from a local checkout of teamflow.

```bash
harnesses/codex/teamflow-codex install /path/to/repo   # once per repo, and after pulling teamflow
cd /path/to/repo && /path/to/teamflow/harnesses/codex/teamflow-codex   # Codex as the manager
```

`install` writes `.codex/agents/*.toml` (one role per agent but the
manager), `.codex/hooks.json`, `.codex/config.toml` (`agents.max_depth = 2`,
`max_threads = 8`) and `.agents/skills/teamflow-workflow/SKILL.md`. It
overwrites only files a teamflow installer wrote, so it shares the skill
file with the Pi adapter. Codex reads `.codex/` only in a trusted
project, and asks you to trust the hook in `/hooks` once, and again after it
changes. The launcher runs `codex` with the manager's instructions as
`developer_instructions` and teamflow's `bin/` on `PATH`; any arguments pass
through (`-p <profile>`, `exec …`).

Every role and the manager get [NOTES.md](NOTES.md) ahead of their Claude
Code instructions: it maps each Claude Code mechanism to Codex.
Configuration stays `.claude/teamflow.json`.

## How the guarantees map

| Claude Code | Codex |
|---|---|
| `Agent(...)` lists and `hooks/check-spawn` | `check-spawn` here, a PreToolUse hook using the same spawn table; the root session counts as the manager |
| `disallowedTools: Edit, Write` | the same hook denies `apply_patch` (tool, or run through the shell) to every role but the manager and implementer |
| `isolation: worktree` | none in Codex; agents run `git worktree add` themselves (prompt only) |
| `model`, `effort`, `maxTurns` | not set: roles inherit the session's model; no turn cap |
| `claude --agent teamflow:manager` | `teamflow-codex` |

## What was run

On 2026-11-26, Codex CLI 0.172.0 with `thinkingmachines/Inkling-2-Mini` on a
vLLM server, in a throwaway repo, `codex exec --dangerously-bypass-hook-trust`:

- The root session spawning `researcher` was denied by the hook, and
  spawning `research-lead` worked; the child's final message came back
  through `wait_agent`.
- At depth 2, review-lead spawning `implementer` was denied and spawning
  `security-reviewer` worked.
- That model has no Codex model metadata, so Codex gave it no `apply_patch`
  tool: review-lead wrote a file by running `apply_patch` through the shell
  before the hook covered that path. With the hook covering it, a rerun
  denied review-lead's shell `apply_patch` command, and an implementer
  spawned by impl-lead created a file through it.

On 2026-12-02, Codex CLI 0.173.0, same model and server, multi-agent V1,
`sandbox_mode = "workspace-write"`, `approval_policy = "on-request"`,
`approvals_reviewer = "auto_review"`, `forge: local`, in a throwaway
Python repo, goal "add `reading_time` with tests", through `teamflow-codex
exec` and `exec resume`:

- One full cycle ran: research-lead filed the Issue (no researchers, a small
  goal), impl-lead's plan was auto-approved (all `severity:low`), an
  implementer opened the PR with red/green evidence, review-lead ran the
  five specialists, recorded APPROVE and merged with `tf pr merge`; the
  reviewers filed one out-of-diff Issue. The code was on `main` and the gate
  green afterwards.
- The sandbox keeps `.git` read-only, so every commit and `tf` write needed
  an escalation; agents asked for 33, auto review rejected one.
- That one: the first review-lead ran `tf pr checkout` in the main worktree,
  was refused, and auto review then rejected its `git worktree add` as a
  workaround. NOTES.md now says to make the worktree first; the second
  review-lead did, and its round went through.
- After `exec resume`, the manager's `send_input` to impl-lead first returned
  "agent not found", then reached it. Not investigated.

Multi-agent V2 does not work against vLLM: Codex delivers a child's task as
an `agent_message` input item, and vLLM's Responses API rejects it (HTTP
400). Codex 0.173 no longer accepts `wire_api = "chat"`.

The same day, the same goal on multi-agent V2 with `gpt-6-luna` (ChatGPT
Free login) in a fresh copy of the repo:

- One full cycle ran within the free allowance, with every role and the
  five specialists spawned (`spawn_agent` with `task_name`, `wait_agent`,
  `followup_task`); PR merged, gate green on `main`.
- The model ran its shell commands through Codex code mode (a JavaScript
  `exec` tool calling `tools.exec_command`).
- Reviewers ran `rm -f .env` with no `.env` present; auto review rejected
  it three times, and two reviewer worktrees were left behind. NOTES.md now
  limits that delete to when `tf` copied a `.env`.
- In a separate probe, the hook denied the root spawning `researcher`; under
  V2 the tool name arrives as `collaborationspawn_agent`.

Not run: the read-only edit block under V2 code mode (the model declined
the probe), GitHub mode, the post-merge review loop, and the interactive
TUI.
