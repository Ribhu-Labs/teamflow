# Local, GitHub or Forgejo

Agents reach Issues and PRs only through `tf`, which works in one of three
modes, set by `forge` in `.claude/teamflow.json`:

- **`local` (default).** No forge and no `gh` needed. Issues and PRs are
  records in the git common directory (`.git/teamflow/`), shared by every
  worktree and never committed or pushed. The reviewer of the round (the code
  reviewer, or audit-lead in an audit round) runs the gate and
  merges into `main` itself with `tf pr merge` (a code review round under the
  manager has not been run, in any mode). Separation of reviewer and author is a process
  rule.
- **`github` (opt-in).** Issues and PRs live on GitHub. The local
  duplicates switch off: a `teamflow/code-review` commit status on the
  reviewed head replaces review labels, CI's `gate` check replaces
  the reviewer's second gate run. With the teamflow branch ruleset, GitHub
  enforces both: the reviewer's `tf pr review --verdict APPROVE` arms
  auto-merge, pinned to the reviewed head, and GitHub merges once they pass
  (at once if the PR is already clean). `tf pr merge` is then only the
  fallback, when arming fails (`tf pr review` exits 4 with the verdict
  recorded). `tf pr review` arms nothing for a stacked PR or a repository
  whose rules do not name both `gate` and `teamflow/code-review`, and says so.
  Without such a ruleset (none, for example a private repository on a free
  plan; one lacking either context; or one `tf` cannot read), the reviewer runs
  `tf pr merge`, which never arms auto-merge there: it waits for the `gate`
  check, checks it and the verdict itself, and merges directly: the same
  process control as local mode. Another required check (say `build`) does not
  stand in for `gate`: a red `gate` stops the merge. If such a check is red or
  pending, GitHub is expected to refuse the direct merge too (exit 1, where the
  old path queued it); read, not observed, and the fake `gh` does not model it.

- **`forgejo` (opt-in).** Issues and PRs live on a Forgejo server, reached
  over its REST API (`/api/v1`) with Python's standard library: no CLI is
  needed. The server is `forgejo_url` in `.claude/teamflow.json`, the
  repository is the owner/repo path of the configured remote, and the token
  comes only from the environment variable `TF_FORGEJO_TOKEN`. Like GitHub, a
  `teamflow/code-review` commit status on the head is the claim and the
  verdict, a COMMENT review carries the verdict text, and CI's commit statuses
  replace the reviewer's second gate run: `tf pr gate` reads the base branch
  protection's required contexts and the `gate / gate (pull_request)` status
  (from `templates/forgejo-ci.yml`), and a missing one is exit 2 after the
  wait. `tf pr review` arms nothing. `tf pr merge` waits for CI like `tf pr
  gate`, checks the verdict, then merges at once, pinned to the reviewed head
  and asks the server to delete the merged branch, so that the server
  retargets stacked PRs (read in `bin/tf`; the deletion was observed on a
  scratch repository, a stacked PR being retargeted was not); it
  never queues an auto-merge, which stores no head and survives a push (read in
  the Forgejo source). A refused merge is exit 3, including one refused
  because the PR is behind the base. Branch protection, created by `tf
  setup`, makes the server require both contexts; read from the source, not
  run, it binds API merges that do not set `force_merge`, an instance
  administrator can still force one, and every agent shares one token, so
  nothing proves who set `teamflow/code-review`. Without the protection `tf`
  checks the gate and the verdict itself, a process control as in local mode.

To adopt GitHub mode, run `tf setup --forge github` (see [setup.md](setup.md)). The ruleset
requires the CI gate, so `tf setup` creates it only once
`.github/workflows/gate.yml` is on the default branch: after the setup PR
merges, run `tf setup --forge github --apply` once more from the main
worktree. Rulesets need a public repository or a paid plan; without them
`tf setup` says so and GitHub mode runs unenforced.

