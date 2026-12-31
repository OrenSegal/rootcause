"""Other harnesses' results through `rootcause diff`. The Inspect logs were written by
inspect_ai 0.3.299 with its mock model, the Harbor trials by harbor 0.32.0's own result
models, and the Every Eval Ever rows pass that project's 0.3.0 schema."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rootcause.composition import read_results
from rootcause.interfaces.cli import app

LOGS = Path(__file__).resolve().parent / "fixtures" / "eval_logs"


def runs(source: str, **kw) -> dict[str, list[bool]]:
    out: dict[str, list[bool]] = {}
    for r in read_results(str(LOGS / source), **kw):
        out.setdefault(r.case, []).append(r.passed)
    return out


def test_both_inspect_formats_read_and_epochs_are_repeats_of_one_case():
    assert runs("inspect_a.eval:match") == {
        "add": [True, True], "mul": [False, False], "3": [True, False],
    }  # fmt: skip
    assert runs("inspect_b.json:match") == {
        "add": [True, True], "mul": [True, True], "3": [True, True],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("source", "says"),
    [
        ("inspect_a.eval", "match, includes"),
        ("inspect_a.eval:nope", "no score 'nope'"),
        ("inspect_failed.eval", "the eval is error"),
        ("inspect_partial.json", "--pass-at"),
        ("eee_a_samples.jsonl:nope", "gsm8k"),
        ("missing.json", "not a results file"),
        ("harbor-a/fix-git__3", "not a Harbor job directory"),
    ],
)
def test_what_cannot_be_read_without_guessing_is_refused(source: str, says: str):
    with pytest.raises(ValueError, match=says):
        read_results(str(LOGS / source))


def test_partial_credit_needs_a_pass_mark_and_a_crashed_sample_is_an_error():
    rows = {r.case: r for r in read_results(str(LOGS / "inspect_partial.json"), pass_at=1)}
    assert {c: (r.passed, r.error) for c, r in rows.items()} == {
        "x": (False, False), "y": (False, True), "z": (True, False),
    }  # fmt: skip
    assert runs("inspect_partial.json", pass_at=0.5)["x"] == [True]


def test_harbor_says_which_exceptions_are_the_agents_own_failure():
    rows = read_results(str(LOGS / "harbor-a"))
    got = [(r.case, r.passed, r.error, r.cost) for r in rows]
    assert got == [
        ("fix-git", False, False, 0.01),  # the agent ran out of time: a scored failure
        ("make-doom", False, True, 0.04),  # the environment never started: not scored
        ("regex-log", True, False, 0.02),
        ("regex-log", False, False, 0.03),
    ]


def test_an_unfinished_harbor_job_is_refused(tmp_path: Path):
    job = tmp_path / "job"
    shutil.copytree(LOGS / "harbor-a", job)
    (job / "fix-git__3" / "result.json").unlink()
    with pytest.raises(ValueError, match="1 unfinished"):
        read_results(str(job))


def test_every_eval_ever_uses_the_files_own_verdict(tmp_path: Path):
    assert runs("eee_b_samples.jsonl") == {"0": [True], "1": [True], "2": [False]}
    mixed = tmp_path / "x_samples.jsonl"
    mixed.write_text("".join((LOGS / f"eee_{s}_samples.jsonl").read_text() for s in "ab"))
    with pytest.raises(ValueError, match="several models"):
        read_results(str(mixed))


def test_unpriced_usage_leaves_the_cost_unknown():
    assert {r.cost for r in read_results(str(LOGS / "inspect_b.json") + ":match")} == {None}


def test_a_file_of_another_shape_is_named_not_a_traceback(tmp_path: Path):
    other = tmp_path / "x.json"
    other.write_text(json.dumps([1, 2]))
    with pytest.raises(ValueError, match="not a format this reads"):
        read_results(str(other))


def test_diff_compares_two_harness_logs_from_the_command_line():
    a, b = (f"{LOGS / n}:match" for n in ("inspect_a.eval", "inspect_b.json"))
    out = CliRunner().invoke(app, ["diff", a, b, "--json"])
    assert out.exit_code == 0, out.output
    report = json.loads(out.output)
    assert (report["cases"], report["gap"], report["b_wins"]) == (3, 50.0, 2)
