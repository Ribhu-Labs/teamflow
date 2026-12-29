# teamflow

A Claude Code plugin that runs a three-team agent pipeline in any repository:
research turns goals into Issues, implementation works them in isolated
worktrees, and review takes part in every PR before it merges, under a
manager that routes each handoff. Every PR is reviewed in rounds, each by one
fresh reviewer that records the one verdict and arms or runs the merge. In a code
review round that is a code reviewer working alone. In an audit round it is
audit-lead with five fresh specialist auditors: when the PR closes an Issue
labelled `severity:high`, when you ask for it, and for every later round of a PR
that has had one. A post-merge review that files follow-up Issues is optional and
runs only when you ask for it.

## Install

```
/plugin marketplace add Ribhu-Labs/teamflow
/plugin install teamflow@teamflow
```

Launch `claude` and ask it to setup the teamflow plugin.

## How it works

```mermaid
flowchart TD
    Goal["Goal, or Issue numbers, from the human"] --> Manager["manager: routes every handoff"]
    Manager -->|"goal or task with no Issue"| Research["research-lead and researchers: file Issues and a tracking Issue"]
    Manager -.->|"Issue numbers given (optional)"| Prep
    Manager -.->|"Review what we just built (optional)"| Post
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
where the two differ, the workflow rules win. How to run it is in
[docs/running.md](docs/running.md), which also records that per-PR review and
the optional loop were read in the rules, not run live. A code review round under
the manager has not been run.

An Issue labelled `needs-discussion` waits for your decision. The setting
`needs_discussion` can hand those decisions to a research team instead; read what
you give up first ([docs/setup.md](docs/setup.md), "Undecided Issues").

To give the team as little input as possible, see "Run with the least input" in
[docs/setup.md](docs/setup.md): the recommended settings, the risks, and what still
needs you.

Issues and PRs live in one of three
forges, set by `forge` in `.claude/teamflow.json`: `local` (the default), `github`
or `forgejo` ([docs/forge-modes.md](docs/forge-modes.md); setup in
[docs/setup.md](docs/setup.md)). Forgejo mode was written from the Forgejo
v15.0.11 source and tested against a fake, plus one run on a scratch
repository (Forgejo 15.0.12) up to a merge: a real CI pass, branch
protection and `behind` were not run.

## License

Copyright 2026 Ashish Kansara. Licensed under the Apache License, Version 2.0; see [LICENSE](LICENSE).
