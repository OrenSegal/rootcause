# Pre-registration: the first live run of the native Anthropic path

Registered on 2026-12-08, before any live request through `--provider anthropic`. Do not change this file after the first run; add deviations at the end with a date.

## Question

Does the hand-written loop work against the real Messages API with native tool use, and does Haiku 5.5 pass at a rate close to its rate through Claude Code (77% on the 25 core incidents)?

## Run

Needs `ANTHROPIC_API_KEY`. One run per scenario over all 33:

```bash
uv run rootcause eval --provider anthropic --model claude-haiku-5-5 --effort medium \
  --budget-usd 0.05 --min-pass-rate 0 --json-out results/native-anthropic-haiku.json
```

The budget bounds spend at about $1.65 (33 x $0.05). The expected spend is well under that.

## Reading

- **The path works** if no run ends in a request error. A rejected request is a bug to fix, and the whole run is repeated after the fix, with both reported.
- **Pass rate** is reported with its n. With one run per scenario it cannot detect a gap of less than about 20 points, so it is not a comparison between the two paths. The effort differs from the 77% run as well.
- Report the cost the budget recorded.
