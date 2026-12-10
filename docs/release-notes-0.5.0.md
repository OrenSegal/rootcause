rootcause 0.5.0 is the first release on PyPI, as `rootcause-agent`. The command and the import package are `rootcause`.

Try it with no API key:

```bash
uvx --from rootcause-agent==0.5.0 rootcause demo
```

**What it is.** An eval harness for agents that diagnose failures, and a benchmark of 168 real CI failures from 55 public Python repositories. Each case asks whether the change under test caused the failure and, if so, which commit.

**Held-out results** (117 cases from 39 repositories, 3 runs each, `results/sweeps/ci-test-2026-11-23/`): balanced accuracy is 97% for Opus 5.5, 96% for Sonnet 5.5, 86% for Haiku 5.5 with a one-line cite brief, and 47% for blaming the head commit. The triage ladder as the code runs it (free rules held back, Haiku on every case, Opus where a lint flags Haiku) scores 94.9% balanced accuracy at $0.034 per solved case, against 97.4% at $0.204 for Opus alone. That reading is exploratory: the held-out runs were already read to audit the rules. The pre-registered reading, with every rule answering, is 91.3% at $0.0189, 6.1 points below Opus; that gap has p = 0.013, which does not survive a Holm correction over 21 registered readings.

**In this release:** `rootcause demo`; `rootcause web` (paste a failed run, get a verdict); online evals with `rootcause monitor`, daily known-answer canaries and monthly frozen case sets; the free rules held back until they prove precise. 0.3.0 and 0.4.0 were never published, so this release contains both. The full list is in `CHANGELOG.md`.

**Actions:** `OrenSegal/rootcause/triage@v0.5.0` (did the change break the build; read-only; free rules by default) and `OrenSegal/rootcause/diff@v0.5.0` (fail a job on a real eval regression). See `docs/actions.md`.
