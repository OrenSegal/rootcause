# CLAUDE.md

Rules for an agent that works in this repository. Each rule comes from a failure that occurred here.

## Gates

CI runs these commands. Run all of them before each commit and each push. Do not push when a gate fails.

```bash
uv sync --locked --all-extras
uv run ruff format --check .
uv run ruff check .
uv run ty check
uv run lint-imports
uv run pytest -q
```

- Run `uv sync --locked --all-extras` first. Without the extras, `ty` reports unresolved imports that CI does not report.
- The CI test job installs no extras (`uv sync --locked`). A test that needs an extra must skip when the extra is missing.
- `.claude/hooks/fast-gates.sh` runs the `fast` command of `.brigade/config.yaml` (the four static gates) before `git commit` and `git push`, and blocks on failure. It does not run pytest (`verify`). Run pytest yourself. Change gate commands in `.brigade/config.yaml` only.

Reason: before 2026-12-05, 8 of 12 failed CI runs were `ty` or `ruff` errors. A local run finds them in seconds.

## CLI tests

CI sets `FORCE_COLOR` and a narrow terminal. Then rich splits option names such as `--truth-class` in error output, and a string assert fails in CI only. Make each `CliRunner` like this:

```python
runner = CliRunner(
    env={"NO_COLOR": "1", "FORCE_COLOR": None, "GITHUB_ACTIONS": None, "COLUMNS": "200"}
)
```

To find this failure locally, run `COLUMNS=40 FORCE_COLOR=1 uv run pytest tests/<file>`.

## Merges

- Do not merge a pull request while CI is red or still running. PRs #18, #32 and #33 merged red and needed follow-up fixes.
- Do not open a fix-up PR for a gap that the gates could find. Run the gates before the first PR.

## Numbers in documents

Each number in a document, a CHANGELOG entry or a commit message must come from a result file or a command that you ran in this session. Put the file path or the command next to the number. Do not write a result that you did not run. Three "Correct the … write-up" commits in the history fixed such numbers.

## Layers

`pyproject.toml` (import-linter) enforces these rules:

- Order: `interfaces` → `composition` → `adapters` → `application` → `domain`. A layer imports only the layers to its right.
- `interfaces` (the CLI) never imports `adapters`. It goes through `composition`.
- `application` and `domain` never import yaml, typer, sqlite3, httpx2, numpy, mcp, opentelemetry or langgraph. `application` may use `anthropic.types`, but not the client (`tests/test_contracts.py`).

## Documents

Write documents in ASD-STE100 Simplified Technical English. Use a mermaid diagram when a document shows a flow.
