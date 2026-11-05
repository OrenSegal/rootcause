"""One live scenario through the native Anthropic provider (`--provider anthropic`).

    ANTHROPIC_API_KEY=... uv run python scripts/smoke_anthropic.py --yes-spend

This spends real money (capped by --budget-usd) and has NOT been run: no result from it
is in this repo. It exists so the first live check of tool_use, cache control and the
refusal fallbacks is one command. It refuses to start without the key and the flag.
It prints the usage and cost the loop reports, and writes the full event log of the
run to results/smoke-anthropic-<UTC time>.json.
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCENARIO = ROOT / "scenarios" / "001-checkout-pool-config"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--yes-spend", action="store_true", help="confirm that this bills the API")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--budget-usd", type=float, default=0.50, help="hard cap for the run")
    args = ap.parse_args(argv)
    if not args.yes_spend:
        print("refusing to run: this calls the paid API once. Pass --yes-spend.", file=sys.stderr)
        return 2
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("refusing to run: ANTHROPIC_API_KEY is not set.", file=sys.stderr)
        return 2

    from rootcause.adapters.fixtures import load_case
    from rootcause.composition import (
        EffortLevel,
        Mode,
        ProviderName,
        investigate,
        open_events,
        provider_factory,
    )

    events = open_events()
    llm = provider_factory(ProviderName.ANTHROPIC, args.model, EffortLevel(args.effort))()
    run = asyncio.run(
        investigate(
            load_case(SCENARIO), llm, events=events, budget_usd=args.budget_usd, mode=Mode.SINGLE
        )
    )
    result = run.result
    print(f"outcome {result.outcome}, graded {'pass' if run.grade.passed else 'fail'}")
    print(f"usage {result.usage.model_dump()}  models {result.models}")
    print(f"cost ${result.cost_usd:.4f} (cap ${args.budget_usd:.2f})")

    out = ROOT / "results" / f"smoke-anthropic-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    transcript = [
        {"seq": e.seq, "kind": e.kind, "payload": e.payload} for e in events.events(result.run_id)
    ]
    out.write_text(
        json.dumps({"result": json.loads(run.model_dump_json()), "events": transcript}, indent=2)
    )
    print(f"transcript written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