To adopt Forgejo mode, run `tf setup --forge forgejo --url <server URL>` (see
[setup.md](setup.md) and the `teamflow:setup` skill). It needs `TF_FORGEJO_TOKEN`
in the environment of the session that runs `tf`: set it in a shell profile,
or in the `env` block of the untracked `.claude/settings.local.json`, never in
the committed `.claude/settings.json` (that this reaches every agent's `tf` is
not verified). `tf setup` does not gitignore `.claude/settings.local.json`:
check it is ignored (`git check-ignore -v .claude/settings.local.json`) before
you put a token there; on the maintainer's machine it is, through a global git
ignore. Scopes: `write:issue` (issues, labels) and `write:repository` (pull
requests, statuses, merges); a token with no scope is unsupported (Forgejo's
v15.0 token-scope page, read on 2026-12-15). The branch protection routes also
need the token's user to be a repository admin (`routers/api/v1/api.go` at
v15.0.11, read on 2026-12-15, not run: the live token got 403 there). The URL must be
`https://`, with a publicly trusted certificate; plain `http://` is refused
unless the host is loopback, and `SSL_CERT_FILE` is honoured only as far as
Python's default TLS context honours it (not tested with a self-signed CA).
`tf setup` writes `.forgejo/workflows/gate.yml`. Before you commit it, change
its `runs-on` to a runner label your instance has (otherwise no runner picks the
job up, and Forgejo cancels it after `ABANDONED_JOB_TIMEOUT`, 24 hours by
default), and check that `actions/checkout` resolves there: Forgejo fetches it
from the instance's `DEFAULT_ACTIONS_URL`, `https://data.forgejo.org` by default
(both defaults: Forgejo's v15.0 configuration cheat sheet, read on 2026-12-27,
not run). As on GitHub, it creates the branch protection
only once that workflow is on the default branch: after the setup PR merges,
run `tf setup --forge forgejo --apply` once more from the main worktree. If the
token may not manage branch protection (403), `tf setup` says so and Forgejo
mode runs unenforced. A missing token or URL, a remote without an owner/repo
path, or an unreachable server makes every `tf` command stop with exit 2, with
no fallback to local.

**What was run on Forgejo.** `tf` was written from the Forgejo v15.0.11 source
and the instance's swagger as read at research time (it reported 15.0.11; the
`v15.0.12` that `bin/tf`'s docstring names for the swagger is not traced to any
source in #177 to #180), and its tests use `tests/fake_forgejo.py`, a model of
that reading, which is not evidence of a server. On 2026-12-09, against one
scratch repository on Forgejo 15.0.12, with a token: `tf setup` (13 labels
created, three files written), every `tf issue` verb, and `tf pr` create,
list, view, checks, claim, review, comments, gate and merge (PR #363's "Live
runs"; the merge ran against a `gate` status posted by hand, because the
scratch repository's CI never went green). Not run: branch protection (the
token got 403), a real CI pass, several required contexts, a 405 or 409 merge
refusal, `behind`, stacked-PR retargeting, the closing keyword after a merge,
and the log of a failed Actions job (`tf pr checks` prints the link and says
no log is available, since no API for it was found).

On GitHub, `tf pr gate` judges every required check and also the `gate` check, so a red
`gate` fails it whichever checks are required (no `gate` check at all is exit 2). It and `tf pr merge` can wait for CI (`tf pr review`
has no wait, read in `bin/tf`), bounded by
`TF_GATE_WAIT` and polled every `TF_GATE_POLL`; if your CI takes long, see
`tf --help` for both settings and how long the wait can run.

To set the wait for a project (GitHub and Forgejo mode), put it, in seconds, in
the `env` block of `.claude/settings.json`; the default is 480:

```json
{ "env": { "TF_GATE_WAIT": "540" } }
```

Observed once (Claude Code 2.1.352, `claude -p`, a scratch repository): a
subagent's Bash command printed the value set there. `tf` itself was not run in
that session, and an interactive session was not tried; there the docs apply
project `env` values only once the folder is trusted ([setup.md](setup.md),
"Trust the folder first").

