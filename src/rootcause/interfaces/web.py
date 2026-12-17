"""Paste a failed GitHub Actions run, get a verdict. The public demo, served on Lambda.

Everything shown comes from a log, a commit or a model, so all of it is escaped and the
page runs no script. Visitors choose the repository: only public ones are read.
"""

import asyncio
import hashlib
import html
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse
from starlette.routing import Route

from rootcause.composition import (
    TriageRefused,
    WebSettings,
    WebVerdict,
    load_demo_case,
    web_fetch,
    web_verdict,
)

DEMO = Path(__file__).resolve().parent.parent / "demo"
# One example shows a rule held back and no verdict. The other shows an answer the way the
# demo does: where the rules abstain, the ladder's recorded run from the committed sweep.
EXAMPLES = {
    "dask": ("ci-dask-43458367591", "dask/dask", "a recorded answer: the change broke it"),
    "beets": ("ci-beets-39011669390", "beetbox/beets", "a rule held back, no verdict"),
}
REPLAYED = {"dask"}
RUN_URL = re.compile(
    r"^(?:https://)?github\.com/(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/"
    r"(?P<name>[A-Za-z0-9._-]{1,100})/actions/runs/(?P<run>\d{1,20})(?:[/?#].*)?$"
)
MAX_BODY = 2_000
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}
STYLE = """
:root{color-scheme:light dark}
body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}
h1{font-size:1.5rem}h2{font-size:1.2rem}
form{display:flex;gap:.5rem;flex-wrap:wrap}
input{flex:1;min-width:14rem;padding:.5rem;font:inherit}
button{padding:.5rem 1rem;font:inherit}
pre{white-space:pre-wrap;word-break:break-word;border:1px solid #8886;border-radius:6px;
padding:.75rem;font-size:.8rem}
.muted{opacity:.7;font-size:.9rem}
"""


def parse_run_url(text: str) -> tuple[str, int] | None:
    match = RUN_URL.match(text.strip())
    if match is None or match["name"] in (".", ".."):
        return None
    return f"{match['owner']}/{match['name']}", int(match["run"])


def _page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>rootcause: did the change break the build?</title><style>{STYLE}</style></head><body>
<h1><a href="/">Did the change break the build?</a></h1>
{body}
<p class="muted">Free rules run first and are held back until they prove precise. How often
the answers are right is measured on a benchmark of real CI failures:
<a href="https://github.com/OrenSegal/rootcause">code and results</a>,
<a href="https://orensegal.github.io/rootcause/">live monitor</a>.</p>
</body></html>""",
        status_code=status,
        headers=HEADERS,
    )


def _form(value: str = "") -> str:
    examples = " ".join(
        f'<li><a href="/example/{key}">{repo}</a>: {what}</li>'
        for key, (_, repo, what) in EXAMPLES.items()
    )
    return f"""<p>Paste the address of a failed GitHub Actions run in a public repository.</p>
<form method="post" action="/triage">
<input name="run" aria-label="Failed run address" required value="{html.escape(value)}"
 placeholder="https://github.com/owner/repo/actions/runs/123">
<button>Triage</button></form>
<p>Or open a recorded failure:</p><ul>{examples}</ul>"""


def render(v: WebVerdict) -> str:
    headline = {
        "change": "The change under test caused this failure.",
        "not_change": "The change under test did not cause this failure.",
        None: "No verdict. This one needs a person or a model.",
    }[v.truth_class]
    parts = [f"<h2>{headline}</h2>", f"<p>{html.escape(v.what_failed)}</p>"]
    if v.summary:
        parts.append(f"<p>{html.escape(v.summary)}</p>")
    if v.commit and v.repo:
        commit = html.escape(f"https://github.com/{v.repo}/commit/{v.commit}")
        parts.append(f'<p>Guilty commit: <a href="{commit}">{html.escape(v.commit)}</a></p>')
    if v.lines:
        label = "The log lines behind it" if v.truth_class else "The failing log lines"
        parts.append(f"<p>{label}:</p><pre>{html.escape(chr(10).join(v.lines))}</pre>")
    by = f"{html.escape(v.by)}, ${v.cost_usd:.4f}" if v.cost_usd else html.escape(v.by)
    parts.append(f'<p class="muted">Answered by: {by}. {html.escape(v.note or "")}</p>')
    return "".join(parts)


def _client(request: Request, *, trust_request_context: bool) -> str:
    """The caller's address, hashed: it only keys the rate limit. The Lambda Web Adapter
    sets the request context header itself, replacing anything the caller sent, so it is
    read only when `trust_request_context` says the process is behind the adapter. Anywhere
    else the header is caller-controlled and the socket peer is used."""
    address = request.client.host if request.client else "unknown"
    if not trust_request_context:
        return hashlib.sha256(address.encode()).hexdigest()[:16]
    try:
        context = json.loads(request.headers["x-amzn-request-context"])
        address = str(context["http"]["sourceIp"])
    except KeyError, ValueError, TypeError:
        pass
    return hashlib.sha256(address.encode()).hexdigest()[:16]


def web_app(settings: WebSettings) -> Starlette:
    async def home(request: Request) -> HTMLResponse:
        return _page(_form())

    async def example(request: Request) -> HTMLResponse:
        found = EXAMPLES.get(request.path_params["name"])
        if found is None:
            return _page(_form(), 404)
        case = load_demo_case(DEMO / found[0])
        name = request.path_params["name"]
        recorded = json.loads((DEMO / "recorded.json").read_text())[found[0]]
        verdict = await web_verdict(
            case, repo=found[1], settings=settings, allow_model=False,
            recorded=recorded if name in REPLAYED else None,
        )  # fmt: skip
        return _page(_form() + render(verdict))

    async def triage(request: Request) -> HTMLResponse:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return _page(_form() + "<p>That input is too long.</p>", 413)
        text = parse_qs(body.decode("utf-8", "replace")).get("run", [""])[0]
        parsed = parse_run_url(text)
        if parsed is None:
            return _page(_form(text) + "<p>That is not a GitHub Actions run address.</p>", 400)
        repo, run_id = parsed
        now = datetime.now(UTC)
        client = _client(request, trust_request_context=settings.trust_request_context)
        # The per-address hour limit is charged first, so refused fetches stay bounded per
        # caller. The shared daily cap is charged only after the run was fetched, so bad
        # addresses cannot exhaust the day for everyone else.
        hour_key = f"ip:{client}:{now:%Y%m%d%H}"
        if not settings.quota.take(hour_key, settings.per_ip_hour):
            return _page(_form(text) + "<p>Too many requests. Try again in an hour.</p>", 429)
        try:
            case = await asyncio.to_thread(web_fetch, repo, run_id)
        except TriageRefused as refused:
            return _page(_form(text) + f"<p>{html.escape(str(refused))}</p>", 422)
        if not settings.quota.take(f"all:{now:%Y%m%d}", settings.per_day):
            return _page(_form(text) + "<p>The demo reached today's limit.</p>", 429)
        verdict = await web_verdict(case, repo=repo, settings=settings, allow_model=True)
        return _page(_form(text) + render(verdict))

    async def health(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    return Starlette(
        routes=[
            Route("/", home),
            Route("/example/{name}", example),
            Route("/triage", triage, methods=["POST"]),
            Route("/healthz", health),
        ]
    )
