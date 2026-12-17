# What's in the plugin

| Path | What it is |
|---|---|
| `agents/` | The manager, three leads, and seven workers (researcher, implementer, five specialist reviewers), named `teamflow:<agent>`; frontmatter `model` is `opus` for the leads, `sonnet` for the workers and `inherit` for the manager, never a full ID (a project pins the aliases in its `.claude/settings.json`: [setup.md](setup.md), Models; asserted by `tests/test_agents.py`) |
| `archive/` | `code-reviewer.md`, retired from the pipeline (#258 D3), kept outside `agents/`, so not among the agents the plugin ships (not checked by loading the plugin) |
| `skills/workflow/` | The pipeline rules every agent follows |
| `hooks/` | The spawn hook (`hooks/check-spawn`, `hooks/hooks.json`): denies any spawn outside the spawn table, at every depth |
| `roles.json` | The spawn table (which role may spawn which, bare role names), read by `hooks/check-spawn`; the hook blocks every teamflow spawn if it is missing or invalid |
| `bin/tf` | Issues and PRs in any of the three modes (local, GitHub, Forgejo); `tf -h` lists every command |
| `bin/teamflow-config` | Print the repository's effective configuration |
| `templates/` | `gate.sh` and the PR template for every repository; `ci.yml` and `branch-ruleset.json` for GitHub mode; `forgejo-ci.yml` and `forgejo-branch-protection.json` for Forgejo mode |
| `tests/` | `python3 -m unittest discover -s tests` |

`bin/` is on the shell `PATH` while the plugin is enabled, for leads and
subagents alike.
