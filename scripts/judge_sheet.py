"""Draw the blind grading page for the prose judge, and score the labels it returns.

    uv run python scripts/judge_sheet.py                      # writes audit/judge/
    uv run python scripts/judge_sheet.py --score labels.json --verdicts DIR/MODEL.jsonl

The page shows the explanation and the same records the judge saw, and asks the judge's
question. It never shows whether a card carries a planted error, the grade, the case id
or any verdict. audit/judge/draw.csv does, so the labeller does not open it. The draw
reads the first grade, never a judge's output. Design: docs/judge-prereg.md."""

import argparse
import csv
import html
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

from audit_score import kappa
from judge_eval import ROOT, SWEEPS, items

OUT = ROOT / "audit" / "judge"
SEED = 20261230
CONFIGS = ("haiku-5.5-high", "haiku-5.5-high-cite")
FAILED, PASSED, PLANTED = 10, 20, 10
Card = tuple[str, str, str]  # case id, arm, stratum


def already_drawn() -> set[str]:
    """The 30 cases of an earlier blind sheet the same person still has to label:
    random.Random(20261208).sample(sorted test ids, 30)."""
    with (ROOT / "benchmarks/ci/labels.csv").open() as f:
        ids = sorted(r["id"] for r in csv.DictReader(f) if r["split"] == "test")
    return set(random.Random(20261208).sample(ids, 30))


def failed_cases() -> set[str]:
    """Cases where any Haiku run failed the main grade."""
    rows = (ROOT / "results/sweeps" / SWEEPS["test"] / "rows.jsonl").read_text().splitlines()
    return {
        r["scenario_id"]
        for r in map(json.loads, rows)
        if r["config"] in CONFIGS and not r["grade"]["passed"]
    }


def strata(all_items: list[dict[str, Any]]) -> dict[str, list[str]]:
    skip, failed = already_drawn(), failed_cases()
    ids = sorted({x["id"] for x in all_items} - skip)
    return {
        "failed": [i for i in ids if i in failed],
        "passed": [i for i in ids if i not in failed],
    }


def draw(all_items: list[dict[str, Any]]) -> list[Card]:
    rng = random.Random(SEED)
    pools = strata(all_items)
    cards: list[Card] = [(i, "as_recorded", "failed") for i in rng.sample(pools["failed"], FAILED)]
    cards += [(i, "as_recorded", "passed") for i in rng.sample(pools["passed"], PASSED)]
    used = {c[0] for c in cards}
    left = [
        x["id"]
        for x in all_items
        if x["arm"] == "planted" and x["id"] in {*pools["failed"], *pools["passed"]} - used
    ]
    cards += [(i, "planted", "planted") for i in rng.sample(sorted(left), PLANTED)]
    rng.shuffle(cards)
    return cards


def section(name: str, item: dict[str, Any]) -> str:
    e = html.escape
    lines = "".join(
        f"<li><code>{e(k)}</code> {e(v.removeprefix(f'commit {k} '))}</li>"
        for k, v in item["shown"].items()
    )
    choices = "".join(
        f'<label><input type="radio" name="{name}" value="{value}"> {text}</label>'
        for value, text in (
            ("clean", "No record contradicts it"),
            ("contradicted", "A record contradicts it"),
            ("unsure", "Can't tell"),
        )
    )
    return (
        f'<section id="{name}"><h2>{name}</h2><p class="claim">{e(item["summary"])}</p>'
        f"<details open><summary>Records ({len(item['shown'])})</summary><ul>{lines}</ul>"
        f"</details><fieldset><legend>Your call on {name}</legend>{choices}"
        f'<label class="words">Wrong words, copied from the explanation, one per line'
        f'<textarea name="{name}-words" rows="2"></textarea></label></fieldset></section>'
    )


