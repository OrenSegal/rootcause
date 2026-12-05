#!/usr/bin/env bash
# PreToolUse hook on Bash: run the static CI gates before `git commit` or `git push`.
# Exit 2 blocks the command and returns the failure output to Claude.
# Why: 8 of the 12 failed CI runs before 2026-12-05 were ty or ruff errors
# that these commands catch locally in a few seconds.
set -uo pipefail
cmd=$(jq -r '.tool_input.command // ""')
grep -Eq '(^|[;&|[:space:]])git[[:space:]]+(-C[[:space:]]+[^[:space:]]+[[:space:]]+)?(commit|push)([[:space:]]|$)' <<<"$cmd" || exit 0
cd "$(git rev-parse --show-toplevel 2>/dev/null || echo "${CLAUDE_PROJECT_DIR:-.}")" || exit 0
out=$(
  {
    uv run --quiet ruff format --check . &&
      uv run --quiet ruff check . &&
      uv run --quiet ty check &&
      uv run --quiet lint-imports
  } 2>&1
)
status=$?
if [ $status -ne 0 ]; then
  printf 'Static gates failed; fix before commit/push.\n%s\n' "$(tail -n 40 <<<"$out")" >&2
  exit 2
fi
exit 0
