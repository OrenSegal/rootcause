"""A single-shot CI triage engine over any OpenAI-compatible chat endpoint.

Meant for open models served by vLLM, ollama or llama.cpp: the base model and the same
model with a LoRA adapter are two `--model` names on one server. One request per case,
no tools: the prompt is `application/ci_prompt.render`, the exact text the model was
fine-tuned on. Local inference has no list price, so cost is recorded as 0 and the wall
time is kept instead.

Like the rules engine, it logs the store reads the prompt was built from as tool calls,
so the grader sees a run that looked before it answered.
"""

import asyncio
import json
import os
import time
import urllib.request
import uuid
from collections.abc import Callable
from typing import Any

from rootcause.application.agent import RunResult
from rootcause.application.ci_prompt import SYSTEM, parse, render, to_diagnosis
from rootcause.application.executor import ToolCall
from rootcause.application.ports import EventLog
from rootcause.application.transcript import OUTCOME, START, TOOL_CALL
from rootcause.application.triage import failed_jobs, root_span
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case

AGENT = "openai-compat"
BASE_URL_ENV = "ROOTCAUSE_OPENAI_BASE_URL"
API_KEY_ENV = "ROOTCAUSE_OPENAI_API_KEY"
DEFAULT_BASE_URL = "http://localhost:8000/v1"
TIMEOUT_S = 120.0

# (url, body, headers) -> parsed JSON response. Swapped for a fake in tests.
Transport = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


def http_post(url: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return json.loads(resp.read())


class OpenAICompatEngine:
    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: Transport = http_post,
        max_tokens: int = 64,
    ) -> None:
        self.model = model
        self.name = f"{AGENT}:{model}"
        self.base_url = (base_url or os.environ.get(BASE_URL_ENV) or DEFAULT_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else os.environ.get(API_KEY_ENV, "")
        self.transport = transport
        self.max_tokens = max_tokens

    def _request(self, prompt: str) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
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
            parsed = parse(reply)
            if parsed is not None:
                answer = to_diagnosis(case, *parsed)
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