Keep the wait below the Bash timeout of the call, with room to spare, because
`tf` can run past its deadline by the last poll and the calls after it. The
agent prompts ask for 600000 ms (600 s), which is also the Bash tool's default
maximum; raising `BASH_MAX_TIMEOUT_MS` alone does not change what they ask for.
A call that outlasts its timeout can be moved to the background, and in an
interactive session a background subagent's command can move after 3 minutes,
before its timeout (Claude Code docs,
[tools-reference](https://code.claude.com/docs/en/tools-reference), read). The
workflow rules say what an agent does then (`skills/workflow/SKILL.md`,
"Issues and PRs: `tf`").

Four read-only commands work in every mode: `tf pr checks N` (the checks, and the
failed-step log of a red one; locally the tail of a fresh `scripts/gate.sh` run),
`tf pr comments N`, `tf pr list --state open|closed|merged|all` and `tf worktree`
(the list form: leftover agent worktrees and `worktree-agent-*` branches, local git
only). Its `--apply` form removes the ones holding no work: the human runs it, or
the manager in its Phase 4 on the human's yes, or without asking at the end of a
backlog run in which every PR was reviewed and merged (workflow rules, Cleanup).
The tests use the fake `gh`. Against real GitHub, on this GitHub-mode repository,
`tf pr list` ran (`--state open` by the quality reviewer of PR #414, `--state
all` again on 2026-12-17), `tf pr checks 414` printed `gate: pass` and `tf pr
comments 414` printed the two verdict reviews of PR #414 (all three run on
2026-12-17, #415). What stays not run: the failed-step log of a red check
(`gh run view --log-failed` was read from `gh` 2.106.0's help, and `tf pr checks`
met no red check). On
Forgejo, `tf pr checks` and `tf pr list` ran against the scratch repository,
`tf pr comments` showed the COMMENT review (PR #363). `tf worktree` never calls
`gh`: a dry run of it listed this repository's leftovers on 2026-12-15, and
`--apply` was not run here (the workflow rules, Cleanup, record it only under
`-p` in a scratch repository, #392).

`tf mode` then prints `github` (`forgejo` in Forgejo mode). If `gh` is
missing, logged out, or the remote isn't GitHub, every `tf` command stops with
exit 2 rather than falling back to local.

This section is GitHub only: if your token for the repository is kept in a variable not named `GH_TOKEN`,
override `GH_TOKEN` for one command (never write the token itself in the
command; it would land in your shell history):

```bash
GH_TOKEN="$OTHER_VAR" tf issue view 12      # or: env GH_TOKEN="$OTHER_VAR" tf issue view 12
```

This works because `tf` does not read a token (`bin/tf` contains no
`GH_TOKEN` or `GITHUB_TOKEN`, read); it runs `gh`, which reads `GH_TOKEN` from
its environment (read). Run: `tf issue view` and `tf pr view` (the `env` form),
`tf issue view` (the shell-prefix form), `tf issue create` and
`tf issue comment` (shell-prefix form), all returning correct data, and a bad
value in either form makes `tf` exit 2 with "gh is not authenticated", so the
overridden value is the one used. Not verified: the other write commands
(`tf issue edit`, `tf issue close`, `tf pr create`, `tf pr claim`,
`tf pr review`, `tf pr merge`, `tf pr release`); they go through the same
`gh` calls, a reading of `bin/tf`, not a run. The push inside `tf pr create` is
a `git push` to the configured remote (read, not run), so it authenticates
with git's credential for that remote (an SSH key for an SSH remote), not with
`GH_TOKEN`; for an HTTPS remote it depends on your git credential helper, not
verified. The override applies to that one command. Whether starting the
session as `GH_TOKEN="$OTHER_VAR" claude --agent teamflow:manager` makes every
agent's `tf` use that token is not verified: a profile that sets `GH_TOKEN`
could override it in each command's shell.
