"""Loads one case of OpenRCA or RCAEval as a `Case`, so any provider can investigate it
and the benchmark's own scoring can grade it (application/rca_benchmarks.py).

Neither benchmark ships deploys, so the store has none. Neither marks a log level, so
the level is read from the message (error, warn, else info); this is ours, not upstream's.
Only a window around the failure is loaded, because one day of telemetry runs to GBs.
Layouts and columns are in docs/external-rca-benchmarks.md, with what is verified.
"""

import csv
import hashlib
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from functools import partial
from pathlib import Path

from rootcause.application.rca_benchmarks import openrca_score, rcaeval_service
from rootcause.domain.scenario import Alert, Case, Category, GroundTruth, Scenario
from rootcause.domain.store import TelemetryStore
from rootcause.domain.telemetry import LogLevel, LogLine, MetricPoint, MetricSeries, Span

# Required by GroundTruth, never graded under these benchmarks: they score component,
# reason and time (OpenRCA) or the service (RCAEval), not a category.
UNGRADED_CATEGORY = Category.INFRASTRUCTURE
# Upstream cells can be long (stack traces in RE3 logs). 2**31 - 1 fits every platform.
csv.field_size_limit(2**31 - 1)
Window = tuple[datetime, datetime]
Loaders = dict[str, Callable[[], Case]]

_ERROR = re.compile(r"\b(error|exception|fatal|severe|fail(ed|ure)?)\b", re.I)
_WARN = re.compile(r"\bwarn(ing)?\b", re.I)
_NO_PARENT = {"", "none", "nan", "null"}


def _epoch(value: str, tz: tzinfo) -> datetime | None:
    """Unix time in s, ms, us or ns, told apart by size (as RCAEval's `to_seconds`)."""
    try:
        t = float(value)
    except ValueError:
        return None
    for threshold, scale in ((1e17, 1e9), (1e14, 1e6), (1e11, 1e3)):
        if t > threshold:
            t /= scale
            break
    return datetime.fromtimestamp(t, tz)


def _first(header: list[str], names: tuple[str, ...]) -> str | None:
    return next((n for n in names if n in header), None)


def _files(paths: list[Path], window: Window, tz: tzinfo, times: tuple[str, ...]):
    """Per CSV file, its header and the rows whose time falls in the window, with the
    parsed time under "_ts"."""
    for path in paths:
        with path.open(newline="", encoding="utf-8", errors="replace") as f:
            reader = csv.DictReader(f, restval="")  # a short row gives "" cells, not None
            header = list(reader.fieldnames or [])
            ts = _first(header, times)
            if ts is None:
                continue
            yield path, header, _in_window(reader, ts, window, tz)


def _in_window(reader: csv.DictReader, ts: str, window: Window, tz: tzinfo) -> Iterator[dict]:
    for row in reader:
        when = _epoch(row[ts] or "", tz)
        if when is not None and window[0] <= when < window[1]:
            row["_ts"] = when
            yield row


def _level(message: str) -> LogLevel:
    return "error" if _ERROR.search(message) else "warn" if _WARN.search(message) else "info"


