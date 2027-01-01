"""Resolution audit for an AI support agent: how many of its resolutions held?

    uv run python scripts/support_audit.py example --out OUT_DIR
    uv run python scripts/support_audit.py audit EXPORT.csv --cost 2400 --out OUT_DIR

`audit` reads a helpdesk export, one conversation per row, and writes report.md and sample.csv.
`example` writes a made-up export with known repeat rates, to try the audit on.

No network and no model. Only the columns below are kept; any other column (message text,
names, email addresses) is read past and never stored or written.

    conversation_id    required
    customer_id        required: a number that stays the same across conversations
    opened_at          required, ISO 8601
    handled_by         required: ai, ai_then_human or human
    closed_at          ISO 8601; a conversation with none cannot be a resolution
    topic              for the split by topic
    billed_resolution  true or false: the vendor counted it as a resolution

`--map field=column` renames a column, e.g. `--map customer_id=requester_id`.

A resolution is a conversation the vendor billed as one. When the export has no
billed_resolution column, it is a conversation the AI closed alone. A repeat contact is the same
customer's next conversation, opened after the resolution closed. Resolutions closed in the last
7 days of the export are left out of the shares, because their 7 days are not over.

Intervals resample customers and keep each customer's resolutions together
(application/stats.cluster_bootstrap), since one customer's conversations are not independent.
"""

import argparse
import csv
import random
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from rootcause.application.stats import cluster_bootstrap

WINDOWS = (1, 3, 7)  # days after the resolution closed
HOLD = WINDOWS[-1]
MIN_TOPIC = 30  # a topic with fewer resolutions gets a count and no share
SAMPLE = 50  # repeat contacts listed for a person to read
DRAWS = 2000
REQUIRED = ("conversation_id", "customer_id", "opened_at", "handled_by")
OPTIONAL = ("closed_at", "topic", "billed_resolution")
HANDLED = ("ai", "ai_then_human", "human")
YES, NO = {"true", "yes", "y", "1"}, {"false", "no", "n", "0"}


@dataclass(frozen=True)
class Conversation:
    id: str
    customer: str
    opened: datetime
    closed: datetime | None
    topic: str
    handled_by: str
    billed: bool | None


@dataclass(frozen=True)
class Export:
    conversations: list[Conversation]
    skipped: Counter[str]  # rows left out, by reason
    has_billed: bool


def _time(text: str) -> datetime:
    t = datetime.fromisoformat(text)
    return t.astimezone(UTC).replace(tzinfo=None) if t.tzinfo else t


def read_export(path: Path, mapping: dict[str, str] | None = None) -> Export:
    names = {f: (mapping or {}).get(f, f) for f in (*REQUIRED, *OPTIONAL)}
    conversations: list[Conversation] = []
    skipped: Counter[str] = Counter()
    unknown: set[str] = set()
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        header = set(reader.fieldnames or [])
        if missing := [names[x] for x in REQUIRED if names[x] not in header]:
            raise ValueError(
                f"{path.name}: no column {', '.join(missing)}. Rename one with --map field=column."
            )
        for row in reader:
            cell = {x: (row.get(names[x]) or "").strip() for x in names}
            if not cell["conversation_id"] or not cell["customer_id"]:
                skipped["no conversation or customer id"] += 1
                continue
            try:
                opened = _time(cell["opened_at"])
                closed = _time(cell["closed_at"]) if cell["closed_at"] else None
            except ValueError:
                skipped["unreadable time"] += 1
                continue
            handled = cell["handled_by"].lower()
            if handled not in HANDLED:
                unknown.add(cell["handled_by"])
                continue
            flag = cell["billed_resolution"].lower()
            if flag and flag not in YES | NO:
                skipped["unreadable billed_resolution"] += 1
                continue
            conversations.append(
                Conversation(
                    id=cell["conversation_id"],
                    customer=cell["customer_id"],
                    opened=opened,
                    closed=closed,
                    topic=cell["topic"] or "(no topic)",
                    handled_by=handled,
                    billed=flag in YES if flag else None,
                )
            )
    if unknown:
        raise ValueError(
            f"{names['handled_by']} has values {', '.join(sorted(map(repr, unknown)))}; "
            f"expected {', '.join(HANDLED)}. Convert the column first."
        )
    has_billed = any(c.billed is not None for c in conversations)
    return Export(conversations=conversations, skipped=skipped, has_billed=has_billed)


