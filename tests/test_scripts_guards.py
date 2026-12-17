"""Guards on the scripts and finetune entry points that touch sealed evidence or spend money,
and the numeric helpers behind cited figures. No network, nothing under benchmarks/ci is read
or written."""

import importlib.util
import sys
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = sorted((ROOT / "scripts").glob("*.py"))


def _load(path: Path, name: str | None = None):
    spec = importlib.util.spec_from_file_location(name or path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _script(name: str):
    return _load(ROOT / "scripts" / f"{name}.py")


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.stem)
def test_every_script_imports(path: Path):
    """A renamed internal breaks CI here, not at the next manual run."""
    _load(path)


def test_freeze_refuses_over_an_existing_freeze(tmp_path: Path, monkeypatch):
    freeze = _script("freeze_ci_benchmark")
    (tmp_path / "labels.csv").write_text("id\n")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "keep").write_text("sealed")
    monkeypatch.setattr(freeze, "OUT", tmp_path)
    with pytest.raises(SystemExit, match="--force"):
        freeze.main([])
    assert (tmp_path / "test" / "keep").read_text() == "sealed"
    assert (tmp_path / "labels.csv").read_text() == "id\n"


def test_freeze_guard_by_provenance_and_force(tmp_path: Path):
    freeze = _script("freeze_ci_benchmark")
    freeze.refuse_if_frozen(tmp_path, force=False)  # empty: fine
    (tmp_path / "provenance").mkdir()
    with pytest.raises(SystemExit):
        freeze.refuse_if_frozen(tmp_path, force=False)
    freeze.refuse_if_frozen(tmp_path, force=True)


def test_litmus_brief_names_the_missing_checkout(tmp_path: Path):
    brief = _script("litmus_brief")
    with pytest.raises(SystemExit, match="litmus checkout"):
        brief.import_litmus(tmp_path)


def test_litmus_brief_dry_run_writes_nothing(tmp_path: Path, monkeypatch, capsys):
    pkg = tmp_path / "litmus"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "operators.py").write_text(
        "from types import SimpleNamespace\n"
        "OPERATORS = ['op']\n"
        "def mutate_text(text, op):\n"
        "    return [SimpleNamespace(patched=text, description='d')]\n"
    )
    brief = _script("litmus_brief")
    monkeypatch.setattr(brief, "ROOT", tmp_path)
    monkeypatch.setattr(brief, "BRIEFS", tmp_path / "briefs")
    monkeypatch.setattr(brief, "SWEEP", tmp_path / "sweep.yaml")
    monkeypatch.setattr(sys, "path", [*sys.path])
    monkeypatch.delitem(sys.modules, "litmus", raising=False)
    monkeypatch.delitem(sys.modules, "litmus.operators", raising=False)
    brief.generate(tmp_path, dry_run=True)
    assert "dry run: 1 mutants" in capsys.readouterr().out
    assert not (tmp_path / "briefs").exists()
    assert not brief.SWEEP.exists()


def test_litmus_loop_dry_run_writes_nothing(tmp_path: Path, monkeypatch, capsys):
    loop = _script("litmus_loop")
    (tmp_path / "mutants.json").write_text('[{"name": "m0"}, {"name": "m1"}]')
    monkeypatch.setattr(loop, "ROOT", tmp_path)
    monkeypatch.setattr(loop, "MUTANTS", tmp_path)
    path = loop.write_sweep("dry-run-test-never-written", "scenarios", None, dry_run=True)
    assert not path.exists()
    assert "dry run: 3 configs x 3 repeats" in capsys.readouterr().out


def test_finetune_refuses_the_test_split():
    common = _load(ROOT / "finetune" / "common.py", "finetune_common")
    common.refuse_test_split(ROOT / "finetune" / "cv", ROOT / "benchmarks" / "ci" / "dev")
    for bad in (
        ROOT / "benchmarks" / "ci" / "test",
        ROOT / "benchmarks" / "ci" / "test" / "some-case",
    ):
        with pytest.raises(common.LeakageError):
            common.refuse_test_split(bad)


def _row(tokens: list[int], rates: list[Fraction]):
    usd = sum(t * r for t, r in zip(tokens, rates, strict=True)) / 1_000_000
    names = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
    usage = SimpleNamespace(**dict(zip(names, tokens, strict=True)))
    return SimpleNamespace(grade=SimpleNamespace(usage=usage, cost_usd=float(usd)))


def test_cost_breakdown_recovers_the_rates_that_priced_the_rows():
    cost = _script("cost_breakdown")
    rates = [Fraction(3), Fraction(15), Fraction("0.3"), Fraction("3.75")]
    rows = [
        _row(t, rates)
        for t in (
            [1000, 200, 5000, 300],
            [2000, 100, 100, 4000],
            [10, 3000, 2000, 50],
            [500, 500, 9000, 1000],
            [4000, 800, 700, 20],
        )
    ]
    got = cost.implied_rates(rows)
    assert got is not None
    solved, miss = got
    assert solved == pytest.approx([3, 15, 0.3, 3.75])
    assert miss < 1e-9
    assert (
        cost.solve([[Fraction(1), Fraction(1)], [Fraction(2), Fraction(2)]], [Fraction(1)] * 2)
        is None
    )


def test_resample_gaps_statistics():
    gaps = _script("resample_gaps")
    gaps.self_check()  # the script's own pinned cases (icc, MDE, sign test, bootstrap)
    assert gaps.holm([0.01, 0.04, 0.03]) == [0.03, 0.06, 0.06]
