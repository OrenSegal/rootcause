"""Other harnesses' result files, read as `rootcause diff` runs.

- Inspect AI: a `.eval` or `.json` log.
- Harbor (the Terminal-Bench 2 harness): a job directory, one `result.json` per trial.
- Every Eval Ever: a `*_samples.jsonl` file.

One rule for all: never guess. An unfinished log, a choice between several scores and a
fraction with no pass mark are errors that say what to pass, because each would otherwise
become a pass rate that looks fine. A sample the harness could not run is an error row,
which counts toward cost and not toward the pass rate.
"""

import json
import math
import zipfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from rootcause.application.diff import RunRecord

# Inspect's grades and the words its own value_to_float accepts.
WORDS = {"c": 1.0, "i": 0.0, "p": 0.5, "n": 0.0, "yes": 1.0, "true": 1.0, "no": 0.0, "false": 0.0}


def _number(value: Any, where: str) -> float:
    if isinstance(value, str):
        value = WORDS.get(value.lower(), value)
    try:
        return float(value)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{where}: {value!r} is not a pass, a fail or a number") from e


def _passed(value: float, pass_at: float | None, where: str) -> bool:
    if pass_at is not None:
        return value >= pass_at
    if value not in (0.0, 1.0):
        raise ValueError(f"{where}: the score is {value:g}, not 0 or 1. Pass --pass-at.")
    return value == 1.0


def _pick(scores: Mapping[str, Any], name: str | None, where: str) -> Any:
    if name is None:
        if len(scores) == 1:
            return next(iter(scores.values()))
        raise ValueError(f"{where} has several scores: add :NAME, one of {', '.join(scores)}")
    if name not in scores:
        raise ValueError(f"{where} has no score {name!r}; it has {', '.join(scores)}")
    return scores[name]


def _total(costs: Iterable[float | None]) -> float | None:
    """None when any part is unpriced: a partial sum would read as a cheap run."""
    known = list(costs)
    priced = [c for c in known if c is not None]
    return sum(priced) if known and len(priced) == len(known) else None


def _inspect_log(path: Path) -> dict[str, Any]:
    if path.suffix != ".eval":
        return json.loads(path.read_text())
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "header.json" not in names:
            raise ValueError(f"{path}: the log has no header, so the eval did not finish")
        log = json.loads(z.read("header.json"))
        # Inspect may write NaN, which Python's reader accepts.
        log["samples"] = [json.loads(z.read(n)) for n in names if n.startswith("samples/")]
    return log


def _inspect(path: Path, name: str | None, pass_at: float | None) -> list[RunRecord]:
    log = _inspect_log(path)
    if log.get("status") != "success" or log.get("invalidated"):
        state = "invalidated" if log.get("invalidated") else log.get("status")
        raise ValueError(f"{path}: the eval is {state}, so its samples are not a full result")
    if not log.get("samples"):
        raise ValueError(f"{path}: the log holds no samples (was it run with log_samples off?)")
    out = []
    for s in log["samples"]:
        case = str(s["id"])
        where = f"{path}: sample {case}"
        cost = _total(u.get("total_cost") for u in (s.get("model_usage") or {}).values())
        if s.get("error"):
            out.append(RunRecord(case=case, passed=False, cost=cost, error=True))
            continue
        if not s.get("scores"):
            raise ValueError(f"{where} has no score")
        value = _number(_pick(s["scores"], name, where)["value"], where)
        unscored = math.isnan(value)
        out.append(
            RunRecord(
                case=case,
                passed=not unscored and _passed(value, pass_at, where),
                cost=cost,
                error=unscored,
            )
        )
    return out


def _harbor(path: Path, name: str | None, pass_at: float | None) -> list[RunRecord]:
    out = []
    trials = sorted(p.parent for p in path.glob("*/config.json"))
    if unfinished := [t.name for t in trials if not (t / "result.json").is_file()]:
        raise ValueError(f"{path}: {len(unfinished)} unfinished trials, first {unfinished[0]}")
    for trial in trials:
        r = json.loads((trial / "result.json").read_text())
        if "task_name" not in r:
            raise ValueError(f"{path}: {trial.name} is not a trial. Pass one job's directory.")
        agents = [r.get("agent_result")] + [
            s.get("agent_result") for s in r.get("step_results") or []
        ]
        cost = _total(a.get("cost_usd") for a in agents if a)
        rewards = (r.get("verifier_result") or {}).get("rewards")
        # Harbor says whether an exception leaves the reward standing; older files do not.
        valid = bool(rewards) and r.get("reward_valid", True)
        passed = False
        if valid:
            where = f"{path}: trial {trial.name}"
            passed = _passed(_number(_pick(rewards, name, where), where), pass_at, where)
        out.append(RunRecord(case=r["task_name"], passed=passed, cost=cost, error=not valid))
    return out


def _every_eval_ever(
    path: Path, rows: list[dict[str, Any]], name: str | None, pass_at: float | None
) -> list[RunRecord]:
    if len(models := sorted({r["model_id"] for r in rows})) > 1:
        raise ValueError(f"{path} holds several models: {', '.join(models)}. Split it first.")
    names = dict.fromkeys(r["evaluation_name"] for r in rows)
    chosen = _pick({n: n for n in names}, name, str(path))
    return [
        RunRecord(
            case=r["sample_id"],
            # The file states its own verdict; a pass mark overrides it.
            passed=r["evaluation"]["is_correct"]
            if pass_at is None
            else r["evaluation"]["score"] >= pass_at,
        )
        for r in rows
        if r["evaluation_name"] == chosen
    ]


def read_eval_log(
    path: Path, name: str | None = None, pass_at: float | None = None
) -> list[RunRecord]:
    """The runs in `path`, in whichever format it is, rootcause's own JSONL included.
    `name` picks a scorer, a reward or an evaluation when the file has several."""
    try:
        if path.is_dir():
            if found := _harbor(path, name, pass_at):
                return found
            raise ValueError(f"{path}: not a Harbor job directory, and not SWEEP_DIR:CONFIG")
        if path.suffix in (".eval", ".json"):
            return _inspect(path, name, pass_at)
        lines = [line for line in path.read_text().splitlines() if line.strip()]
        if lines and "evaluation" in (first := json.loads(lines[0])) and "sample_id" in first:
            return _every_eval_ever(path, [json.loads(x) for x in lines], name, pass_at)
    except (KeyError, TypeError, AttributeError, zipfile.BadZipFile) as e:
        raise ValueError(f"{path}: not a format this reads ({type(e).__name__}: {e})") from e
    if name is not None or pass_at is not None:
        raise ValueError(f"{path}: a rootcause JSONL file has one score, already pass or fail")
    return [RunRecord.model_validate_json(line) for line in lines]
