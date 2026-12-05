"""The fine-tuning path: the prompt and answer format, the OpenAI-compatible engine against
a fake server, and the dataset builder's leakage check and dedupe. No model, no network."""

import importlib.util
import json
import shutil
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from conftest import SCENARIOS

from rootcause.adapters.fixtures import discover, load_case
from rootcause.adapters.openai_compat import OpenAICompatEngine
from rootcause.application.ci_prompt import SYSTEM, parse, render, target, to_diagnosis
from rootcause.composition import (
    EffortLevel,
    ProviderName,
    investigate,
    open_events,
    provider_factory,
)
from rootcause.domain.answers import Outcome
from rootcause.domain.scenario import Case

ROOT = SCENARIOS.parent
BENCH = ROOT / "benchmarks" / "ci"
DEV = discover(BENCH / "dev")
TEST = discover(BENCH / "test")


@cache
def _case(path: Path) -> Case:
    return load_case(path)


@cache
def _script():
    path = ROOT / "scripts" / "ft_build_dataset.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _engine(reply: str | Exception, seen: list[dict[str, Any]] | None = None) -> OpenAICompatEngine:
    def transport(url: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        if seen is not None:
            seen.append({"url": url, "body": body, "headers": headers})
        if isinstance(reply, Exception):
            raise reply
        return {"choices": [{"message": {"content": reply}}]}

    return OpenAICompatEngine("m", base_url="http://x/v1", api_key="", transport=transport)


async def _run(case: Case, reply: str | Exception):
    return await investigate(case, _engine(reply), events=open_events(), budget_usd=0.0)


# The format can reach every right answer, so a low score is the model's, not the format's.
@pytest.mark.parametrize("path", DEV + TEST, ids=lambda p: p.name)
async def test_the_target_answer_passes_the_grader_on_every_benchmark_case(path):
    case = _case(path)
    run = await _run(case, target(case))
    assert run.result.outcome is Outcome.ANSWERED
    assert run.grade.passed, path.name
    assert run.result.cost_usd == 0.0


def test_the_prompt_does_not_depend_on_the_truth():
    case = _case(DEV[0])
    blind = Case(scenario=case.scenario.model_copy(update={"truth": None}), store=case.store)
    assert render(blind) == render(case)


async def test_the_other_class_fails():
    change = next(_case(p) for p in DEV if json.loads(target(_case(p)))["class"] == "change")
    run = await _run(change, '{"class": "not_change", "commit": null}')
    assert run.result.outcome is Outcome.ANSWERED and not run.grade.passed


async def test_a_wrong_commit_fails_and_an_unlisted_one_is_no_answer():
    case = next(
        _case(p) for p in DEV
        if json.loads(target(_case(p)))["class"] == "change" and len(_case(p).store.deploys) > 1
    )  # fmt: skip
    guilty = json.loads(target(case))["commit"]
    other = next(d.id for d in case.store.deploys if d.id != guilty)
    wrong = await _run(case, json.dumps({"class": "change", "commit": other}))
    assert wrong.result.outcome is Outcome.ANSWERED and not wrong.grade.passed
    unlisted = await _run(case, '{"class": "change", "commit": "deadbeef00"}')
    assert unlisted.result.outcome is Outcome.NO_ANSWER and not unlisted.grade.passed


def test_a_unique_prefix_of_a_listed_commit_counts():
    case = next(_case(p) for p in DEV if json.loads(target(_case(p)))["class"] == "change")
    guilty = json.loads(target(case))["commit"]
    d = to_diagnosis(case, "change", guilty[:7])
    assert d is not None and d.evidence == [guilty]
    assert to_diagnosis(case, "change", guilty[:3]) is None  # too short to trust


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"class": "change", "commit": "abc1234"}', ("change", "abc1234")),
        ('```json\n{"class": "not_change", "commit": null}\n```', ("not_change", None)),
        ('Sure. {"oops": 1} then {"class": "not_change"}', ("not_change", None)),
        ('{"class": "maybe", "commit": null}', None),
        ("no json here", None),
        ("{not json}", None),
    ],
)
def test_parse(reply, expected):
    assert parse(reply) == expected


async def test_a_server_error_is_a_harness_error_not_a_wrong_answer():
    run = await _run(_case(DEV[0]), ConnectionRefusedError("refused"))
    assert run.result.outcome is Outcome.ERROR
    assert "ConnectionRefusedError" in run.result.note


async def test_the_request_is_greedy_single_shot_and_sends_the_rendered_prompt():
    case = _case(DEV[0])
    seen: list[dict[str, Any]] = []
    engine = _engine(target(case), seen)
    engine.api_key = "k"
    await engine.investigate(case, events=open_events())
    (call,) = seen
    assert call["url"] == "http://x/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer k"
    body = call["body"]
    assert body["model"] == "m" and body["temperature"] == 0
    assert body["messages"] == [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": render(case)},
    ]


