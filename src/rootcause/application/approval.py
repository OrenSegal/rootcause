"""Human approval for tool calls that change the world.

The gate lives in the agent loop, not the MCP server: the 2026-07-28 MCP
protocol removed server-initiated requests, so a server can no longer stop
mid-call to ask the user. The loop also sees every call before it is sent,
which is the only place a gate can't be bypassed by a misbehaving server.
"""

import asyncio
from collections.abc import Callable
from typing import Any

from rootcause.application.ports import Decision


class StaticApproval:
    """A fixed answer. Evals use this so each scenario's operator is reproducible."""

    def __init__(self, approve: bool) -> None:
        self.approve = approve

    async def decide(self, tool: str, args: dict[str, Any]) -> Decision:
        return Decision(approved=self.approve, by="policy:static")


class PromptApproval:
    """A person decides, one call at a time. Anything but "y" or "yes" is a denial, and so
    is a closed input. The arguments are the model's text, so they are shown escaped."""

    def __init__(self, ask: Callable[[str], str] = input) -> None:
        self.ask = ask

    async def decide(self, tool: str, args: dict[str, Any]) -> Decision:
        try:
            reply = await asyncio.to_thread(self.ask, f"Allow {tool} {args!r}? [y/N] ")
        except EOFError:
            reply = ""
        return Decision(approved=reply.strip().lower() in ("y", "yes"), by="human:terminal")
