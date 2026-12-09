"""A person approves or denies a rollback at the terminal."""

import pytest

from rootcause.application.approval import PromptApproval


@pytest.mark.parametrize(
    ("reply", "approved"), [("y", True), (" YES ", True), ("", False), ("n", False), ("ok", False)]
)
async def test_only_a_clear_yes_approves(reply: str, approved: bool):
    asked: list[str] = []
    person = PromptApproval(lambda prompt: asked.append(prompt) or reply)
    decision = await person.decide("rollback_deploy", {"deploy_id": "d-1", "reason": "\x1b[2J"})
    assert (decision.approved, decision.by) == (approved, "human:terminal")
    assert "d-1" in asked[0] and "\x1b" not in asked[0]


async def test_a_closed_input_denies():
    def closed(prompt: str) -> str:
        raise EOFError

    assert not (await PromptApproval(closed).decide("rollback_deploy", {})).approved
