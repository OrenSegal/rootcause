# rootcause

Incident-investigation agent plus the eval harness that grades it. Hand-written loop (no agent framework); results are committed and reproducible without an API key.

## Commands

Run the CI set before calling work done (same as CONTRIBUTING.md):

```bash
uv sync --locked --all-extras
uv run ruff format --check . && uv run ruff check .
uv run ty check
uv run lint-imports
uv run pytest -q
uv run rootcause eval --min-pass-rate 0.05   # no API key, no spend
```

Python >= 3.14, managed with `uv`. Line length 100. pytest runs with `asyncio_mode = "auto"`.

## Architecture

`src/rootcause/` is layered: `domain` -> `application` -> `adapters` / `interfaces`, wired in `composition.py`. `import-linter` (`uv run lint-imports`) enforces the boundaries, so run it after moving imports. Domain code must not import adapters or interfaces.

CLI entry point is `rootcause.interfaces.cli:app`. PyPI name is `rootcause-agent`; the import package is `rootcause`.

## Rules

- Never run model-backed evals or sweeps without being asked: they spend real money. The no-key commands above are always safe.
- Committed results under `results/` and `scenarios*/` ground truth are evidence. Do not regenerate or edit them to make a number look better; scenario ground truth is committed before any run.
- Claims in README/docs must match the committed rows. Recompute with `uv run rootcause report <sweep-dir>` rather than editing figures by hand.
- Add or update a test that fails without the change. One change per PR.
- Do not commit or push unless asked.
