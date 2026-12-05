"""Holm correction over the 21 registered readings (sweeps/ci-test.yaml).

    python3 results/sweeps/ci-test-2026-11-23/readings/holm.py

Reads the sign-test counts that `rootcause diff` printed in diffs.md and ladder.md,
recomputes each exact two-sided p-value, and applies Holm's step-down correction at
alpha 0.05 over the whole family. The Sonnet-vs-Opus reading was not registered and
is left out.
"""

import re
from math import comb
from pathlib import Path

HERE = Path(__file__).parent


def sign_p(b: int, a: int) -> float:
    n = b + a
    if n == 0:
        return 1.0
    k = min(a, b)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def readings() -> list[tuple[str, int, int, str]]:
    out = []
    for name in ("diffs.md", "ladder.md"):
        text = (HERE / name).read_text()
        titles = re.findall(r"^## (.+)$", text, re.M) or [
            "ladder vs opus-cite, all",
            "ladder vs opus-cite, single-commit",
        ]
        signs = re.findall(r"B better on (\d+) cases, A better on (\d+)", text)
        verdicts = re.findall(r"\*\*Verdict: ([^.*]+)", text)
        out += [
            (t, int(b), int(a), v) for t, (b, a), v in zip(titles, signs, verdicts, strict=True)
        ]
    return [r for r in out if not r[0].startswith("sonnet-cite vs opus-cite")]


def main() -> None:
    rows = [(t, b, a, v, sign_p(b, a)) for t, b, a, v in readings()]
    m = len(rows)
    order = sorted(range(m), key=lambda i: rows[i][4])
    adj = [0.0] * m
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * rows[i][4]))
        adj[i] = running
    head = "| B better | A better | p | Holm p | diff verdict | survives Holm |"
    print(f"| reading ({m} registered) {head}")
    print("|---|---|---|---|---|---|---|")
    for (t, b, a, v, p), q in zip(rows, adj, strict=True):
        print(f"| {t} | {b} | {a} | {p:.2g} | {q:.2g} | {v} | {'yes' if q < 0.05 else 'no'} |")


if __name__ == "__main__":
    main()
