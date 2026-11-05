"""The live smoke script must refuse to spend without the flag and the key. Only the
refusal paths are tested; the script itself has not been run against the API."""

import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "smoke_anthropic.py"


def run(*args: str, key: str | None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    if key:
        env["ANTHROPIC_API_KEY"] = key
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60
    )


def test_it_refuses_without_the_spend_flag_even_with_a_key():
    done = run(key="sk-not-a-real-key")
    assert done.returncode == 2 and "--yes-spend" in done.stderr


def test_it_refuses_without_a_key_even_with_the_flag():
    done = run("--yes-spend", key=None)
    assert done.returncode == 2 and "ANTHROPIC_API_KEY" in done.stderr
