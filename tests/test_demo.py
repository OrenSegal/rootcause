"""`rootcause demo` is the README quickstart: it must run from an installed package, with
no key, no network and no clone, and grade every bundled case."""

from pathlib import Path

from typer.testing import CliRunner

from rootcause.interfaces.cli import DEMO, DEMO_CASES, app

ROOT = Path(__file__).resolve().parent.parent


def test_the_demo_grades_every_bundled_case(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # not a clone: only the package data is there
    out = CliRunner().invoke(app, ["demo"])
    assert out.exit_code == 0, out.output
    # The two CI cases fire rules that are set to abstain (docs/rules-stop-rule-prereg.md).
    assert "1 of 3 graded pass" in out.output
    assert out.output.count("fired and is set to abstain") == 2
    assert not list(tmp_path.iterdir())  # writes nothing


def test_the_bundled_cases_are_byte_copies_of_the_committed_cases():
    for name, _, _ in DEMO_CASES:
        src = ROOT / ("scenarios" if name[0].isdigit() else "benchmarks/ci/test") / name
        bundled = sorted(p.name for p in (DEMO / name).iterdir())
        assert bundled == sorted(p.name for p in src.iterdir())
        for f in bundled:
            assert (DEMO / name / f).read_bytes() == (src / f).read_bytes(), f
