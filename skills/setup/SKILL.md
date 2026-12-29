---
name: setup
description: >
  Set a repository up for teamflow, or check that a teamflow setup works.
  Use when teamflow is enabled in a repository that has no
  .claude/teamflow.json or scripts/gate.sh, when adopting GitHub or Forgejo mode, or
  before a first pipeline run.
---

# Set up a repository for teamflow

A plugin cannot change project settings, so `tf setup` applies what the
plugin cannot. Prepare it on a branch in its own worktree, like any other
change, so the main worktree stays on the base branch:

```bash
git worktree add ../<repo>-setup -b chore/teamflow-setup
cd ../<repo>-setup
```

## 1. See the plan

```bash
tf setup                      # local mode: no forge needed
tf setup --forge github       # GitHub mode; remote: --remote, else teamflow.json, else origin
tf setup --forge forgejo --url <server URL>   # Forgejo mode; --url, else forgejo_url in teamflow.json
```

Forgejo mode needs `TF_FORGEJO_TOKEN` in the environment of the session that
runs `tf` (never in a committed file: not `.claude/settings.json`, not
`.claude/teamflow.json`). Put it in a shell profile, or in the `env` block of
the untracked `.claude/settings.local.json` (that this reaches every agent's
`tf` is not verified: not checked against Claude Code's docs, not run). `tf
setup` does not gitignore `.claude/settings.local.json`: check with `git
check-ignore -v .claude/settings.local.json` that it is ignored before you
put a token there (it is on the maintainer's machine, through a global git
ignore), or a broad `git add` commits the token. The
token needs the scopes `write:issue` (Issues, comments, labels) and
`write:repository` (PRs, merges, statuses, repository files and settings); a
token with no scope is unsupported (Forgejo's v15.0 token-scope page, read on
2026-12-15). Creating the branch protection also needs the token's user to be
a repository admin (`routers/api/v1/api.go` at v15.0.11, read on 2026-12-15,
not run). The live run on Forgejo 15.0.12 used one token whose scopes were not
recorded, and it got 403 on the branch protection routes. The URL must be `https://` with a publicly
trusted certificate; `tf` refuses plain `http://` unless the host is loopback,
and has no way to turn certificate checks off (`SSL_CERT_FILE` and
`SSL_CERT_DIR` are honoured by the default TLS context, a reading of `bin/tf`;
a self-signed setup is not tested). The server URL is never built into `tf`:
it is `forgejo_url`. `tf setup` uses the repository path of the remote
(`owner/repo`) whatever its host.

Without `--apply` it is a dry run: it prints `would ...` for each change
and `ok: ...` for what is already in place, and changes nothing.

## 2. Apply it

```bash
tf setup --apply
tf setup --forge github --apply
tf setup --forge forgejo --url <server URL> --apply
```

GitHub mode creates labels, turns on auto-merge and deletion of merged
branches, and (once the CI workflow is on the default branch) creates the
`teamflow: reviewed and gated` ruleset on the shared repository. Those are visible to everyone with access: get the
human's explicit go-ahead before running `--apply` with `--forge github`.

Forgejo mode creates labels on the shared repository and, once the CI
workflow is on the default branch, a branch protection for the base branch
(requiring `gate / gate (pull_request)` and `teamflow/code-review`). It also
writes `.forgejo/workflows/gate.yml`, whose `runs-on` must match a label of a
runner your instance has, or the job waits forever. Get the human's explicit
go-ahead before running `--apply` with `--forge forgejo` too. If the token may
not read or create the branch protection (403), setup says so and Forgejo mode
runs unenforced, with `tf` checking the gate and the verdict itself.

`tf setup` never overwrites a file and never commits. Running it again is
safe and changes nothing that is already in place. On a private repository
on a free plan, rulesets are unavailable: it says so, and GitHub mode then
runs unenforced, with `tf` checking the gate and the verdict itself.

## 3. Finish by hand

1. Add the project's lint and test steps to `scripts/gate.sh`, and in GitHub
   mode the toolchain to `.github/workflows/gate.yml` (in Forgejo mode
   `.forgejo/workflows/gate.yml`, and set its `runs-on` to a runner label of
   your instance). Make the gate green:
   on a red base branch every review fails.
2. Choose the models, before the setup branch is committed (optional;
   `docs/setup.md`, Models has the observations and the costs). The agent files
   carry aliases (leads and code reviewer `opus`, workers `sonnet`) and the
   manager follows the session's model, so with nothing set
   every agent runs on whatever the account's aliases and default point at.
   `tf setup` does not write `.claude/settings.json`, so walk the user through
   it by hand and ask, one question at a time:
   - Which full model ID for the leads and the code reviewer (the `opus` tier),
     and which for the
     workers (the `sonnet` tier)? They must be IDs the account can run: an
     alias or a typo fails every agent of that tier with a 404, and a retired
     ID may silently run as the current model. Do not guess an ID.
   - Which full ID for the manager? Set it as `model` in the project's
     `.claude/settings.json` (a full ID is not remapped); `claude --agent
     teamflow:manager --model <ID>` overrides it for one run.
   - Then add them to the setup branch's `.claude/settings.json`, merging into
     an existing file, never overwriting it:
     `"model"`, and under `"env"` `ANTHROPIC_DEFAULT_OPUS_MODEL` and
     `ANTHROPIC_DEFAULT_SONNET_MODEL`.
   - Warn before writing: the variables apply to every session in the project,
     including the user's own, and teamflow relies on auto mode, which some
     models silently drop to the default permission mode (observed for
     `claude-haiku-4-5` and `claude-opus-4-5-20251101`). Item 6 checks the
     mode once the manager runs. If the user sets none, say that the models
     then follow the account and are not pinned.
3. Commit the files on the setup branch (with the model pins, if item 2 wrote
   any) and merge it the way the repository merges today (a GitHub PR, or a
   local merge). This one merge happens before teamflow runs, so it does not go
   through `tf`.
4. GitHub mode: the ruleset requires the CI gate, so `tf setup` creates it
   only once `.github/workflows/gate.yml` is on the default branch; until
   then it prints `later: ...`. After the setup branch merges, update the
   main worktree and run `tf setup --forge github --apply` there once more.
   Forgejo mode: the same, with `.forgejo/workflows/gate.yml` and
   `tf setup --forge forgejo --apply` (the URL is now in
   `.claude/teamflow.json`).
5. Leave `needs_discussion` at `human`, its default, unless the user asks for
   `research`: then agents decide the Issues that wait for the user's decision, with
   no subject excepted. Go through `docs/setup.md`, "Undecided Issues", with the
   user first: what they give up, and the order (update the plugin; on a repository
   set up before, run `tf setup --forge <github|forgejo> --apply` again for the
   label `decided-by-research`; then set the key). It has not been run live.
6. Start the manager (`docs/running.md`, "Run"). If item 2 set models, check
   the mode now: `/status` (not tried) or, under `-p`, `init.permissionMode`.

## 4. Check that it works

Each check is cheap and catches a different failure:

1. `/agents` lists the teamflow agents.
2. The manager starts without the depth stop. If it stops and says nesting
   is off, `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` is `1`; set it to 2 or
   more (`docs/running.md`, "Requirements"). Two is enough: every handoff runs through the manager.
3. `tf mode` prints the intended mode, and `teamflow-config` the intended
   loop bounds.
4. Asked to edit a source file, the manager refuses.
5. A trivial Issue (a typo) goes through the implementation path: the manager
   shows impl-lead's plan and waits for your approval (unless
   `teamflow_auto_approve`, which is `none`, `low` (default), `medium` or
   `high`, covers the plan: then the manager approves it and tells you;
   `docs/setup.md`, "Plan approval", before you raise it), the implementer works in its own worktree and
   opens the PR with `tf pr create` and returns; the manager then spawns a
   fresh code reviewer, which claims the PR, runs the gate, makes the checks, records
   the one verdict and arms or runs the merge (audit-lead with five fresh
   specialists does this instead if the Issue is `severity:high` or you ask for an
   audit: workflow skill, Review and merge, *Kind of round*). This path has not been
   run live.

Afterwards clear the worktrees and `worktree-agent-*` branches that isolated
subagents leave behind: run `tf worktree`, read the list, then
`tf worktree --apply`. A repository that ran teamflow before review agents
returned HEAD has a backlog; the same two commands clear it once (workflow
skill, Cleanup).