def _float(value: str | None) -> float | None:
    try:
        x = float(value or "")
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _metrics(paths: list[Path], window: Window, tz: tzinfo) -> list[MetricSeries]:
    """Long files (a KPI-name column: OpenRCA's container, node, mesh and runtime files)
    give one series per component and KPI; wide files one per column. A wide file with no
    component column (RCAEval) names columns `<service>_<metric>`."""
    points: dict[tuple[str, str], list[MetricPoint]] = defaultdict(list)
    times = ("timestamp", "startTime", "time")
    for _, header, rows in _files(paths, window, tz, times):
        kpi = _first(header, ("kpi_name", "name"))
        component = _first(header, ("cmdb_id", "tc", "service", "serviceName"))
        skip = {_first(header, times), component, "itemid", "bomc_id", "time.1"}
        # main.py drops p50 latency
        wide = [c for c in header if c not in skip and not c.endswith("_latency-50")]
        for row in rows:
            if kpi:
                pairs = [(row[component] if component else "", row[kpi], row.get("value"))]
            else:
                pairs = [
                    (row[component] if component else rcaeval_service(c), c, row[c]) for c in wide
                ]
            for service, name, raw in pairs:
                if (value := _float(raw)) is not None:
                    points[service, name].append(MetricPoint(ts=row["_ts"], value=value))
    per_service = Counter(service for service, _ in points)
    return [
        MetricSeries(
            id=f"metric:{s}:{n}",
            service=s,
            name=n,
            unit="",
            points=_thin(
                sorted(p, key=_at),
                max(MIN_POINTS, min(MAX_POINTS, SERVICE_POINTS // per_service[s])),
            ),
        )
        for (s, n), p in sorted(points.items())
    ]


# RE2 metrics are one sample a second: unthinned, a few query_metrics calls overran the
# model's context (pilot, 2026-12-11). Each bucket keeps the mean value at its first time.
MAX_POINTS = 120
# Bank has hundreds of series per service (pilot: 2 of 3 Bank Haiku runs overran the
# context), so a service's series share SERVICE_POINTS points between them, at least
# MIN_POINTS each. RCAEval services have a handful of series and keep MAX_POINTS.
SERVICE_POINTS = 1500
MIN_POINTS = 12


def _thin(points: list[MetricPoint], cap: int = MAX_POINTS) -> list[MetricPoint]:
    step = -(-len(points) // cap)
    if step <= 1:
        return points
    return [
        MetricPoint(ts=chunk[0].ts, value=sum(p.value for p in chunk) / len(chunk))
        for chunk in (points[i : i + step] for i in range(0, len(points), step))
    ]


def _at(point: MetricPoint) -> datetime:
    return point.ts


def _logs(paths: list[Path], window: Window, tz: tzinfo) -> list[LogLine]:
    out = []
    for path, h, rows in _files(paths, window, tz, ("timestamp", "time")):
        log_id = _first(h, ("log_id",))
        service = _first(h, ("cmdb_id", "container_name", "service", "container"))
        text = _first(h, ("value", "message", "log", "msg"))
        for i, row in enumerate(rows):
            message = row[text] if text else ""
            out.append(
                LogLine(
                    id=f"log:{row[log_id] if log_id else f'{path.stem}-{i}'}",
                    ts=row["_ts"],
                    service=row[service] if service else "",
                    level=_level(message),
                    message=message,
                )
            )
    return out


def _spans(paths: list[Path], window: Window, tz: tzinfo, ms_per_unit: float) -> list[Span]:
    """`ms_per_unit` converts the duration column. RCAEval's are microseconds (its own
    reader divides by 1000); OpenRCA's units are not documented, so they pass through."""
    out = []
    times = ("timestamp", "startTime", "startTimeMillis", "time")
    for _, h, rows in _files(paths, window, tz, times):
        span = _first(h, ("span_id", "spanID", "id"))
        trace = _first(h, ("trace_id", "traceID", "traceId"))
        if not span or not trace:
            continue
        parent = _first(h, ("parent_id", "parent_span", "parentSpanID", "pid"))
        service = _first(h, ("cmdb_id", "serviceName"))
        name = _first(h, ("operation_name", "operationName", "serviceName", "callType"))
        duration = _first(h, ("duration", "elapsedTime"))
        status = _first(h, ("status_code", "statusCode"))
        for row in rows:
            if "success" in h:
                error = (row["success"] or "").strip().lower() == "false"
            else:
                code = _float(row[status]) if status else None
                error = code is not None and code != 0 and not 200 <= code < 400
            parent_id = (row[parent] or "").strip() if parent else ""
            out.append(
                Span(
                    span_id=row[span],
                    trace_id=row[trace],
                    parent_id=None if parent_id.lower() in _NO_PARENT else parent_id,
                    service=row[service] if service else "",
                    name=(row[name] if name else "") or "span",
                    start=row["_ts"],
                    duration_ms=((_float(row[duration]) if duration else None) or 0.0)
                    * ms_per_unit,
                    status="error" if error else "ok",
                )
            )
    return out


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# --- OpenRCA (github.com/microsoft/OpenRCA) ---

# All faults are recorded in UTC+8 (OpenRCA README, FAQ).
UTC8 = timezone(timedelta(hours=8))
HALF_HOUR = 1800
# The query gives a half-hour range; the half hour before it is loaded too, so the
# investigator can see what normal looked like.
OPENRCA_LOOKBACK = timedelta(seconds=HALF_HOUR)

_MARKET_SERVICES = (
    "frontend shippingservice checkoutservice currencyservice adservice emailservice "
    "cartservice productcatalogservice recommendationservice paymentservice"
).split()
# The candidate lists the published baselines were given, from
# rca/baseline/rca_agent/prompt/basic_prompt_{Bank,Market,Telecom}.py.
OPENRCA_CANDIDATES: dict[str, tuple[Sequence[str], Sequence[str]]] = {
    "Bank": (
        [
            "high CPU usage",
            "high memory usage",
            "network latency",
            "network packet loss",
            "high disk I/O read usage",
            "high disk space usage",
            "high JVM CPU load",
            "JVM Out of Memory (OOM) Heap",
        ],
        "apache01 apache02 Tomcat01 Tomcat02 Tomcat04 Tomcat03 MG01 MG02 IG01 IG02 Mysql01 "
        "Mysql02 Redis01 Redis02".split(),
    ),
    "Market": (
        [
            "container CPU load",
            "container memory load",
            "container network packet retransmission",
            "container network packet corruption",
            "container network latency",
            "container packet loss",
            "container process termination",
            "container read I/O load",
            "container write I/O load",
            "node CPU load",
            "node CPU spike",
            "node memory consumption",
            "node disk read I/O consumption",
            "node disk write I/O consumption",
            "node disk space consumption",
        ],
        [f"node-{i}" for i in range(1, 7)]
        + [f"{s}-{i}" for s in _MARKET_SERVICES for i in range(3)]
        + [f"{s}2-0" for s in _MARKET_SERVICES]
        + _MARKET_SERVICES,
    ),
    "Telecom": (
        ["CPU fault", "network delay", "network loss", "db connection limit", "db close"],
        [f"os_{i:03d}" for i in range(1, 23)]
        + [f"docker_{i:03d}" for i in range(1, 9)]
        + [f"db_{i:03d}" for i in range(1, 14)],
    ),
}
OPENRCA_ANSWER = (
    "Put your answer in the diagnosis summary as this JSON, one entry per failure in time "
    'order, keys in this order, with the fields the question asks for: {"1": {"root cause '
    'occurrence datetime": "YYYY-MM-DD HH:MM:SS", "root cause component": "<component>", '
    '"root cause reason": "<reason>"}}. Times are UTC+8. Use the component and reason '
    "names exactly as listed. The summary must contain this JSON: an answer without it "
    "scores 0."
)


def openrca_family(system_dir: Path) -> str:
    """Market's two service groups sit in cloudbed-1 and cloudbed-2 and share a prompt."""
    return "Market" if system_dir.name.startswith("cloudbed") else system_dir.name


def _telemetry_files(system_dir: Path, window: Window, kind: str) -> list[Path]:
    last = window[1] - timedelta(seconds=1)
    days = sorted({f"{window[0]:%Y_%m_%d}", f"{last:%Y_%m_%d}"})
    return [p for d in days for p in sorted((system_dir / "telemetry" / d / kind).glob("*.csv"))]


def _roots_from_orphans(spans: list[Span]) -> list[Span]:
    """Bank's parent ids are never empty: a gateway span's parent is an id from outside the
    data (G4, 2026-12-11), so `search_traces` found no root. A span whose parent is not
    among the loaded spans counts as a root."""
    known = {s.span_id for s in spans}
    return [
        s.model_copy(update={"parent_id": None}) if s.parent_id and s.parent_id not in known else s
        for s in spans
    ]


def load_openrca_case(system_dir: Path, row: int) -> Case:
    """Query row `row` of a system directory (one holding query.csv and record.csv).

    record.csv is read here, by the harness, only for the failure's half hour, which the
    query already states in prose: upstream builds query row i from record row i
    (main/generate.py) and buckets it by timestamp // 1800. The agent never sees the file.
    """
    query = _read_csv(system_dir / "query.csv")[row]
    record = _read_csv(system_dir / "record.csv")[row]
    points = query["scoring_points"]
    for field in ("component", "reason"):  # the two files must still be row-aligned
        if f"root cause {field} is" in points and record[field].strip() not in points:
            raise ValueError(f"{system_dir} row {row}: query.csv and record.csv disagree")
    start = datetime.fromtimestamp(int(float(record["timestamp"])) // HALF_HOUR * HALF_HOUR, UTC8)
    window = (start - OPENRCA_LOOKBACK, start + timedelta(seconds=HALF_HOUR))
    store = TelemetryStore(
        logs=_logs(_telemetry_files(system_dir, window, "log"), window, UTC8),
        metrics=_metrics(_telemetry_files(system_dir, window, "metric"), window, UTC8),
        spans=_roots_from_orphans(
            _spans(_telemetry_files(system_dir, window, "trace"), window, UTC8, 1.0)
        ),
        deploys=[],
    )
    reasons, components = OPENRCA_CANDIDATES[openrca_family(system_dir)]
    summary = "\n\n".join(
        [
            query["instruction"],
            f"Telemetry loaded: {window[0]:%Y-%m-%d %H:%M} to {window[1]:%H:%M} UTC+8.",
            f"Services in the telemetry: {', '.join(_inventory(store))}.",
            f"Possible root cause components: {', '.join(components)}.",
            f"Possible root cause reasons: {', '.join(reasons)}.",
            OPENRCA_ANSWER,
        ]
    )
    name = system_dir.name
    scenario = Scenario(
        id=f"openrca-{name.lower()}-{row:03d}",
        title=f"OpenRCA {name} query {row}",
        alert=Alert(service=name, summary=summary),
        truth=GroundTruth(
            category=UNGRADED_CATEGORY,
            service=record["component"].strip(),
            required_evidence_any=[],
            grading="openrca",
            scoring_points=points,
        ),
        provenance="recorded",
    )
    return Case(scenario=scenario, store=store)


def rescore_openrca(predictions: Path, queries: Path) -> list[float]:
    """Each row's score for a predictions CSV (a `prediction` column, optional `row_id`)
    against its query.csv, as upstream's `file_evaluate` in main/evaluate.py does. Used to
    check the port on RCA-Agent's archived predictions (docs/external-rca-prereg.md, G1)."""
    rows = _read_csv(predictions)
    if rows and "row_id" in rows[0]:
        rows.sort(key=lambda r: int(float(r["row_id"])))
    asked = _read_csv(queries)
    if len(rows) != len(asked):
        raise ValueError(f"{predictions} has {len(rows)} rows, {queries} has {len(asked)}")
    return [
        openrca_score(p["prediction"], q["scoring_points"])
        for p, q in zip(rows, asked, strict=True)
    ]


def _inventory(store: TelemetryStore) -> list[str]:
    """What the tools can be asked about: they filter by exact service name."""
    seen = {log.service for log in store.logs} | {m.service for m in store.metrics}
    return sorted(seen | {s.service for s in store.spans})


def openrca_cases(root: Path) -> Loaders:
    """Every query under `root`: a system directory, or a tree holding several."""
    out: Loaders = {}
    for query in sorted(root.rglob("query.csv")):
        system_dir = query.parent
        for row in range(len(_read_csv(query))):
            out[f"openrca-{system_dir.name.lower()}-{row:03d}"] = partial(
                load_openrca_case, system_dir, row
            )
    return out


# --- RCAEval (github.com/phamquiluan/RCAEval) ---

# main.py's default --length is 20 minutes: half before the injection, half after.
RCAEVAL_HALF_WINDOW = timedelta(minutes=10)
# The entry service whose latency upstream watches as the SLI (RCAEval/benchmark/sli.py).
RCAEVAL_SYSTEMS = {
    "ob": ("Online Boutique", "frontend"),
    "ss": ("Sock Shop", "front-end"),
    "tt": ("Train Ticket", "ts-ui-dashboard"),
}
_OLD_NAMES = {
    "online-boutique": "ob",
    "sock-shop-1": "ss",
    "sock-shop-2": "ss",
    "train-ticket": "tt",
}


def _rcaeval_system(case_dir: Path) -> tuple[str, str]:
    """(dataset directory name, system key), from the nearest directory named like
    RE2-OB or one of RE1's older names."""
    for part in reversed(case_dir.resolve().parts):
        if m := re.fullmatch(r"re\d-(ob|ss|tt)", part, re.I):
            return part.lower(), m.group(1).lower()
        if part in _OLD_NAMES:
            return part, _OLD_NAMES[part]
    raise ValueError(f"{case_dir}: no RE1/RE2/RE3 dataset directory above this case")


def _rcaeval_metrics_file(case_dir: Path) -> Path:
    """The file main.py reads (benchmark/datasets.py `metric_files`)."""
    for name in ("simple_data.csv", "data.csv", "simple_metrics.csv"):
        if (case_dir / name).exists():
            return case_dir / name
    raise FileNotFoundError(f"{case_dir}: no simple_data.csv, data.csv or simple_metrics.csv")


def rcaeval_case_id(case_dir: Path) -> str:
    """Upstream's directories are named after the answer (`<service>_<fault>/<n>`), so
    the id hashes them, as `rcaeval-agent export` does."""
    dataset, _ = _rcaeval_system(case_dir)
    source = "/".join(case_dir.resolve().parts[-2:])
    return f"rcaeval-{dataset}-{hashlib.sha256(f'{dataset}:{source}'.encode()).hexdigest()[:10]}"


def load_rcaeval_case(case_dir: Path) -> Case:
    """A case directory `<service>_<fault>[_<batch>]/<n>/` (benchmark/datasets.py
    `case_labels`), holding inject_time.txt and a metrics CSV, plus logs.csv and
    traces.csv in RE2 and RE3."""
    service = case_dir.parent.name.split("_")[0]
    _, system = _rcaeval_system(case_dir)
    system_name, entry = RCAEVAL_SYSTEMS[system]
    inject = int((case_dir / "inject_time.txt").read_text().splitlines()[0].strip())
    injected = datetime.fromtimestamp(inject, UTC)
    window = (injected - RCAEVAL_HALF_WINDOW, injected + RCAEVAL_HALF_WINDOW)
    optional = [case_dir / n for n in ("logs.csv", "traces.csv")]
    logs, traces = ([p] if p.exists() else [] for p in optional)
    metrics = _metrics([_rcaeval_metrics_file(case_dir)], window, UTC)
    candidates = sorted({m.service for m in metrics})
    # RE2-OB traces name the entry service `frontendservice`; metrics and logs say `frontend`.
    spans = [
        s.model_copy(update={"service": s.service.removesuffix("service")})
        if s.service not in candidates and s.service.removesuffix("service") in candidates
        else s
        for s in _spans(traces, window, UTC, 1 / 1000)
    ]
    store = TelemetryStore(logs=_logs(logs, window, UTC), metrics=metrics, spans=spans, deploys=[])
    summary = (
        f"A fault was injected into one service of the {system_name} system at "
        f"{injected:%Y-%m-%d %H:%M:%S} UTC (unix {inject}). Telemetry covers ten minutes "
        f"either side. Candidate services: {', '.join(candidates)}. Name the root-cause "
        "service, one of the candidates, as the diagnosis service."
    )
    scenario = Scenario(
        id=rcaeval_case_id(case_dir),
        title=f"RCAEval {system_name} case",
        alert=Alert(service=entry, summary=summary),
        truth=GroundTruth(
            category=UNGRADED_CATEGORY,
            service=service,
            required_evidence_any=[],
            grading="rcaeval",
        ),
        provenance="recorded",
    )
    return Case(scenario=scenario, store=store)


def rcaeval_cases(root: Path) -> Loaders:
    dirs = sorted(p.parent for p in root.rglob("inject_time.txt"))
    return {rcaeval_case_id(d): partial(load_rcaeval_case, d) for d in dirs}
