#!/usr/bin/env bash
# Build the distribution and check it the way a user would meet it. Publishes nothing.
#
#     bash scripts/check_dist.sh
#
# 1. uv build (sdist, then the wheel from the sdist)
# 2. the wheel's metadata names the project rootcause-agent, at pyproject's version
# 3. the wheel installs into a new, empty virtual environment
# 4. `rootcause --help` runs there, and `rootcause demo` grades 3 of 3 with no network or key
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cd "$root"
version=$(uv version --short)
uv build --out-dir "$work/dist"

wheel=$(ls "$work"/dist/*.whl)
metadata=$(unzip -p "$wheel" '*.dist-info/METADATA')
grep -qx "Name: rootcause-agent" <<<"$metadata" || { echo "wheel is not named rootcause-agent" >&2; exit 1; }
grep -qx "Version: $version" <<<"$metadata" || { echo "wheel version is not $version" >&2; exit 1; }
unzip -p "$wheel" '*.dist-info/entry_points.txt' | grep -qx "rootcause = rootcause.interfaces.cli:app" \
  || { echo "console script rootcause is missing" >&2; exit 1; }

uv venv --quiet --python 3.14 "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" "$wheel"

# Run from the empty work directory, so the checkout's src/ cannot be imported by accident.
cd "$work"
venv/bin/rootcause --help >/dev/null
venv/bin/rootcause demo | tail -n 2 | grep -q "3 of 3 graded pass" \
  || { echo "rootcause demo did not grade 3 of 3" >&2; exit 1; }

echo "ok: rootcause-agent $version builds, installs clean, CLI help and demo run"
