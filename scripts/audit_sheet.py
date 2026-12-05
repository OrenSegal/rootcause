"""Draw the blind label audit: 40 benchmark cases, stratified by class and split, and
write audit/sheet.html (what the auditor reads) and audit/blank.csv (what the auditor
fills). The pre-registration is audit/PREREGISTRATION.md.

    uv run python scripts/audit_sheet.py

The draw is fixed by SEED and committed before anyone labels. The sheet shows only what
a person needs to judge the case: the failed job and step, an excerpt of the failing
log, the commits under test with the files each changed, and what the next green run
changed (the fix's commits and files; no patch text is stored in the benchmark). It
never shows the label, the class, the category, the label source, the mining round,
the verdict notes or the case's truth.
"""

import csv
import gzip
import html
import json
import random
import re
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / "benchmarks" / "ci"
OUT = ROOT / "audit"
SEED = 20261205
PER_STRATUM = 10  # 4 strata: change/not_change x dev/test
EXCERPT = 60  # log lines at most


def draw(labels: list[dict[str, str]], seed: int = SEED) -> list[dict[str, str]]:
    """10 cases from each class x split stratum, then shuffled so the sheet's order
    tells nothing about the stratum."""
    rng = random.Random(seed)
    strata: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in sorted(labels, key=lambda r: r["id"]):
        strata[(row["class"], row["split"])].append(row)
    picked = []
    for key in sorted(strata):
        picked += rng.sample(strata[key], PER_STRATUM)
    rng.shuffle(picked)
    return picked


def excerpt(case_dir: Path, job: str, step: str | None) -> list[str]:
    """The failed job's lines up to and including its last error line (where the failing
    step stops), at most EXCERPT, from the failed step when it is known; plus the last
    error lines of other jobs. Post-job clean-up lines come after the error and are left
    out."""
    with gzip.open(case_dir / "logs.jsonl.gz", "rt") as f:
        lines = [json.loads(line) for line in f if line.strip()]
    own = [x for x in lines if x["service"] == job]
    in_step = [x for x in own if step and x["message"].startswith(f"{step}: ")] or own
    errors = [i for i, x in enumerate(in_step) if x["level"] == "error"]
    end = errors[-1] + 1 if errors else len(in_step)
    chosen = in_step[max(0, end - EXCERPT) : end]
    others = [x for x in lines if x["service"] != job and x["level"] == "error"][-10:]
    return [f"[{x['service']}] {x['message']}" for x in [*others, *chosen]]


def failed_step(summary: str) -> str | None:
    found = re.search(r"step '(.+?)' in job", summary)
    return found.group(1) if found else None


def card(n: int, row: dict[str, str]) -> str:
    case_dir = CI / row["split"] / row["id"]
    scenario = yaml.safe_load((case_dir / "scenario.yaml").read_text())
    commits = json.loads((CI / "provenance" / row["id"] / "commits.json").read_text())
    fix = json.loads((CI / "provenance" / row["id"] / "fix.json").read_text())
    e = html.escape
    out = [
        f'<section id="{e(row["id"])}"><h2>{n}. {e(row["id"])}</h2>',
        f"<p><b>Repository:</b> {e(row['repo'])} &middot; "
        f'<a href="{e(row["run_url"])}">failed run</a></p>',
        f"<p><b>What failed:</b> {e(scenario['alert']['summary'])}</p>",
        f"<h3>Commits under test ({len(commits)})</h3><ol>",
    ]
    for c in commits:
        files = ", ".join(f["filename"] for f in c.get("files", [])) or "(no files listed)"
        out.append(
            f"<li><code>{e(c['oid'][:10])}</code> {e(c['messageHeadline'])}"
            f"<br><small>{e(files)}</small></li>"
        )
    out.append("</ol><h3>The next green run</h3>")
    if fix["status"] == "rerun":
        out.append("<p>The next green run tested the same commit again. No fix commit.</p>")
    else:
        fixed = ", ".join(c[:10] for c in fix.get("commits", [])) or "none listed"
        files = ", ".join(fix.get("files", [])) or "no files listed"
        out.append(
            f"<p>Fix commits: <code>{e(fixed)}</code><br>Files the fix changed: {e(files)}</p>"
        )
    alert = scenario["alert"]
    log = excerpt(case_dir, alert["service"], failed_step(alert["summary"]))
    out.append(f"<h3>Failing log excerpt</h3><pre>{e(chr(10).join(log))}</pre>")
    out.append("</section>")
    return "\n".join(out)


def sheet(rows: list[dict[str, str]]) -> str:
    head = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<title>rootcause label audit</title><style>body{font:15px/1.5 system-ui,sans-serif;"
        "max-width:60rem;margin:2rem auto;padding:0 1rem}pre{background:#f6f6f6;padding:.6rem;"
        "overflow-x:auto;font-size:12px;max-height:28rem}section{border-top:2px solid #333;"
        "margin-top:2rem}small{color:#555}</style></head><body>"
        "<h1>rootcause: blind label audit</h1>"
        "<p>For each case, decide: did a commit under test cause this CI failure? Write one "
        "row per case in <code>audit/blank.csv</code>:</p><ul>"
        "<li><b>class</b>: <code>change</code> (a commit under test caused it), "
        "<code>not_change</code> (something else: a flaky test, the runner, the network, an "
        "upstream release), or <code>unsure</code>.</li>"
        "<li><b>guilty_commit</b>: for <code>change</code>, the first 10 characters of the "
        "commit that caused it. Leave it empty otherwise.</li>"
        "<li><b>minutes</b>: about how long the case took you.</li></ul>"
        "<p>Do not open the case's files in the repository, the benchmark tables or the "
        "results while you audit. The failed-run link is allowed: it shows the same run.</p>"
    )
    cards = "\n".join(card(i + 1, r) for i, r in enumerate(rows))
    return head + cards + "</body></html>\n"


def main() -> None:
    with (CI / "labels.csv").open() as f:
        labels = list(csv.DictReader(f))
    rows = draw(labels)
    OUT.mkdir(exist_ok=True)
    (OUT / "sheet.html").write_text(sheet(rows))
    with (OUT / "blank.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "class", "guilty_commit", "minutes"])
        for r in rows:
            w.writerow([r["id"], "", "", ""])
    print(f"{len(rows)} cases -> audit/sheet.html, audit/blank.csv (seed {SEED})")


if __name__ == "__main__":
    main()
