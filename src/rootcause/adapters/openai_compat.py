"""A single-shot CI triage engine over any OpenAI-compatible chat endpoint.

Meant for open models served by vLLM, ollama or llama.cpp: the base model and the same
model with a LoRA adapter are two `--model` names on one server. One request per case,
no tools: the prompt is `application/ci_prompt.render`, the exact text the model was
fine-tuned on. Local inference has no list price, so cost is recorded as 0 and the wall
time is kept instead.

The same engine serves a person's own key on any hosted OpenAI-compatible API
(`rootcause ci-triage --provider openai-compat`). There it also asks for the lines and a
sentence (`EXPLAIN`).
shortcut: cost stays 0 and --budget-usd is not applied for a hosted API; the bound is one
request with a capped prompt and max_tokens. Record usage when a second request is added.

Like the rules engine, it logs the store reads the prompt was built from as tool calls,
so the grader sees a run that looked before it answered.
"""

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from typing import Any

from rootcause.application.agent import RunResult
from rootcause.application.ci_prompt import (
    JSON_OBJECT,
    SYSTEM,
    parse,
    render,
    shown_lines,
    to_diagnosis,
)
from rootcause.application.executor import ToolCall
from rootcause.application.ports import EventLog
from rootcause.application.transcript import OUTCOME, START, TOOL_CALL
from rootcause.application.triage import failed_jobs, root_span
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case

AGENT = "openai-compat"
BASE_URL_ENV = "ROOTCAUSE_OPENAI_BASE_URL"
API_KEY_ENV = "ROOTCAUSE_OPENAI_API_KEY"
MAX_TOKENS_ENV = "ROOTCAUSE_OPENAI_MAX_TOKENS"
DEFAULT_BASE_URL = "http://localhost:8000/v1"
TIMEOUT_S = 120.0
MAX_CITED = 5
MAX_WHY_CHARS = 300

# Added to SYSTEM only for a person's own triage (`explain`). Evals and the fine-tune send
# SYSTEM alone, the text those results were measured on.
EXPLAIN = (
    ' Add two more keys: "lines", up to five ids of the log lines that show the cause, '
    'copied from the square brackets, and "why", one sentence.'
)


def setup_error(model_given: bool) -> str | None:
    """Why a call to someone's hosted API cannot work yet, in words that say what to set."""
    if not os.environ.get(BASE_URL_ENV):
        return (
            f"openai-compat needs {BASE_URL_ENV} (your provider's OpenAI-compatible URL, "
            f"ending in /v1) and {API_KEY_ENV} (your key; leave unset for a local server)."
        )
    if not model_given:
        return "openai-compat needs --model: the model's name as your provider lists it."
    return None


def explained(case: Case, answer: Diagnosis, reply: str) -> Diagnosis:
    """The model's own sentence and the lines it cited, kept only when each id is a line the
    prompt showed. Anything else leaves the answer as `to_diagnosis` built it."""
    for match in JSON_OBJECT.finditer(reply):
        try:
            data = json.loads(match[0])
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or "class" not in data:
            continue
        shown = {x.id for x in shown_lines(case)}
        raw = data.get("lines")
        lines = (
            [i for i in raw if isinstance(i, str) and i in shown] if isinstance(raw, list) else []
        )
        update: dict[str, Any] = {}
        if lines:
            commits = [e for e in answer.evidence if e not in shown]
            update["evidence"] = [*commits, *dict.fromkeys(lines)][: MAX_CITED + len(commits)]
        why = data.get("why")
        if isinstance(why, str) and why.strip():
            update["summary"] = " ".join(why.split())[:MAX_WHY_CHARS]
        return answer.model_copy(update=update)
    return answer


# (url, body, headers) -> parsed JSON response. Swapped for a fake in tests.
Transport = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
THINK = re.compile(r"<think>.*?(</think>|$)", re.DOTALL)


def http_post(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    *,
    attempts: int = 8,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """POST and parse JSON. A rate limit or a server error is retried with backoff, and a
    Retry-After header is obeyed: free hosted tiers return 429 often."""
    for attempt in range(attempts):
        req = urllib.request.Request(
            url, data=json.dumps(body).encode(), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code not in RETRY_STATUS or attempt == attempts - 1:
                raise
            wait = exc.headers.get("retry-after") if exc.headers else None
            try:
                delay = float(wait) if wait else 2.0 * 2**attempt
            except ValueError:
                delay = 2.0 * 2**attempt
            sleep(min(delay, 120.0))
    raise AssertionError("unreachable")


def strip_reasoning(reply: str) -> str:
    """Drop <think> blocks, so a reasoning model's scratch text is not parsed as its answer."""
    return THINK.sub("", reply)


class OpenAICompatEngine:
    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: Transport = http_post,
        max_tokens: int | None = None,
        explain: bool = False,
    ) -> None:
        self.model = model
        self.name = f"{AGENT}:{model}"
        self.base_url = (base_url or os.environ.get(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get(API_KEY_ENV, "")
        self.transport = transport
        self.explain = explain
        # A sentence and a reasoning model's scratch text do not fit in the classifier's 64.
        default = 1024 if explain else 64
        self.max_tokens = max_tokens or int(os.environ.get(MAX_TOKENS_ENV) or default)

    def _request(self, prompt: str) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM + EXPLAIN if self.explain else SYSTEM},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_tokens": self.max_tokens,
        }
        out = self.transport(f"{self.base_url}/chat/completions", body, headers)
        return out["choices"][0]["message"]["content"] or ""

    async def investigate(self, case: Case, *, events: EventLog) -> RunResult[Diagnosis]:
        started = time.perf_counter()
        store = case.store
        run_id = events.start_run(scenario_id=case.scenario.id, agent=AGENT, provider=self.name)
        events.append(run_id, START, {"task": case.scenario.alert.render(), "tools": []})
        calls: list[ToolCall] = []

        def read(name: str, **args: object) -> None:
            calls.append(
                ToolCall(step=1, tool_use_id=f"oai_{uuid.uuid4().hex[:12]}", name=name,
                         args=dict(args), gated=False, attempts=1)
            )  # fmt: skip

        root = root_span(store.spans)
        if root:
            read("get_trace", trace_id=root.trace_id)
        read("list_deploys")
        for job in failed_jobs(store.spans):
            read("query_logs", service=job.service, limit=len(store.logs))

        answer: Diagnosis | None = None
        outcome, note = Outcome.NO_ANSWER, ""
        try:
            reply = await asyncio.to_thread(self._request, render(case))
        except Exception as exc:  # the server, not the model: a harness failure
            outcome, note = Outcome.ERROR, f"{type(exc).__name__}: {exc}"[:300]
        else:
            parsed = parse(strip_reasoning(reply))
            if parsed is not None:
                answer = to_diagnosis(case, *parsed)
                if answer is not None and self.explain:
                    answer = explained(case, answer, strip_reasoning(reply))
            if answer is not None:
                outcome = Outcome.ANSWERED
            else:
                note = f"unusable reply: {reply[:200]!r}"
        result = RunResult[Diagnosis](
            run_id=run_id, agent=AGENT, outcome=outcome, answer=answer, steps=1,
            tool_calls=calls, cost_usd=0.0,
            wall_ms=round((time.perf_counter() - started) * 1000, 1), note=note,
        )  # fmt: skip
        for call in calls:
            events.append(run_id, TOOL_CALL, {"call": call.model_dump(mode="json"), "result": ""})
        events.append(run_id, OUTCOME, result.model_dump(mode="json"))
        return result
