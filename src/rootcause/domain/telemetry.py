"""What an investigator can observe. Every citable record carries a stable id, and
graders check that cited ids exist, so a diagnosis can't point at evidence that
was never returned."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

LogLevel = Literal["debug", "info", "warn", "error"]
SpanStatus = Literal["ok", "error"]


class LogLine(BaseModel):
    id: str
    ts: datetime
    service: str
    level: LogLevel
    message: str
    trace_id: str | None = None


class MetricPoint(BaseModel):
    ts: datetime
    value: float


class MetricSeries(BaseModel):
    id: str
    service: str
    name: str
    unit: str
    points: list[MetricPoint]


class Span(BaseModel):
    span_id: str
    trace_id: str
    parent_id: str | None = None
    service: str
    name: str
    start: datetime
    duration_ms: float
    status: SpanStatus = "ok"


class Deploy(BaseModel):
    """A change that shipped: a service deploy, or a commit in the CI adapter."""

    id: str
    service: str
    version: str
    ts: datetime
    author: str
    summary: str
    config_before: dict[str, str] = {}
    config_after: dict[str, str] = {}
    files: list[str] = []


class ConfigChange(BaseModel):
    id: str
    deploy_id: str
    key: str
    before: str | None
    after: str | None

    @staticmethod
    def make_id(deploy_id: str, key: str) -> str:
        return f"cfg:{deploy_id}:{key}"


class FileDiff(BaseModel):
    """What one commit under test did to one file."""

    id: str
    deploy_id: str
    path: str
    status: str
    patch: str | None = None  # None: GitHub gives no patch (a binary, or a very large diff)
    truncated: bool = False

    @staticmethod
    def make_id(deploy_id: str, path: str) -> str:
        return f"diff:{deploy_id}:{path}"


# Where an earlier run of the same workflow ran, relative to the failed run.
RunRelation = Literal["default_branch", "same_branch", "other_branch"]


class PastRun(BaseModel):
    """An earlier run of the same workflow, finished before the failure being triaged."""

    id: str
    finished_at: datetime
    relation: RunRelation
    branch: str
    commit: str
    conclusion: Literal["success", "failure"]
    failed_jobs: list[str] = []
    # Failing lines of the run being triaged that this run's log also shows, numbers aside.
    shared_failures: list[str] = []
    # False when a failed run's log could not be read, or the triaged run has no failing
    # line distinct enough to match on: no shared line is then no evidence.
    compared: bool = True

    @staticmethod
    def make_id(run_id: int) -> str:
        return f"past-{run_id}"
