"""Reads and writes scenario directories. `write_case` is the inverse of
`load_case`, and the only place the on-disk format is written."""

import gzip
import json
import textwrap
from pathlib import Path

import yaml
from pydantic import BaseModel, TypeAdapter

from rootcause.application.brief_loop import BriefLoopSpec
from rootcause.application.sweep import SweepSpec
from rootcause.domain.scenario import Case, Scenario
from rootcause.domain.store import TelemetryStore
from rootcause.domain.telemetry import Deploy, FileDiff, LogLine, MetricSeries, PastRun, Span

SCENARIO_FILE = "scenario.yaml"
LOGS, METRICS, TRACES, DEPLOYS = "logs.jsonl", "metrics.json", "traces.json", "deploys.json"
# Present only for a run recorded with its context (adapters/github_actions.py).
DIFFS, HISTORY = "diffs.json", "history.json"

_metrics = TypeAdapter(list[MetricSeries])
_spans = TypeAdapter(list[Span])
_deploys = TypeAdapter(list[Deploy])
_diffs = TypeAdapter(list[FileDiff])
_history = TypeAdapter(list[PastRun])


def load_scenario(path: Path) -> Scenario:
    return Scenario.model_validate(yaml.safe_load((path / SCENARIO_FILE).read_text()))


def _read_logs(path: Path) -> str:
    """`logs.jsonl`, or `logs.jsonl.gz` when the plain file is absent. Recorded CI logs
    run to tens of megabytes, so a committed benchmark stores them compressed."""
    plain = path / LOGS
    if plain.exists():
        return plain.read_text()
    return gzip.decompress((path / f"{LOGS}.gz").read_bytes()).decode()


def load_case(path: Path) -> Case:
    logs = [
        LogLine.model_validate_json(line) for line in _read_logs(path).splitlines() if line.strip()
    ]
    store = TelemetryStore(
        logs=logs,
        metrics=_metrics.validate_json((path / METRICS).read_bytes()),
        spans=_spans.validate_json((path / TRACES).read_bytes()),
        deploys=_deploys.validate_json((path / DEPLOYS).read_bytes()),
        diffs=_diffs.validate_json(p.read_bytes()) if (p := path / DIFFS).exists() else None,
        history=_history.validate_json(p.read_bytes()) if (p := path / HISTORY).exists() else None,
    )
    return Case(scenario=load_scenario(path), store=store)


def discover(root: Path) -> list[Path]:
    return sorted(p.parent for p in root.glob(f"*/{SCENARIO_FILE}"))


def _dump(models: list[BaseModel]) -> str:
    return json.dumps([m.model_dump(mode="json") for m in models], indent=2) + "\n"


def write_case(case: Case, out: Path, *, scenario_file: bool = True, note: str = "") -> Path:
    """Deterministic output, so committed fixtures can be checked for drift. `note` goes
    in as a comment above the scenario, the way recorded scenarios carry their reasoning."""
    out.mkdir(parents=True, exist_ok=True)
    if scenario_file:
        scenario = case.scenario.model_dump(mode="json", exclude_defaults=True)
        header = "".join(f"# {line}\n" for line in textwrap.wrap(note, 86))
        (out / SCENARIO_FILE).write_text(
            header + yaml.safe_dump(scenario, sort_keys=False, width=88)
        )
    store = case.store
    (out / LOGS).write_text("".join(log.model_dump_json() + "\n" for log in store.logs))
    (out / METRICS).write_text(_dump(list(store.metrics)))
    (out / TRACES).write_text(_dump(list(store.spans)))
    (out / DEPLOYS).write_text(_dump(list(store.deploys)))
    if store.diffs is not None:
        (out / DIFFS).write_text(_dump(list(store.diffs)))
    if store.history is not None:
        (out / HISTORY).write_text(_dump(list(store.history)))
    return out


def deploy_ids(path: Path) -> set[str]:
    """A scenario's deploys without its logs, which can be large."""
    return {d.id for d in _deploys.validate_json((path / DEPLOYS).read_text())}


def load_sweep_spec(path: Path) -> SweepSpec:
    return SweepSpec.model_validate(yaml.safe_load(path.read_text()))


def load_brief_loop(path: Path) -> BriefLoopSpec:
    return BriefLoopSpec.model_validate(yaml.safe_load(path.read_text()))
