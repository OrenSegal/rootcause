"""scripts/rule_audit.py's counterfactual ladder policies and its repository bootstrap,
on a synthetic two-case ladder (the full audit takes minutes; this does not run it)."""

import importlib.util
from pathlib import Path

from rootcause.application.ladder import Attempt

path = Path(__file__).resolve().parent.parent / "scripts" / "rule_audit.py"
spec = importlib.util.spec_from_file_location(path.stem, path)
assert spec and spec.loader
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def lad():
    """Case a: the rules answer wrong. Case b: the rules abstain, Haiku answers wrong
    and a lint flags it, Opus is right."""
    ok = Attempt(passed=True, cost=1.0, answered=True)
    return audit.Ladder(
        truth={"a": "change", "b": "not_change"},
        repo={"a": "r1", "b": "r2"},
        rule={"a": "matrix_minority", "b": "abstain"},
        rules={
            "a": Attempt(passed=False, cost=0.0, answered=True),
            "b": Attempt(passed=False, cost=0.0, answered=False),
        },
        cheap={
            ("a", 0): Attempt(passed=True, cost=0.1, answered=True, flags=["disagrees_with_rule"]),
            ("b", 0): Attempt(
                passed=False, cost=0.1, answered=True, flags=["change_without_commit"]
            ),
        },
        strong={("a", 0): ok, ("b", 0): ok},
        keys=[("a", 0), ("b", 0)],
    )


def test_policies():
    x = lad()
    assert audit.current(x, "a", 0) == (False, 0.0)  # a rule answer never escalates
    assert audit.current(x, "b", 0) == (True, 1.1)  # the lint sends b up
    assert audit.rules_abstain_on(lambda _l, c: c == "a")(x, "a", 0) == (True, 0.1)
    assert audit.perfect_rules(x, "a", 0) == (True, 0.0)
    assert audit.cheap_checks_rules(x, "a", 0) == (True, 1.1)
    assert audit.escalate_with(None)(x, "b", 0) == (False, 0.1)
    assert audit.escalate_with(frozenset())(x, "b", 0) == (False, 0.1)  # it did answer


def test_balanced_and_paired():
    x = lad()
    pub = audit.tallies(x, audit.current)
    fixed = audit.tallies(x, audit.perfect_rules)
    assert audit.balanced(list(pub.values())) == 0.5
    assert audit.balanced(list(fixed.values())) == 1.0
    point, lo, hi = audit.paired(fixed, pub, audit.pooled)
    assert point == 0.5 and lo <= point <= hi
