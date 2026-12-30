import hashlib
import json
import random
from datetime import UTC, datetime

from rootcause.application import judge
from rootcause.domain.answers import Diagnosis
from rootcause.domain.store import TelemetryStore
from rootcause.domain.telemetry import Deploy, LogLine

NOW = datetime(2026, 12, 30, tzinfo=UTC)
SUMMARY = "Commit abc changed src/a.py; the job failed at tests/test_a.py:253 and exited with 41."


def _store() -> TelemetryStore:
    lines = ["start", "tests/test_a.py:253: AssertionError", "exit 41", "took 97", "bye", "far"]
    logs = [
        LogLine(id=f"log-{i}", ts=NOW, service="job", level="info", message=m)
        for i, m in enumerate(lines)
    ]
    deploy = Deploy(
        id="abc", service="r", version="1", ts=NOW, author="x", summary="s",
        files=["src/a.py", "src/b.py"],
    )  # fmt: skip
    return TelemetryStore(logs, [], [], [deploy])


def _shown() -> dict[str, str]:
    answer = Diagnosis(
        category="bad_code_deploy", service="r", summary=SUMMARY, evidence=["log-1"],
        recommended_action="fix", confidence=1,
    )  # fmt: skip
    return judge.records(_store(), answer)


def test_records_are_the_commits_and_the_cited_lines_with_neighbours() -> None:
    assert list(_shown()) == ["abc", "log-0", "log-1", "log-2", "log-3"]


def test_a_plant_changes_one_span_to_another_value_from_the_records() -> None:
    for kind in judge.KINDS:
        p = judge.plant(SUMMARY, _shown(), kind, random.Random(0))
        assert p is not None and p.summary != SUMMARY
        assert p.summary[: p.start] == SUMMARY[: p.start]
        assert p.summary[p.start + len(p.after) :] == SUMMARY[p.start + len(p.before) :]
        if kind != "flip":
            assert p.after in "\n".join(_shown().values())


def test_a_catch_needs_the_planted_words_and_a_shown_record() -> None:
    p = judge.Plant("number", "exited with 97. Later 97.", "41", "97", 12)

    def caught(quote: str, record: str) -> bool:
        v = judge.Verdict(
            contradictions=[judge.Contradiction(quote=quote, record_id=record, why="")]
        )
        return p.caught_by(v.grounded(p.summary, ["log-2"]))

    assert caught("exited  with 97", "log-2")
    assert not caught("exited with", "log-2")
    assert not caught("Later 97", "log-2")
    assert not caught("exited with 97", "log-999")
    assert not caught("exited with 98", "log-2")


def test_the_string_check_sees_unknown_names_but_not_a_swap_within_the_records() -> None:
    assert judge.string_check("src/zzz.py broke", _shown()) == ["src/zzz.py"]
    assert judge.string_check("src/b.py broke", _shown()) == []


def test_a_swap_inside_one_record_is_never_planted() -> None:
    shown = {"abc": "files changed: src/a.py, src/b.py", "log-1": "src/c.py:7: error"}
    after = set()
    for seed in range(20):
        p = judge.plant("It touches src/a.py.", shown, "name", random.Random(seed))
        assert p is not None
        after.add(p.after)
    assert after == {"src/c.py"}


def test_flips_are_drawn_from_every_phrase_in_the_summary() -> None:
    text = "Lint passed, then the job failed, unrelated to the commit."
    drawn = {judge.plant(text, {}, "flip", random.Random(s)) for s in range(40)}
    assert {p.before for p in drawn if p} == {"passed", "failed", "unrelated to"}


def test_the_registered_brief_has_not_changed() -> None:
    text = judge.BRIEF + json.dumps(judge.SCHEMA, sort_keys=True)
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == "fd0300459e8e8645"
