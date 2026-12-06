# Build check, 2026-12-06

Nothing was published, tagged or uploaded. `scripts/check_dist.sh` repeats every step below.

| step | result |
|---|---|
| `uv build` | pass: `rootcause_agent-0.4.0.tar.gz` and `rootcause_agent-0.4.0-py3-none-any.whl` (wheel built from the sdist) |
| metadata | `Name: rootcause-agent`, `Version: 0.4.0`, `Requires-Python: >=3.14`, `License-Expression: MIT`, extras `rag`, `otel`, `langgraph` |
| console script | `rootcause = rootcause.interfaces.cli:app` |
| `twine check` | pass on both files |
| install in a new, empty venv (Python 3.14.6) | pass |
| `rootcause --help` from that venv | pass, exit 0 |
| `rootcause demo` from that venv, no network or key | `3 of 3 graded pass` |
| name on PyPI | `https://pypi.org/pypi/rootcause-agent/json` returns 404: still unclaimed |

The sdist holds `LICENSE`, `README.md`, `pyproject.toml` and `src/rootcause` (with the three bundled demo cases). It holds no tests, benchmark or results.

## Found, not fixed

1. **The README is the PyPI long description, and its relative links will not resolve there.** At least 15 links point at files in the repository (`docs/ci-benchmark.md`, `benchmarks/ci/README.md`, `LICENSE`). On pypi.org they render as dead links. Fix before the first publish: make them absolute `https://github.com/OrenSegal/rootcause/blob/v0.4.0/...` links, or give PyPI a shorter README of its own.
2. **Mermaid blocks do not render on PyPI.** They appear as code.
3. **The author email in `pyproject.toml` becomes public on the PyPI page.** That is the field's purpose; change it before publishing if a different address is wanted.
4. **The build backend is pinned to `uv_build>=0.13.1,<0.14.0`.** The build fetched it from PyPI with a local uv 0.11.32, so the pin, not the installed uv, decides the backend.
5. **`Requires-Python: >=3.14`** keeps out everyone on 3.13 and older, including `uvx` users without a managed 3.14. This is a choice, noted because it limits who can install.

## Not done

Publishing, tagging and the trusted-publisher setup. Those steps are in `docs/release.md` and need a person.
