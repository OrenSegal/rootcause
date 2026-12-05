rootcause 0.4.0 is the first release on PyPI, as `rootcause-agent`. The command and the import package are `rootcause`.

Try it with no API key:

```bash
uvx --from rootcause-agent==0.4.0 rootcause demo
```

**What it is.** An eval harness for agents that diagnose failures, and a benchmark of 168 real CI failures from 55 public Python repositories. Each case asks whether the change under test caused the failure and, if so, which commit.

**Held-out results** (117 cases from 39 repositories, 3 runs each, `results/sweeps/ci-test-2026-11-23/`): balanced accuracy is 97% for Opus 5.5, 96% for Sonnet 5.5, 86% for Haiku 5.5 with a one-line cite brief, and 47% for blaming the head commit. The triage ladder (free rules, then Haiku, then Opus where a lint flags Haiku) scores 90% at $0.019 per solved case, against 98% at $0.204 for Opus alone. The gap has p = 0.013, which does not survive a Holm correction over 21 registered readings.

**New in 0.4.0:** `rootcause demo`; online evals with `rootcause monitor`; the version pins in the docs now point to a tag that exists. 0.3.0 was never tagged, so this release also contains all of 0.3.0. The full list is in `CHANGELOG.md`.

**Actions:** `OrenSegal/rootcause/triage@v0.4.0` (did the change break the build; read-only; free rules by default) and `OrenSegal/rootcause/diff@v0.4.0` (fail a job on a real eval regression). See `docs/actions.md`.