def test_the_provider_is_wired():
    engine = provider_factory(ProviderName.OPENAI_COMPAT, "qwen-ft", EffortLevel.HIGH)()
    assert isinstance(engine, OpenAICompatEngine) and engine.name == "openai-compat:qwen-ft"


# --- dataset builder -------------------------------------------------------------------


def _mined(tmp: Path, source: Path, name: str, repo: str | None) -> Path:
    out = tmp / name
    shutil.copytree(source, out)
    if repo is not None:
        (out / "raw").mkdir()
        (out / "raw" / "run.json").write_text(json.dumps({"repository": repo}))
    return out


def test_leakage_check_refuses_benchmark_repositories_and_runs(tmp_path):
    ft = _script()
    src = DEV[0]
    ok = _mined(tmp_path / "a", src, "ci-fresh-1", "someone/fresh-repo")
    ft.check_leakage([ok])

    test_repo = sorted(ft.benchmark_index()[0])[-1]
    cases = [
        _mined(tmp_path / "b", src, "ci-x-1", test_repo.upper()),  # case-insensitive
        _mined(tmp_path / "c", src, src.name, "someone/fresh-repo"),  # a benchmark run id
        _mined(tmp_path / "d", src, "ci-x-2", None),  # repository unknown
    ]
    for bad in cases:
        with pytest.raises(ft.LeakageError):
            ft.check_leakage([ok, bad])


def test_the_test_split_is_refused_as_input(tmp_path):
    ft = _script()
    with pytest.raises(ft.LeakageError):
        ft.main([str(BENCH / "test"), "--out", str(tmp_path)])


def test_dedupe_keeps_the_first_copy(tmp_path):
    ft = _script()
    a = _mined(tmp_path, DEV[0], "ci-fresh-100", "someone/fresh")
    same_run = _mined(tmp_path / "x", DEV[1], "ci-other-100", "someone/fresh")
    same_text = _mined(tmp_path, DEV[0], "ci-fresh-200", "someone/fresh")
    rows, counts = ft.build([a, same_run, same_text], with_repo=True)
    assert [r["id"] for r in rows] == [_case(DEV[0]).scenario.id]
    assert counts == {"kept": 1, "duplicate run": 1, "duplicate prompt": 1}


def test_main_writes_train_and_dev_validation_only(tmp_path):
    ft = _script()
    mined = tmp_path / "mined"
    _mined(mined, DEV[0], "ci-fresh-1", "someone/fresh")
    assert ft.main([str(mined), "--out", str(tmp_path / "data")]) == 0
    train = (tmp_path / "data" / "train.jsonl").read_text().splitlines()
    val = (tmp_path / "data" / "val.jsonl").read_text().splitlines()
    assert len(train) == 1 and len(val) == len(DEV)
    row = json.loads(train[0])
    assert [m["role"] for m in row["messages"]] == ["system", "user", "assistant"]
    test_ids = {p.name for p in TEST}
    assert not test_ids & {json.loads(v)["id"] for v in val}


def test_reasoning_blocks_are_not_parsed_as_the_answer() -> None:
    from rootcause.adapters.openai_compat import strip_reasoning

    reply = '<think>maybe {"class": "change", "commit": "abc"}</think>{"class": "not_change"}'
    assert strip_reasoning(reply) == '{"class": "not_change"}'
    assert strip_reasoning("<think>cut off before the end") == ""


def test_rate_limits_are_retried_with_retry_after(monkeypatch: Any) -> None:
    import io
    import urllib.error

    from rootcause.adapters import openai_compat

    calls: list[int] = []
    waits: list[float] = []

    class Resp(io.BytesIO):
        def __enter__(self) -> Resp:
            return self

        def __exit__(self, *a: object) -> None:
            pass

    def urlopen(req: Any, timeout: float) -> Resp:
        calls.append(1)
        if len(calls) < 3:
            raise urllib.error.HTTPError("u", 429, "slow down", {"retry-after": "1.5"}, None)  # type: ignore[arg-type]
        return Resp(b'{"ok": true}')

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", urlopen)
    assert openai_compat.http_post("http://x", {}, {}, sleep=waits.append) == {"ok": True}
    assert waits == [1.5, 1.5]


def test_client_errors_are_not_retried(monkeypatch: Any) -> None:
    import urllib.error

    import pytest

    from rootcause.adapters import openai_compat

    def urlopen(req: Any, timeout: float) -> None:
        raise urllib.error.HTTPError("u", 401, "no key", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(openai_compat.urllib.request, "urlopen", urlopen)
    with pytest.raises(urllib.error.HTTPError):
        openai_compat.http_post("http://x", {}, {}, sleep=lambda s: None)


def test_max_tokens_comes_from_the_environment(monkeypatch: Any) -> None:
    from rootcause.adapters.openai_compat import MAX_TOKENS_ENV

    monkeypatch.setenv(MAX_TOKENS_ENV, "1024")
    assert OpenAICompatEngine("m", base_url="http://x/v1").max_tokens == 1024
    monkeypatch.delenv(MAX_TOKENS_ENV)
    assert OpenAICompatEngine("m", base_url="http://x/v1").max_tokens == 64
