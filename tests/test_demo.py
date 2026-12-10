"""`rootcause demo` is the README quickstart: it must run from an installed package, with
no key, no network and no clone, and grade every bundled case."""

import asyncio
import json
import random
from pathlib import Path

from typer.testing import CliRunner

from rootcause.adapters.rules import RulesEngine
from rootcause.application.triage import ALL_ANSWER, STATES, State, rule_of
from rootcause.composition import (
    DEMO_LADDER,
    DEMO_SWEEP,
    load_case,
    open_events,
    read_sweep,
    recorded_ladder_run,
    replay_recorded,
)
from rootcause.interfaces.cli import DEMO, DEMO_CASES, app

ROOT = Path(__file__).resolve().parent.parent
CI_CASES = [name for name, _, _ in DEMO_CASES if name.startswith("ci-")]


def _fired(name: str) -> str | None:
    """The first rule that fires on a bundled case, answering or not."""
    run = asyncio.run(
        RulesEngine(ALL_ANSWER).investigate(load_case(DEMO / name), events=open_events())
    )
    return rule_of(run.answer.summary) if run.answer else None


def test_the_demo_grades_every_bundled_case(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # not a clone: only the package data is there
    out = CliRunner().invoke(app, ["demo"])
    assert out.exit_code == 0, out.output
    assert out.output.count("grade against the known answer:") == len(DEMO_CASES)
    held = [n for n in CI_CASES if (rule := _fired(n)) and STATES[rule] == "abstains"]
    assert held  # the demo keeps a case where a held rule fires, whatever STATES says
    assert out.output.count("fired and is set to abstain") == len(held)
    # Every case the rules leave gets the ladder's recorded answer, graded, never a model.
    answered_by_rules = [n for n in CI_CASES if (r := _fired(n)) and STATES[r] == "answers"]
    replayed = len(CI_CASES) - len(answered_by_rules)
    assert out.output.count("no model called") == replayed
    assert not list(tmp_path.iterdir())  # writes nothing


def test_the_bundled_cases_are_byte_copies_of_the_committed_cases():
    for name, _, _ in DEMO_CASES:
        src = ROOT / ("scenarios" if name[0].isdigit() else "benchmarks/ci/test") / name
        bundled = sorted(p.name for p in (DEMO / name).iterdir())
        assert bundled == sorted(p.name for p in src.iterdir())
        for f in bundled:
            assert (DEMO / name / f).read_bytes() == (src / f).read_bytes(), f


def test_the_recorded_answers_are_the_ladders_committed_runs():
    """Each bundled run is the one `rootcause ladder` used for that case's repeat 0 with
    every rule held (the states on 2026-12-09), copied from the sweep's runs.sqlite, and
    regrades the same as its committed row."""
    recorded = json.loads((DEMO / "recorded.json").read_text())
    assert sorted(recorded) == sorted(CI_CASES)
    sweep = ROOT / DEMO_SWEEP
    rows = {(r.config, r.scenario_id, r.rep): r for r in read_sweep(sweep)[0]}
    for name, rec in recorded.items():
        case = load_case(ROOT / "benchmarks/ci/test" / name)
        held: dict[str, State] = dict.fromkeys(STATES, "abstains")  # when they were bundled
        found = asyncio.run(recorded_ladder_run(sweep, *DEMO_LADDER, case, rec["rep"], held))
        assert found == (rec["config"], rec["run"]), name
        regraded = replay_recorded(case, rec).grade.passes()
        assert regraded == rows[(rec["config"], name, rec["rep"])].grade.passes(), name


def test_the_ipykernel_case_is_the_seeded_draw():
    ids = sorted(p.name for p in (ROOT / "benchmarks/ci/test").iterdir())
    assert random.Random(20261209).choice(ids) == "ci-ipykernel-40696432425"