@dataclass(frozen=True)
class Followed:
    """A resolution and the same customer's next conversation, if there is one."""

    resolution: Conversation
    closed: datetime
    followup: Conversation | None

    @property
    def days(self) -> float | None:
        if self.followup is None:
            return None
        return (self.followup.opened - self.closed) / timedelta(days=1)

    def came_back(self, days: int, *, same_topic: bool = False) -> bool:
        if self.followup is None or (d := self.days) is None or d > days:
            return False
        return not same_topic or self.followup.topic == self.resolution.topic


def follow_ups(export: Export) -> list[Followed]:
    by_customer: dict[str, list[Conversation]] = defaultdict(list)
    for c in export.conversations:
        by_customer[c.customer].append(c)
    out = []
    for group in by_customer.values():
        group.sort(key=lambda c: c.opened)
        for i, c in enumerate(group):
            counted = c.billed is True if export.has_billed else c.handled_by == "ai"
            if not counted or (closed := c.closed) is None:
                continue
            later = next((x for x in group[i + 1 :] if x.opened > closed), None)
            out.append(Followed(resolution=c, closed=closed, followup=later))
    return out


@dataclass(frozen=True)
class Share:
    hits: int
    n: int
    low: float
    high: float

    @property
    def rate(self) -> float:
        return self.hits / self.n if self.n else 0.0


def share(items: Sequence[Followed], days: int, *, same_topic: bool = False) -> Share:
    by_customer: dict[str, list[bool]] = defaultdict(list)
    for f in items:
        by_customer[f.resolution.customer].append(f.came_back(days, same_topic=same_topic))
    low, high = cluster_bootstrap(list(by_customer.values()), draws=DRAWS)
    hits = sum(sum(v) for v in by_customer.values())
    return Share(hits=hits, n=len(items), low=low, high=high)


@dataclass(frozen=True)
class Audit:
    has_billed: bool
    conversations: int
    first: datetime
    last: datetime
    resolutions: int  # every resolution in the export, the last 7 days included
    recent: int  # resolutions left out: closed in the last 7 days
    windows: dict[int, Share]
    same_topic: dict[int, Share]
    topics: list[tuple[str, Share]]
    sample: list[Followed]
    skipped: Counter[str]
    cost: float | None

    @property
    def price(self) -> float | None:
        return self.cost / self.resolutions if self.cost is not None else None

    def held_price(self, rate: float) -> float | None:
        """Price per resolution that no repeat contact followed within 7 days."""
        if (p := self.price) is None or rate >= 1:
            return None
        return p / (1 - rate)


def audit(export: Export, *, cost: float | None = None, seed: int = 0) -> Audit:
    if not export.conversations:
        raise ValueError("the export has no readable conversation")
    every = follow_ups(export)
    last = max(c.opened for c in export.conversations)
    judged = [f for f in every if f.closed <= last - timedelta(days=HOLD)]
    if not judged:
        raise ValueError(f"no resolution closed at least {HOLD} days before the export ends")
    by_topic: dict[str, list[Followed]] = defaultdict(list)
    for f in judged:
        by_topic[f.resolution.topic].append(f)
    topics = [(t, share(items, HOLD)) for t, items in by_topic.items()]
    back = [f for f in judged if f.came_back(HOLD)]
    return Audit(
        has_billed=export.has_billed,
        conversations=len(export.conversations),
        first=min(c.opened for c in export.conversations),
        last=last,
        resolutions=len(every),
        recent=len(every) - len(judged),
        windows={d: share(judged, d) for d in WINDOWS},
        same_topic={d: share(judged, d, same_topic=True) for d in WINDOWS},
        topics=sorted(topics, key=lambda x: (-x[1].hits, x[0])),
        sample=random.Random(seed).sample(back, min(SAMPLE, len(back))),
        skipped=export.skipped,
        cost=cost,
    )


