#!/usr/bin/env bash
# The merge gate. One script, so what the implementer ran and what the
# review team ran cannot drift (teamflow workflow rules).
#
# Every step runs even after an earlier one fails: a reviewer wants the whole
# picture, not the first thing that broke. Exits non-zero if any step failed.
#
set -uo pipefail

cd "$(dirname "$0")/.."

results=()
failed=0

step() {
    local name="$1"
    shift
    printf '\n\033[1m── %s ─────────────────────────────\033[0m\n' "$name"
    if "$@"; then
        results+=("$name|pass")
    else
        results+=("$name|FAIL")
        failed=1
    fi
}

# Credentials: load .env ourselves rather than asking the caller to export it.
# No shell state survives between an agent's commands, so "export, then run
# the gate" in two commands leaves the gate with nothing.
if [ -f .env ]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
fi

# The scripts are the runbook, so a broken one is a broken process. Matched by
# shebang, not by *.sh, so extensionless scripts are not silently skipped.
shell_syntax() {
    local rc=0 f
    for f in scripts/*; do
        [ -f "$f" ] || continue
        case "$(head -1 "$f")" in
            '#!'*sh*) bash -n "$f" || { echo "gate: $f does not parse" >&2; rc=1; } ;;
        esac
    done
    return "$rc"
}
step "shell scripts parse" shell_syntax

# -- project checks ------------------------------------------------------------

compile_python() {
    python3 - bin/tf bin/teamflow-config hooks/check-spawn harnesses/codex/check-spawn \
        harnesses/codex/teamflow-codex tests/*.py <<'PY'
import sys
for path in sys.argv[1:]:
    compile(open(path, encoding="utf-8").read(), path, "exec")
PY
}
step "python compiles" compile_python

manifests_parse() {
    python3 -c 'import json, sys; [json.load(open(p)) for p in sys.argv[1:]]' \
        .claude-plugin/plugin.json .claude-plugin/marketplace.json templates/branch-ruleset.json \
        templates/forgejo-branch-protection.json hooks/hooks.json roles.json
}
step "manifests parse" manifests_parse

step "unit tests" python3 -m unittest discover -s tests

# Agents copy these command shapes, so bodies must reach tf as a quoted
# heredoc on stdin (#9): double quotes run backtick spans as commands, and in
# single quotes an apostrophe in prose ends the string and does the same.
# An inline --body in any form and a double-quoted --title are flagged on
# command lines only: a line naming a subcommand that takes a body (issue
# create|comment, pr create|review, however tf is spelled) or starting with a
# flag (a wrapped command). Prose such as "the --body flag" has neither, so it
# passes (#14). A heredoc whose delimiter is not quoted is flagged on every
# line, since it expands backticks and $ wherever it writes: <<WORD, or
# << WORD with an uppercase delimiter, so "std::cout << x" passes.
# shortcut: a body or title on a wrapped line that neither names a subcommand
# nor starts with a flag is missed, and so is a heredoc with a space and a
# lowercase delimiter; upgrade if the docs start doing either.
quoting_is_safe() {
    local command='(issue|pr)[[:space:]]+(create|comment|review)|^[[:space:]]*--'
    local unsafe='--body([[:space:]=]|$)|--title(=|[[:space:]]+)"'
    local heredoc='<<-?([A-Za-z_]|[[:space:]]+[A-Z_])'
    local bad=0 p
    # grep exits 2 on a missing operand even after a match, which would skip `&& bad=1` (#331).
    for p in "$@"; do
        [ -e "$p" ] || { echo "gate: quoting check: no such path: $p" >&2; bad=1; }
    done
    grep -rnE -- "$command" "$@" | grep -E -- "$unsafe" && bad=1
    grep -rnE -- "$heredoc" "$@" && bad=1
    return "$bad"
}
step "agent docs pass bodies safely" quoting_is_safe agents skills docs README.md

# Plugin validation needs the claude CLI (no login). CI installs it, so in CI
# a missing claude fails the gate rather than skipping a required check.
missing_claude() {
    echo "gate: claude is not installed; CI must install it to validate the plugin" >&2
    return 1
}
# Claude Code 2.1.345 warns that claude.ai refuses a plugin with a bin/ folder.
# teamflow ships tf and teamflow-config from bin/ (agents need them on PATH), so
# that one warning is accepted (#365); any other warning or error still fails.
# Relies on the validator's wording ("Found N warning:" then "bin: claude.ai
# refuses"); it may change between Claude Code releases, and then the gate fails.
# shortcut: a warning listed under another heading is not seen, upgrade if one appears.
validate_plugin() {
    local out
    claude plugin validate --strict "$@" && return 0
    out=$(claude plugin validate "$@" 2>&1) || { echo "$out"; return 1; }
    echo "$out"
    echo "$out" | awk '
        /^⚠ Found [0-9]+ warnings?:$/ { on = 1; next }
        on && /^[^ ]/ { on = 0 }
        on && /^  ❯ / { n++; if ($0 ~ /^  ❯ bin: claude\.ai refuses a plugin with files in its bin\/ folder/) b++ }
        END { exit !(b > 0 && b == n) }'
}
if command -v claude >/dev/null 2>&1; then
    step "plugin validates" validate_plugin .claude-plugin/plugin.json
    step "marketplace validates" validate_plugin .
elif [ -n "${CI:-}" ]; then
    step "plugin validates" missing_claude
    step "marketplace validates" missing_claude
else
    results+=("plugin validates|skipped — claude not installed")
    results+=("marketplace validates|skipped — claude not installed")
fi

# -- summary: paste this table into the PR body / review ----------------------

printf '\n\033[1m── gate summary ─────────────────────────────\033[0m\n\n'
echo '| check | result |'
echo '| :--- | :--- |'
for row in "${results[@]}"; do
    echo "| ${row%%|*} | ${row#*|} |"
done
echo

if [ "$failed" -ne 0 ]; then
    echo "gate: FAILED — do not open a PR, do not merge." >&2
    exit 1
fi
echo "gate: green."
