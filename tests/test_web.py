"""The paste-a-run page: address parsing, limits, escaping, and the model behind the rules."""

import json
import os
import subprocess

import pytest
from conftest import SCENARIOS, Scripted, call
from starlette.testclient import TestClient

from rootcause.adapters import github_actions
from rootcause.adapters.aws import DynamoQuota, MemoryQuota, load_secrets
from rootcause.adapters.github_actions import GhCli, RawRun
from rootcause.composition import TriageRefused, WebSettings, web_fetch, web_verdict
from rootcause.interfaces import web

RAW = SCENARIOS / "023-sous-readme-table" / "raw"
URL = "https://github.com/o/r/actions/runs/42"


def settings(**env: str) -> WebSettings:
    return WebSettings(env, MemoryQuota())


class FakeGh(GhCli):
    def __init__(self, *, private: str = "false\n", conclusion: str = "failure") -> None:
        self.private, self.conclusion, self.fetched = private, conclusion, 0
        super().__init__(runner=lambda args: self.private)

    def fetch(self, repo, run_id, *, base_sha=None, attempt=None, patches=False) -> RawRun:
        self.fetched += 1
        raw = RawRun.load(RAW)
        raw.run["conclusion"] = self.conclusion
        return raw


@pytest.mark.parametrize(
    "text",
    [URL, URL + "/job/7?pr=1", "github.com/o/r/actions/runs/42/attempts/2", f"  {URL}\n"],
)
def test_run_addresses_are_read(text: str):
    assert web.parse_run_url(text) == ("o/r", 42)


@pytest.mark.parametrize(
    "text",
    [
        "https://evil.example/o/r/actions/runs/42",
        "https://github.com.evil.example/o/r/actions/runs/42",
        "https://github.com/o/../actions/runs/42",
        "https://github.com/-flag/r/actions/runs/42",
        "https://github.com/o/r/actions/runs/42abc",
        "https://github.com/o/r/pull/42",
        "",
    ],
)
def test_anything_else_is_refused(text: str):
    assert web.parse_run_url(text) is None


def test_a_private_repository_is_never_fetched():
    gh = FakeGh(private="true\n")
    with pytest.raises(TriageRefused, match="public"):
        web_fetch("o/r", 42, gh=gh)
    assert gh.fetched == 0


def test_a_green_run_is_refused():
    with pytest.raises(TriageRefused, match="did not fail"):
        web_fetch("o/r", 42, gh=FakeGh(conclusion="success"))


def test_the_recorded_examples_answer_offline(rules_answer):
    client = TestClient(web.web_app(settings()))
    assert "did not cause" in client.get("/example/beets").text
    assert "caused this failure" in client.get("/example/dask").text
    assert client.get("/example/nope").status_code == 404
    assert client.get("/healthz").text == "ok"


def test_one_example_holds_a_rule_back_and_one_answers_from_a_recorded_run(monkeypatch):
    from rootcause.application.triage import STATES

    for rule in STATES:  # as set on 2026-12-09, so a later flip of one rule fails nothing here
        monkeypatch.setitem(STATES, rule, "abstains")
    client = TestClient(web.web_app(settings()))
    held = client.get("/example/beets").text
    assert "No verdict." in held and "fired but is set to abstain" in held
    answered = client.get("/example/dask").text
    assert "caused this failure" in answered and "fired but is set to abstain" in answered
    assert "a recorded run from the benchmark sweep (no model called)" in answered


def test_the_visitor_input_is_escaped():
    client = TestClient(web.web_app(settings()))
    page = client.post("/triage", data={"run": '"><script>alert(1)</script>'})
    assert page.status_code == 400 and "<script>" not in page.text
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert client.post("/triage", data={"run": "x" * 5_000}).status_code == 413


def test_log_and_commit_text_is_escaped():
    verdict = web.WebVerdict(
        repo="o/r", what_failed="<img>", truth_class="change", commit='"><b>',
        summary="<i>", lines=["<script>"], by="free rules",
    )  # fmt: skip
    out = web.render(verdict)
    assert not any(tag in out for tag in ("<img>", "<b>", "<i>", "<script>"))


