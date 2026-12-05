# Offline-online agreement

`rootcause agreement` measures how long a frozen benchmark version continues to predict production accuracy.

## The question

A frozen benchmark gives one pass rate for each configuration. Production changes after the freeze. How many weeks pass before the live accuracy moves out of the offline interval? Do the configurations keep their offline order in production?

## Closest existing work

Vendor blog posts say that offline evals do not see drift. We found none that measures the agreement between offline and live accuracy over time.

## Method

```mermaid
flowchart LR
  S[Sweep results<br/>SWEEP_DIR:CONFIG] --> O[Offline score<br/>pass rate, 95% CI<br/>cases resampled]
  M[benchmarks/ci/vN/manifest.json] --> V[Version of the sweep<br/>and its freeze date]
  L[Monitor ledger<br/>verdicts, labels, reviews] --> T[Live outcome per run<br/>review overrides label]
  O --> W[Weekly windows<br/>from the freeze]
  V --> W
  T --> W
  W --> G[Gap per window<br/>live minus offline]
  G --> F{4+ windows with<br/>20+ labels?}
  F -- no --> N[Not enough data<br/>labels and weeks needed]
  F -- yes --> H[First window outside<br/>and fitted half-life]
  W --> K[Kendall tau-b<br/>between configs]
```

1. Offline side. Give each configuration as `SWEEP_DIR:CONFIG=PROVIDER`. `PROVIDER` is the name that the ledger records for that configuration, for example `rules`. The tool finds the first frozen version whose manifest holds every case that the sweep scored. The pass rate has a 95% interval that resamples cases (`stats.cluster_bootstrap`), as `rootcause diff` does.
2. Freeze date. The manifest has no date. The tool uses the commit date of the commit that added `vN/manifest.json`. Use `--frozen-at N=DATE` to give a different date.
3. Live side. The tool reads the verdicts, labels and reviews in the monitor ledger. A human review replaces the derived label: `right` keeps it, `wrong` uses the truth of the reviewer, `uncertain` removes the truth. An abstention counts as wrong, as in the offline pass rate. Thus this number is not the precision of `rootcause monitor report`.
4. Windows. The windows start at the freeze and are 7 days long (`--window-days`). Each window has its labelled count, its live accuracy with a Wilson 95% interval, and the gap to the offline rate. A window is usable when it has 20 or more labels (`--min-labels`). A segment ends at the freeze of the next version.
5. Half-life. Two estimates:
   - First window outside: the first usable window whose live interval does not overlap the offline interval. This estimate does not use a model. Use it for a step change.
   - Fitted half-life: a weighted straight line of the gap on weeks since the freeze. The weight is the number of labels. The slope interval uses the binomial variance, multiplied by the Pearson dispersion when the windows scatter more than chance. The tool reports a half-life only when the slope interval excludes zero. The half-life is the time at which the fitted gap reaches the edge of the offline interval.
6. Not enough data. With fewer than 4 usable windows (`--min-windows`), the tool does not fit a line. It gives the labels that each window needs to see the defined gap with 80% power at 5% two-sided (`stats.n_for_rate_gap`), and the weeks that this needs at the observed label rate.
7. Rank agreement. For each window with 2 or more usable configurations, and for the full segment, the tool gives Kendall tau-b between the offline rates and the live rates.

The defined gap (`--effect`) is the distance from the offline rate to the lower edge of its 95% interval. Thus the half-life is the time until production leaves the uncertainty that the benchmark already reports.

## Result

Command (run on 2026-12-05 in this repository):

```bash
P=results/sweeps/ci-dev-pilot-2026-11-23; B=results/sweeps/ci-dev-brief-2026-11-23
uv run rootcause agreement --offline $P:heuristic --offline $P:haiku-5.5-high \
  --offline $P:opus-5.5-high --offline $B:haiku-5.5-high-cite --offline $B:opus-5.5-high-cite
```

The result is "not enough data". The repository has no monitor ledger. `monitor/ledger.jsonl` does not exist. The remote has no `monitor-ledger` branch (`git ls-remote origin`). `gh run list --workflow monitor.yml` returns HTTP 404, because the workflow is not on the default branch. Thus the tool has 0 live verdicts and 0 labels.

The offline side has 5 configurations on the dev split of version 1 (51 cases, 1 run each). The freeze date is 2026-12-05, from `git log --diff-filter=A -- benchmarks/ci/v1/manifest.json`. The table gives what each configuration needs for a half-life estimate:

| configuration | offline (95% CI) | defined gap | labels per weekly window | labelled verdicts in 4 windows |
|---|---|---|---|---|
| heuristic | 54.9% (41.2% to 68.6%) | 13.7 pts | 104 | 416 |
| haiku-5.5-high | 78.4% (66.7% to 88.2%) | 11.8 pts | 127 | 508 |
| haiku-5.5-high-cite | 94.1% (86.3% to 100%) | 7.8 pts | 152 | 608 |
| opus-5.5-high | 98.0% (94.1% to 100%) | 3.9 pts | 283 | 1132 |
| opus-5.5-high-cite | 98.0% (94.1% to 100%) | 3.9 pts | 283 | 1132 |

The monitor workflow uses the `rules` provider. No `rules` sweep on the CI benchmark is in `results/`. A free, deterministic rules sweep on the dev split (51 runs, `rootcause sweep` with one config `{name: rules, provider: rules, model: rules}` on `benchmarks/ci/dev`, output not committed) gives 68.6% (54.9% to 80.4%), 35 of 51. For this provider, a half-life at a 13.7-point gap needs 104 labels in each of 4 weekly windows: 416 labelled verdicts. At L labelled verdicts per week, that is max(4, 416 / L) weeks of monitor data. At 104 or more labels per week it is 4 weeks.

## Limits

- The offline intervals come from 51 dev cases with 1 run each. The dev split also tuned the rules and the brief line. Thus the dev rates are optimistic. Use a held-out sweep (`sweeps/ci-test.yaml`) when its results exist.
- The live and offline populations are different. The benchmark holds mined, reviewed cases from 55 repositories. The monitor sees the breaks of the watched repositories. A gap at week 0 can be a population difference, not drift. The fit intercept shows this.
- The derived labels come from the rules of the benchmark. When those rules are wrong in the same way as the verdict, live accuracy is too high. Human reviews reduce this error only for the reviewed runs.
- The fitted half-life assumes a straight line. For a step change, read the first window outside. The dispersion in `--json` shows when the line fits badly.
- Kendall tau with 2 configurations is only +1, 0 or -1.
- The freeze date from git is the commit date. A version that was frozen and committed later has a late date. Give `--frozen-at` then.

## What the owner must run for the real number

1. Merge `.github/workflows/monitor.yml` to the default branch, so that the daily monitor writes the `monitor-ledger` branch.
2. After 4 or more weeks, run `git fetch origin monitor-ledger && git archive origin/monitor-ledger | tar -x -C monitor`.
3. Run a `rules` sweep on the CI benchmark, then `uv run rootcause agreement --offline SWEEP_DIR:rules --ledger monitor/ledger.jsonl`.
