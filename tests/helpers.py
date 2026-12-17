"""Fixtures shared by several test modules: scripted multi-agent providers."""

from typing import Any

from conftest import Scripted, call

FINDINGS = {
    "summary": "d-1042 cut DB_POOL_MAX to 5 two minutes before errors.",
    "evidence": ["cfg:d-1042:DB_POOL_MAX"],
    "suspected_service": "checkout",
    "confidence": 0.8,
}
DIAGNOSIS = {
    "category": "config_change",
    "service": "checkout",
    "summary": "Pool cut to 5.",
    "evidence": ["cfg:d-1042:DB_POOL_MAX"],
    "recommended_action": "Restore DB_POOL_MAX=50.",
    "confidence": 0.85,
}


class Router:
    """One provider shared by every agent in the loop; routes by system prompt."""

    name = "router"

    def __init__(self, **by_agent: Scripted) -> None:
        self.by_agent = by_agent

    async def complete(self, *, system, messages, tools):
        text = system[0]["text"]
        for key, provider in self.by_agent.items():
            if text.startswith(f"[{key}]"):
                return await provider.complete(system=system, messages=messages, tools=tools)
        raise AssertionError(f"no script for prompt {text[:40]!r}")


def dispatch(*roles: str, id_: str = "d") -> dict[str, Any]:
    tasks = [{"role": r, "question": f"What do the {r} show?"} for r in roles]
    return call("dispatch_workers", {"tasks": tasks}, id_)
