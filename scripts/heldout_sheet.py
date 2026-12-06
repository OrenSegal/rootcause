"""Draw 30 held-out cases and write a labelling sheet that shows less than the first
audit's sheet does.

    uv run python scripts/heldout_sheet.py

The first audit kit (scripts/audit_sheet.py, audit/PREREGISTRATION.md) shows what the
next green run changed, and a "the same commit ran again" line gives a not_change case
away. This sheet shows only three things per case:

- the log excerpt: the end of the failing step, the same excerpt the first sheet uses;
- the commits under test: short id and headline;
- the diff summary: the files each commit changed and how (added, modified, removed).
  The benchmark stores no patch text.

It never shows the stored label, the class, the category, the guilty commit, the label
source, the mining round, the verdict notes, the fix, the repository field, the run
link or the case id. Cards are numbered H01 to H30. audit/heldout/draw.csv maps each
number to its case id and is the only file that does; the labeller does not open it.

The draw is a simple random sample of 30 from the 117 held-out (test) cases, without
stratification, so the sheet's class mix is the held-out set's own mix up to chance and
the labeller cannot count on a fixed number of each class.
"""

import argparse
import csv
import html
import importlib.util
import json
import random
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CI = ROOT / "benchmarks" / "ci"
OUT = ROOT / "audit" / "heldout"
SEED = 20261206
N = 30

_spec = importlib.util.spec_from_file_location(
    "audit_sheet", Path(__file__).resolve().parent / "audit_sheet.py"
)
assert _spec and _spec.loader
_first = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_first)
excerpt, failed_step = _first.excerpt, _first.failed_step


def draw(labels: list[dict[str, str]], seed: int = SEED, n: int = N) -> list[str]:
    """n held-out case ids. Reads only the id and split columns: the class cannot
    steer the draw. The sample's order is the sheet's order."""
    ids = sorted(row["id"] for row in labels if row["split"] == "test")
    return random.Random(seed).sample(ids, n)


def card(number: str, case_id: str) -> str:
    """One card, built from the case id alone: the failing log, and the commits under
    test with their files. It reads no label table and no stored answer."""
    case_dir = CI / "test" / case_id
    alert = yaml.safe_load((case_dir / "scenario.yaml").read_text())["alert"]
    commits = json.loads((CI / "provenance" / case_id / "commits.json").read_text())
    e = html.escape
    out = [f'<section id="{number}"><h2>{number}</h2>']
    out.append(f"<h3>Commits under test ({len(commits)}) and what each changed</h3><ol>")
    for c in commits:
        files = c.get("files", [])
        listed = "".join(
            f"<li>{e(f.get('status', 'changed'))}: <code>{e(f['filename'])}</code></li>"
            for f in files
        )
        out.append(
            f"<li><code>{e(c['oid'][:10])}</code> {e(c['messageHeadline'])}"
            f"<br><small>{len(files)} file{'s' if len(files) != 1 else ''}</small>"
            f"<ul>{listed or '<li>(no files listed)</li>'}</ul></li>"
        )
    out.append("</ol>")
    log = excerpt(case_dir, alert["service"], failed_step(alert["summary"]))
    out.append(f"<h3>Failing log excerpt</h3><pre>{e(chr(10).join(log))}</pre></section>")
    return "\n".join(out)


def sheet(ids: list[str]) -> str:
    head = (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<title>rootcause held-out labelling sheet</title><style>"
        "body{font:15px/1.5 system-ui,sans-serif;max-width:60rem;margin:2rem auto;"
        "padding:0 1rem}pre{background:#f6f6f6;padding:.6rem;overflow-x:auto;font-size:12px;"
        "max-height:28rem}section{border-top:2px solid #333;margin-top:2rem}"
        "small{color:#555}</style></head><body>"
        "<h1>rootcause: held-out labelling sheet</h1>"
        f"<p>{len(ids)} failed CI runs on pull requests. For each one, decide from the card "
        "alone: did a commit under test cause this failure? Fill one row per card in "
        "<code>audit/heldout/blank.csv</code>:</p><ul>"
        "<li><b>class</b>: <code>change</code> (a commit under test caused it), "
        "<code>not_change</code> (something else: a flaky test, the runner, the network, an "
        "upstream release), or <code>unsure</code>.</li>"
        "<li><b>guilty_commit</b>: for <code>change</code>, the 10-character id of the "
        "commit that caused it. Leave it empty otherwise.</li>"
        "<li><b>minutes</b>: about how long the card took you.</li></ul>"
        "<p>Use only this page. Do not open <code>audit/heldout/draw.csv</code>, the "
        "benchmark files, the results, or the run on GitHub: the run page shows whether a "
        "re-run passed.</p>"
    )
    cards = "\n".join(card(f"H{i + 1:02d}", case_id) for i, case_id in enumerate(ids))
    return head + cards + "</body></html>\n"


def unblind(filled: Path) -> Path:
    """Write filled-by-case.csv next to a filled sheet: the same rows with the case id
    in place of the card number, which is the form scripts/audit_score.py reads."""
    with (OUT / "draw.csv").open() as f:
        case_of = {r["card"]: r["case_id"] for r in csv.DictReader(f)}
    with filled.open() as f:
        rows = list(csv.DictReader(f))
    unknown = [r["card"] for r in rows if r["card"] not in case_of]
    if unknown:
        raise SystemExit(f"not cards of this sheet: {', '.join(unknown)}")
    out = filled.with_name("filled-by-case.csv")
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "class", "guilty_commit", "minutes"])
        w.writerows(
            [case_of[r["card"]], r["class"], r["guilty_commit"], r.get("minutes", "")] for r in rows
        )
    return out


def main() -> None:
    with (CI / "labels.csv").open() as f:
        labels = list(csv.DictReader(f))
    ids = draw(labels)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sheet.html").write_text(sheet(ids))
    with (OUT / "draw.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["card", "case_id", "seed"])
        w.writerows([f"H{i + 1:02d}", case_id, SEED] for i, case_id in enumerate(ids))
    with (OUT / "blank.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["card", "class", "guilty_commit", "minutes"])
        w.writerows([f"H{i + 1:02d}", "", "", ""] for i in range(len(ids)))
    print(f"{len(ids)} held-out cases -> {OUT.relative_to(ROOT)}/ (seed {SEED})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--unblind", type=Path, help="a filled sheet to map back to case ids")
    args = parser.parse_args()
    if args.unblind:
        print(unblind(args.unblind))
    else:
        main()