def page(sections: list[str]) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>rootcause: blind grading page</title><style>
:root {{ color-scheme: light dark }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 62rem; margin: 0 auto; padding: 1rem }}
section {{ border-top: 2px solid; margin-top: 2.5rem }}
.claim {{ font-size: 1.1rem; max-width: 46rem }}
details ul {{ max-height: 24rem; overflow: auto; padding: 0; list-style: none; font-size: .85rem;
  border: 1px solid #8886 }}
details li {{ padding: .2rem .5rem; border-bottom: 1px solid #8883; overflow-wrap: anywhere }}
fieldset {{ border: 1px solid #8886; margin-top: 1rem }}
label {{ display: inline-block; margin-right: 1.5rem; padding: .3rem 0 }}
.words {{ display: block }} textarea {{ display: block; width: 100%; font: inherit;
  box-sizing: border-box }}
footer {{ position: sticky; bottom: 0; background: Canvas; border-top: 1px solid;
  padding: .6rem 0 }}
button {{ font: inherit; padding: .4rem 1rem }}
</style></head><body><main>
<h1>Blind grading page</h1>
<p>{len(sections)} explanations of failed CI runs, written by a model. For each one: does any
record listed under it <b>contradict</b> a statement in it?</p>
<ul>
<li>A contradiction is specific: a wrong number, file, test, job or commit, or something that
passed called failed. Copy the wrong words.</li>
<li>The records are an excerpt. A statement they do not mention is <b>not</b> a contradiction.</li>
<li>Rounding, short names and paraphrase are fine. So is a conclusion you would not have
drawn.</li>
<li>A commit record lists every file that commit changed.</li>
<li>Some explanations had one error put in on purpose. The page does not say which or how
many.</li>
</ul>
<p>Answers are kept in this browser as you go. Use only this page: do not open
<code>draw.csv</code>, the results or the run on GitHub until you have downloaded your
labels.</p>
<form id="f">{"".join(sections)}</form></main>
<footer><button type="button" id="save">Download labels</button> <span id="n" role="status"></span>
</footer><script>
const form = document.getElementById("f"), key = "rootcause-judge-{SEED}";
const cards = [...document.querySelectorAll("section")].map((s) => s.id);
const read = () => Object.fromEntries(new FormData(form));
for (const [k, v] of Object.entries(JSON.parse(localStorage.getItem(key) || "{{}}")))
  form.elements[k].value = v;
const show = () => {{
  const n = cards.filter((c) => read()[c]).length;
  document.getElementById("n").textContent = `${{n}} of ${{cards.length}} done`;
}};
form.addEventListener("input", () => {{
  localStorage.setItem(key, JSON.stringify(read()));
  show();
}});
document.getElementById("save").addEventListener("click", () => {{
  const url = URL.createObjectURL(new Blob([JSON.stringify(read(), null, 1)]));
  Object.assign(document.createElement("a"), {{ href: url, download: "labels.json" }}).click();
}});
show();
</script></body></html>
"""


def table(pairs: list[tuple[str, str]]) -> str:
    seen = Counter(pairs)
    k = kappa(pairs)
    cells = ", ".join(
        f"{a} by the person and {b} by the check: {seen[a, b]}"
        for a in ("contradicted", "clean")
        for b in ("contradicted", "clean")
    )
    return f"{cells}; kappa {'undefined' if k is None else f'{k:.2f}'}"


def score(labels: Path, verdicts: Path) -> str:
    given = json.loads(labels.read_text())
    rows = {(r["id"], r["arm"]): r for r in map(json.loads, verdicts.read_text().splitlines())}
    with (OUT / "draw.csv").open() as f:
        cards = list(csv.DictReader(f))
    left = [c["card"] for c in cards if not given.get(c["card"])]
    if left:
        raise SystemExit(f"not labelled yet: {', '.join(left)}")
    lines = []
    for stratum in ("failed", "passed", "planted"):
        mine = [c for c in cards if c["stratum"] == stratum]
        sure = [c for c in mine if given[c["card"]] != "unsure"]
        lines.append(f"- {stratum}: {len(mine)} cards, {len(mine) - len(sure)} marked unsure")
        for name, field in (("judge", "findings"), ("string check", "string_check")):
            pairs = [
                (
                    given[c["card"]],
                    "contradicted" if rows[c["case_id"], c["arm"]].get(field) else "clean",
                )
                for c in sure
            ]
            lines.append(f"  - {name}: {table(pairs)}")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--score", type=Path, metavar="LABELS")
    ap.add_argument("--verdicts", type=Path)
    a = ap.parse_args()
    if a.score:
        if not a.verdicts:
            ap.error("--score needs --verdicts")
        print(score(a.score, a.verdicts))
        return
    all_items = items("test")
    by_key = {(x["id"], x["arm"]): x for x in all_items}
    cards = draw(all_items)
    names = [f"J{i + 1:02d}" for i in range(len(cards))]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "page.html").write_text(
        page([section(n, by_key[c[0], c[1]]) for n, c in zip(names, cards, strict=True)])
    )
    with (OUT / "draw.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["card", "case_id", "arm", "stratum"])
        w.writerows([n, *c] for n, c in zip(names, cards, strict=True))
    sizes = {k: len(v) for k, v in strata(all_items).items()}
    print(f"{len(cards)} cards -> {OUT.relative_to(ROOT)}/ (seed {SEED}); pools {sizes}")


if __name__ == "__main__":
    main()