def _pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _usd(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.2f}"


def report_markdown(a: Audit, source: str) -> str:
    what = "resolutions the vendor billed" if a.has_billed else "conversations the AI closed alone"
    r = a.windows[HOLD]
    lines = [
        "# Resolution audit",
        "",
        f"Source: `{source}`. {a.conversations:,} conversations from {a.first:%Y-%m-%d} to "
        f"{a.last:%Y-%m-%d}.",
        "",
        f"**{_pct(r.rate)} of {what} were followed by the same customer contacting again within "
        f"{HOLD} days** ({r.hits:,} of {r.n:,}; 95% interval {_pct(r.low)} to {_pct(r.high)}).",
        "",
        "| days after the resolution | same customer came back | 95% interval | on the same topic "
        "|",
        "|---|---|---|---|",
    ]
    for d in WINDOWS:
        s, t = a.windows[d], a.same_topic[d]
        lines.append(
            f"| {d} | {_pct(s.rate)} ({s.hits:,} of {s.n:,}) | {_pct(s.low)} to {_pct(s.high)} "
            f"| {_pct(t.rate)} |"
        )
    if not a.has_billed:
        lines += ["", "The export has no billed_resolution column, so this is not the bill."]
    lines += [
        "",
        f"{a.recent:,} resolutions closed in the last {HOLD} days of the export are left out, "
        f"because their {HOLD} days are not over.",
        "",
        f"## By topic, within {HOLD} days",
        "",
        "| topic | resolutions | came back | share | 95% interval |",
        "|---|---|---|---|---|",
    ]
    for topic, s in a.topics:
        name = topic.replace("|", "\\|")
        if s.n < MIN_TOPIC:
            lines.append(f"| {name} | {s.n:,} | {s.hits:,} | too few to read | |")
        else:
            lines.append(
                f"| {name} | {s.n:,} | {s.hits:,} | {_pct(s.rate)} "
                f"| {_pct(s.low)} to {_pct(s.high)} |"
            )
    if a.cost is not None:
        lines += [
            "",
            "## Cost",
            "",
            f"{_usd(a.cost)} for {a.resolutions:,} resolutions is {_usd(a.price)} each. Counting "
            f"only resolutions with no repeat contact within {HOLD} days, it is "
            f"{_usd(a.held_price(r.rate))} each ({_usd(a.held_price(r.low))} to "
            f"{_usd(a.held_price(r.high))}). This assumes the last {HOLD} days behave like the "
            "rest.",
        ]
    lines += [
        "",
        "## Read these yourself",
        "",
        f"`sample.csv` lists {len(a.sample)} of the {r.hits:,} repeat contacts, picked at random. "
        "Open each pair in your helpdesk. Reading them tells you roughly how many were the same "
        "problem.",
        "",
        "## What this cannot show",
        "",
        "- A customer who gave up and never wrote again looks resolved.",
        "- A repeat contact can be a new problem. The same-topic column and the sample are the "
        "two checks on that.",
        "- The intervals resample customers, because one customer's conversations are not "
        "independent.",
    ]
    for reason, n in sorted(a.skipped.items()):
        lines.append(f"- {n:,} rows were left out: {reason}.")
    return "\n".join(lines) + "\n"


SAMPLE_HEADER = (
    "resolution_id", "followup_id", "days_between", "topic", "followup_topic",
    "followup_handled_by",
)  # fmt: skip


