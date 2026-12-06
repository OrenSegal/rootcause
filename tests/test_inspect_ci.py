"""The CI benchmark as an Inspect task. The two rule baselines, run through the task and
scored by the existing grader, reproduce the published held-out figures; and a scripted
model exercises the model path end to end. No real model is called anywhere here."""

from pathlib import Path

import pytest

pytest.importorskip("inspect_ai")

from inspect_ai import eval as inspect_eval
from inspect_ai.log import EvalLog
from inspect_ai.model import ModelOutput, ModelUsage, get_model

from rootcause.interfaces.inspect_ci import ci_benchmark

ROOT = Path(__file__).resolve().parent.parent
CI = str(ROOT / "benchmarks" / "ci")


def run(tmp_path: Path, **kwargs) -> EvalLog:
    model = kwargs.pop("model", "mockllm/model")
    task = ci_benchmark(root=CI, **kwargs)
    log = inspect_eval(task, model=model, display="none", log_dir=str(tmp_path))[0]
    assert log.status == "success", log.error
    return log


def counts(log: EvalLog) -> dict[str, tuple[int, int]]:
    """(passes, cases) per truth class, counted from the samples."""
    out = {"change": [0, 0], "not_change": [0, 0]}
    for sample in log.samples or []:
        assert sample.scores
        cell = out[sample.metadata["truth_class"]]
        cell[0] += int(sample.scores["rootcause_grade"].value == 1.0)
        cell[1] += 1
    return {k: (v[0], v[1]) for k, v in out.items()}


def metrics(log: EvalLog) -> dict[str, float]:
    assert log.results
    return {name: m.value for name, m in log.results.scores[0].metrics.items()}


# docs/ci-benchmark.md, Results table, and benchmarks/ci/README.md, Baselines (test split):
# baseline -> (change passes, change cases, not_change passes, not_change cases,
# change accuracy, balanced accuracy, raw accuracy).
PUBLISHED: dict[str, tuple[int, int, int, int, str, str, str]] = {
    "head-commit": (74, 79, 0, 38, "94%", "47%", "63%"),
    "commit-count": (73, 79, 15, 38, "92%", "66%", "75%"),
}


@pytest.mark.parametrize("baseline", sorted(PUBLISHED))
def test_a_rule_baseline_reproduces_the_published_held_out_figures(baseline, tmp_path):
    log = run(tmp_path, split="test", baseline=baseline)
    change, change_n, other, other_n, change_rate, balanced, raw = PUBLISHED[baseline]
    assert counts(log) == {"change": (change, change_n), "not_change": (other, other_n)}
    m = metrics(log)
    assert f"{m['change_accuracy']:.0%}" == change_rate
    assert f"{m['not_change_accuracy']:.0%}" == f"{other / other_n:.0%}"
    assert f"{m['balanced_accuracy']:.0%}" == balanced
    assert f"{m['accuracy']:.0%}" == raw
    # A baseline calls no model.
    assert not log.stats.model_usage


def _submit(category: str, evidence: list[str]) -> ModelOutput:
    return ModelOutput.for_tool_call(
        "mockllm/model",
        "submit_diagnosis",
        {
            "category": category,
            "service": "x",
            "summary": "s",
            "evidence": evidence,
            "recommended_action": "a",
            "confidence": 0.9,
        },
    )


def _scripted(*outputs: ModelOutput):
    # With a usage set, the mock model does not count tokens, which would fetch a
    # tokenizer file from the network.
    for output in outputs:
        output.usage = ModelUsage(input_tokens=0, output_tokens=0, total_tokens=0)
    return get_model("mockllm/model", custom_outputs=list(outputs))


def test_the_model_path_is_graded_by_the_existing_grader(tmp_path):
    """One dev case, a scripted model: it lists the commits, then submits. The same
    answer passes or fails exactly as application.evals.grade says."""
    import csv

    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        row = next(
            r
            for r in csv.DictReader(f)
            if r["split"] == "dev" and r["class"] == "change" and r["commits_under_test"] == "1"
        )
    guilty = row["guilty_commit"]

    def one(model):
        task = ci_benchmark(root=CI, split="dev")
        log = inspect_eval(
            task, model=model, sample_id=row["id"], display="none", log_dir=str(tmp_path)
        )[0]
        assert log.status == "success", log.error
        assert log.samples and len(log.samples) == 1
        scores = log.samples[0].scores
        assert scores
        return scores["rootcause_grade"]

    look = ModelOutput.for_tool_call("mockllm/model", "list_deploys", {})
    right = one(_scripted(look, _submit("bad_code_deploy", [guilty])))
    assert right.value == 1.0 and right.metadata["commit_ok"] and right.metadata["class_ok"]
    assert right.metadata["tools_used"] == ["list_deploys", "submit_diagnosis"]

    wrong_class = one(_scripted(look, _submit("infrastructure", [guilty])))
    assert wrong_class.value == 0.0 and not wrong_class.metadata["class_ok"]

    invented = one(_scripted(look, _submit("bad_code_deploy", [guilty, "log-does-not-exist"])))
    assert invented.value == 0.0 and invented.metadata["invented_evidence"]

    silent = one(_scripted(ModelOutput.from_content("mockllm/model", "It was the commit.")))
    assert silent.value == 0.0 and silent.metadata["outcome"] == "no_answer"


def test_an_unknown_baseline_or_an_empty_root_fails_loudly(tmp_path):
    with pytest.raises(ValueError, match="baseline must be one of"):
        ci_benchmark(root=CI, baseline="grep")  # ty: ignore[invalid-argument-type]
    with pytest.raises(FileNotFoundError, match="no cases under"):
        ci_benchmark(root=str(tmp_path))