def test_one_address_is_limited_per_hour(monkeypatch: pytest.MonkeyPatch):
    gh = FakeGh()
    monkeypatch.setattr(web, "web_fetch", lambda repo, run: web_fetch(repo, run, gh=gh))
    client = TestClient(web.web_app(settings(ROOTCAUSE_PER_IP_HOUR="2")))
    codes = [client.post("/triage", data={"run": URL}).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and gh.fetched == 2


async def test_the_model_runs_only_inside_its_daily_quota():
    class Boom:
        name = "boom"

        async def complete(self, **kwargs):
            raise AssertionError("the quota is zero: no model call")

    case = web_fetch("o/r", 42, gh=FakeGh())
    case.store.logs.clear()  # no log lines: the rules abstain
    verdict = await web_verdict(
        case, repo="o/r", settings=settings(ROOTCAUSE_MODEL_PER_DAY="0"),
        allow_model=True, model=Boom(),
    )  # fmt: skip
    assert verdict.truth_class is None and "daily limit" in (verdict.note or "")
    assert verdict.cost_usd == 0


class Full(Exception):
    pass


class FakeDynamo:
    class exceptions:
        ConditionalCheckFailedException = Full

    def __init__(self) -> None:
        self.uses: dict[str, int] = {}

    def update_item(self, **call):
        key = call["Key"]["key"]["S"]
        if self.uses.get(key, 0) >= int(call["ExpressionAttributeValues"][":limit"]["N"]):
            raise Full
        self.uses[key] = self.uses.get(key, 0) + 1


def test_the_dynamo_counter_stops_at_its_limit():
    quota = DynamoQuota("t", client=FakeDynamo())
    assert [quota.take("k", 2) for _ in range(3)] == [True, True, False]
    assert quota.take("other", 0) is False


def test_a_missing_secret_leaves_the_feature_off(monkeypatch: pytest.MonkeyPatch):
    class Missing(Exception):
        pass

    class Ssm:
        class exceptions:
            ParameterNotFound = Missing

        def get_parameter(self, Name, WithDecryption):
            if Name == "/gone":
                raise Missing
            return {"Parameter": {"Value": "v"}}

    monkeypatch.delenv("A", raising=False)
    monkeypatch.delenv("B", raising=False)
    monkeypatch.setenv("A_PARAM", "/here")
    monkeypatch.setenv("B_PARAM", "/gone")
    load_secrets(("A", "B"), client=Ssm())
    assert os.environ.pop("A") == "v" and "B" not in os.environ


async def test_a_model_answer_names_the_commit_and_its_cost():
    case = web_fetch("o/r", 42, gh=FakeGh())
    case.store.logs.clear()  # the rules abstain, so the model is asked
    commit = case.store.deploys[0].id
    answer = {
        "category": "bad_code_deploy", "service": "r", "summary": "the commit broke it",
        "evidence": [commit], "recommended_action": "revert", "confidence": 0.8,
    }  # fmt: skip
    model = Scripted(
        [
            {"content": [call("list_deploys", {}, "t1")]},
            {"content": [call("submit_diagnosis", answer, "t2")]},
        ],
        model="claude-haiku-5-5",
    )
    verdict = await web_verdict(
        case, repo="o/r", settings=settings(), allow_model=True, model=model
    )
    assert (verdict.truth_class, verdict.commit) == ("change", commit)
    assert verdict.by == "claude-haiku-5-5" and 0 < verdict.cost_usd < 0.05


def _bad_fetch(monkeypatch: pytest.MonkeyPatch):
    def refuse(repo: str, run: int):
        raise TriageRefused("GitHub did not return that run. Check the address.")

    monkeypatch.setattr(web, "web_fetch", refuse)


def test_refused_fetches_do_not_spend_the_shared_daily_quota(monkeypatch: pytest.MonkeyPatch):
    _bad_fetch(monkeypatch)
    s = settings(ROOTCAUSE_PER_IP_HOUR="50", ROOTCAUSE_PER_DAY="2")
    client = TestClient(web.web_app(s))
    codes = [client.post("/triage", data={"run": URL}).status_code for _ in range(5)]
    assert codes == [422] * 5
    assert isinstance(s.quota, MemoryQuota)
    assert not any(k.startswith("all:") for k in s.quota.counts)


def test_a_refused_fetch_still_counts_against_the_callers_hourly_limit(
    monkeypatch: pytest.MonkeyPatch,
):
    _bad_fetch(monkeypatch)
    client = TestClient(web.web_app(settings(ROOTCAUSE_PER_IP_HOUR="2")))
    codes = [client.post("/triage", data={"run": URL}).status_code for _ in range(3)]
    assert codes == [422, 422, 429]


def _spoofed_codes(s: WebSettings, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    gh = FakeGh()
    monkeypatch.setattr(web, "web_fetch", lambda repo, run: web_fetch(repo, run, gh=gh))
    client = TestClient(web.web_app(s))
    out = []
    for i in range(3):
        header = json.dumps({"http": {"sourceIp": f"9.9.9.{i}"}})
        out.append(
            client.post(
                "/triage", data={"run": URL}, headers={"x-amzn-request-context": header}
            ).status_code
        )
    return out


def test_the_request_context_header_is_ignored_off_lambda(monkeypatch: pytest.MonkeyPatch):
    s = settings(ROOTCAUSE_PER_IP_HOUR="1", ROOTCAUSE_PER_DAY="50")
    assert _spoofed_codes(s, monkeypatch) == [200, 429, 429]


def test_the_request_context_header_is_trusted_when_the_flag_says_so(
    monkeypatch: pytest.MonkeyPatch,
):
    s = settings(
        ROOTCAUSE_PER_IP_HOUR="1", ROOTCAUSE_PER_DAY="50", ROOTCAUSE_TRUST_REQUEST_CONTEXT="1"
    )
    assert _spoofed_codes(s, monkeypatch) == [200, 200, 200]


def test_a_hung_gh_is_refused_not_awaited():
    def hung(args: list[str]) -> str:
        raise subprocess.TimeoutExpired(["gh"], 30)

    with pytest.raises(TriageRefused, match="could not be read"):
        web_fetch("o/r", 42, gh=GhCli(runner=hung))


def test_gh_runs_with_a_timeout(monkeypatch: pytest.MonkeyPatch):
    seen: dict = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, stdout="x")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert github_actions._gh(["api", "x"]) == "x"
    assert seen["timeout"] and seen["timeout"] > 0


def test_the_dynamo_counter_bounds_and_hour_rollover():
    quota = DynamoQuota("t", client=FakeDynamo())
    assert quota.take("ip:a:2026121709", 0) is False
    assert quota.take("ip:a:2026121709", 1) is True
    assert quota.take("ip:a:2026121709", 1) is False
    assert quota.take("ip:a:2026121710", 1) is True  # next hour, fresh key
    mem = MemoryQuota()
    assert mem.take("k", 0) is False and mem.counts == {}


def test_the_lambda_runtime_trusts_the_adapter_header_by_default(monkeypatch: pytest.MonkeyPatch):
    s = settings(AWS_LAMBDA_FUNCTION_NAME="f", ROOTCAUSE_PER_IP_HOUR="1", ROOTCAUSE_PER_DAY="50")
    assert _spoofed_codes(s, monkeypatch) == [200, 200, 200]


def test_telemetry_http_binds_loopback_unless_told_otherwise(monkeypatch: pytest.MonkeyPatch):
    import uvicorn
    from typer.testing import CliRunner

    from rootcause.interfaces.cli import app

    seen: list[str] = []
    monkeypatch.setattr(uvicorn, "run", lambda _app, host, port: seen.append(host))
    runner = CliRunner()
    runner.invoke(app, ["telemetry-http", "--scenarios", str(SCENARIOS)])
    runner.invoke(app, ["telemetry-http", "--scenarios", str(SCENARIOS), "--host", "0.0.0.0"])
    assert seen == ["127.0.0.1", "0.0.0.0"]