def sample_rows(a: Audit) -> list[tuple[str, ...]]:
    out = []
    for f in a.sample:
        assert f.followup is not None and f.days is not None  # the sample is repeat contacts
        out.append((
            f.resolution.id, f.followup.id, f"{f.days:.1f}", f.resolution.topic,
            f.followup.topic, f.followup.handled_by,
        ))  # fmt: skip
    return out


def write_audit(a: Audit, source: str, out: Path) -> str:
    out.mkdir(parents=True, exist_ok=True)
    report = report_markdown(a, source)
    (out / "report.md").write_text(report)
    with (out / "sample.csv").open("w", newline="") as f:
        csv.writer(f).writerows([SAMPLE_HEADER, *sample_rows(a)])
    return report


# --- A made-up export ------------------------------------------------------------------------

EXAMPLE = "made-up-export.csv"
# Topic to the planted chance that an AI resolution is followed by a repeat contact.
PLANTED = {
    "order status": 0.05,
    "product question": 0.08,
    "login": 0.10,
    "shipping delay": 0.20,
    "refund": 0.30,
}
EXAMPLE_START = datetime(2026, 9, 25)
EXAMPLE_DAYS = 97


def make_example(*, customers: int = 4000, seed: int = 0) -> list[dict[str, str]]:
    """Invented conversations. Each customer writes once; an AI resolution is followed by a
    repeat contact with the topic's planted chance, about a day and a half later on average."""
    rng = random.Random(seed)
    end = EXAMPLE_START + timedelta(days=EXAMPLE_DAYS)
    rows: list[dict[str, str]] = []

    def add(customer: str, opened: datetime, topic: str, handled: str, billed: str) -> datetime:
        closed = opened + timedelta(minutes=rng.randint(2, 90))
        rows.append({
            "conversation_id": f"made-up-{len(rows) + 1:05}", "customer_id": customer,
            "opened_at": opened.isoformat(), "closed_at": closed.isoformat(), "topic": topic,
            "handled_by": handled, "billed_resolution": billed,
        })  # fmt: skip
        return closed

    for n in range(customers):
        customer = f"cust-{n:05}"
        topic = rng.choice(list(PLANTED))
        opened = EXAMPLE_START + timedelta(minutes=rng.randrange(EXAMPLE_DAYS * 24 * 60))
        handled = rng.choices(HANDLED, weights=(60, 15, 25))[0]
        closed = add(customer, opened, topic, handled, "true" if handled == "ai" else "false")
        if handled == "ai" and rng.random() < PLANTED[topic]:
            again = closed + timedelta(days=min(rng.expovariate(1 / 1.5), 6.5))
            if again < end:
                same = topic if rng.random() < 0.8 else rng.choice(list(PLANTED))
                add(customer, again, same, "human", "false")
    rows.sort(key=lambda r: r["opened_at"])
    return rows


def write_example(out: Path, *, seed: int = 0) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    rows = make_example(seed=seed)
    path = out / EXAMPLE
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    ex = commands.add_parser("example", help="write a made-up export")
    ex.add_argument("--out", type=Path, required=True)
    ex.add_argument("--seed", type=int, default=0)
    au = commands.add_parser("audit", help="audit an export")
    au.add_argument("export", type=Path)
    au.add_argument("--out", type=Path, required=True)
    au.add_argument("--cost", type=float, help="what the AI agent cost over the export's period")
    au.add_argument("--map", action="append", default=[], metavar="FIELD=COLUMN")
    au.add_argument("--seed", type=int, default=0, help="for the sample of repeat contacts")
    args = parser.parse_args(argv)
    if args.command == "example":
        print(write_example(args.out, seed=args.seed))
        return
    try:
        mapping = dict(pair.split("=", 1) for pair in args.map)
        result = audit(read_export(args.export, mapping), cost=args.cost, seed=args.seed)
    except ValueError as e:
        sys.exit(str(e))
    print(write_audit(result, args.export.name, args.out))


if __name__ == "__main__":
    main()
