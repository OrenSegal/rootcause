# Pre-registration: abstention with a precision guarantee (Learn then Test)

Status: written on 2026-12-11, before any number in this design was computed on dev or on the
held-out set. Record later changes in "Deviations" at the end, with the date and the reason.

## The question

Today each free rule is either held back or answering, from a Wilson stop rule
([rules-stop-rule-prereg.md](rules-stop-rule-prereg.md)), and the cheap model's answer is kept
whenever the `change_without_commit` lint does not flag it, with no bar on its precision. This
replaces both with one procedure: each rule, and the cheap model above a confidence threshold,
answers only when its precision is certified at least 1 - alpha with probability at least
1 - delta. Everything not certified goes up the ladder to the strong model.

## Method: Learn then Test, not conformal risk control

Learn then Test (LTT): Angelopoulos, Bates, Candès, Jordan and Lei, "Learn then Test: Calibrating
Predictive Algorithms to Achieve Risk Control", arXiv:2110.01052 (2021). Section 3.2 of that paper
is this problem, selective classification with the error controlled conditionally on answering:
each candidate threshold is a null hypothesis "precision < 1 - alpha", tested with the exact
binomial tail on the calibration points that pass the threshold, and the thresholds are tested
in a fixed sequence (Section 2, Algorithm 1, Proposition 3), which controls the family-wise
error at delta without a Bonferroni split over thresholds. The guarantee is an
(alpha, delta) risk-controlling prediction (their Definition 1): P(precision >= 1 - alpha) >= 1 - delta.

Why not conformal risk control (Angelopoulos, Bates, Fisch, Lei and Schuster, arXiv:2208.02814):
it bounds the expected value of a loss that is monotone in the threshold. Precision among
answered cases is a ratio whose denominator moves with the threshold, so it is not such a loss,
and a bound in expectation is not the "with stated confidence" statement asked for. LTT is used
alone; nothing here blends the two.

Why the exact binomial tail and not `stats.wilson`: LTT needs a p-value that is valid at every n.
Wilson's interval is an approximation; at one-sided z = 1.645 and alpha = 0.05 it would certify
52 of 52 correct, where the exact tail is 0.95^52 = 0.069. The p-value is
P(Binomial(n, alpha) <= errors), computed with `math.comb` the way `stats.sign_test` computes its
tail. It is a p-value, not a new interval helper. The intervals reported on held-out data reuse
`stats.cluster_bootstrap` and `stats.wilson`.

## Fixed before looking

- **alpha, primary: 0.05.** Precision at least 95%, the bar the existing stop rule uses, so the
  goalposts do not move.
- **alpha, secondary: 0.10.** The only other level read. Reported as secondary.
- **delta: 0.05 for the whole ladder**, split equally over the five things certified (four rules,
  one cheap-model threshold): 0.01 each, by Bonferroni. The claim is family-wise: with
  probability at least 95%, every component that answers has precision at least 1 - alpha.
- **Correct** means the benchmark grade passed: right class, and for a change answer the guilty
  commit cited. The same grade as every other number in this repository.
- **Rules.** One hypothesis per rule, no threshold: the points are the dev cases where that rule
  fired first, computed in memory with every rule answering (`triage.ALL_ANSWER`), exactly the
  population the audit and the stop rule use.
- **Cheap model.** Config `haiku-5.5-high-cite`. A run is a candidate answer when it answered and
  no lint in `ladder.ESCALATE` flags it (those go to the strong model already). The score is the
  answer's stated `confidence` (the only per-answer score that exists in the committed rows). The
  threshold grid is fixed: 1.00, 0.95, 0.90, ..., 0.05, 0.00, tested from 1.00 down; the cheap
  model answers at the lowest threshold certified before the first failure. No other signal
  (other lints, agreement with a held rule's finding) is used: one pre-ordered path, no search.
- **Population for the cheap model:** every case. All four rules are held today and this work
  does not flip `triage.STATES`, so the cheap rung sees every case. If a rule is later certified
  and set to answer, the cheap threshold must be recalibrated on the cases that rule leaves.

## Split

- **Calibration: dev.** `benchmarks/ci/dev`, 51 cases from 16 repositories, sweep
  `results/sweeps/ci-dev-brief-2026-11-23` (one repeat of `haiku-5.5-high-cite` and
  `opus-5.5-high-cite`). One run per case, so the calibration points are one per case.
- **Exploratory evaluation: held-out.** `benchmarks/ci/test`, 117 cases from 39 other
  repositories, sweep `results/sweeps/ci-test-2026-11-23`, 3 repeats. The rule audit read these
  cases rule by rule, so every number on them is exploratory, not a test.
- **Confirmatory test: the first unread frozen live month** (`benchmarks/live/YYYY-MM`, none
  exists on 2026-12-11), its test part, with the thresholds frozen as computed here. See below.

## Known before writing this

The rule audit already reports that on dev the rules answered 36 of 51 cases with 1 error and
that every per-rule dev count is under 20; the dev sweep's commit message reports Haiku with the
cite line at 94% on dev. Arithmetic fixed by the choices above, before any calibration was run:
with 0 errors a component needs at least 90 calibration points at alpha = 0.05 (delta 0.01),
and 44 at alpha = 0.10; with 1 error, 130 and 64. Dev has 51 cases. So **at alpha = 0.05 nothing
can be certified on dev, whatever the data say**, and at alpha = 0.10 no rule can be, and the
cheap model only if at least 44 of its candidate answers at some prefix of the grid are all
correct. The expected primary result is "abstain everywhere": every case goes to the strong
model. That is a valid result of the procedure, not a failure of it.

## Primary metrics, on held-out (exploratory) and on the live test part (confirmatory)

For each certified component:

- **Realized precision** of its answers, with a 95% interval: a case-cluster bootstrap
  (`stats.cluster_bootstrap`, seed 0, 10,000 draws) on the held-out set, whose 3 repeats of a case
  are not independent; Wilson (`stats.wilson`) on a live set, one answer per case.
- **Coverage**: the share of runs it answers. Also the share of all runs answered below the
  strong model, and the replayed ladder's balanced accuracy and cost per solved case
  (`rootcause ladder` arithmetic: repeat i of the cheap config pairs with repeat i of the strong).

## What counts as success or failure

Success is validity, not coverage. Per certified component:

- **held**: realized precision at least 1 - alpha;
- **violated**: the 95% interval's upper bound is below 1 - alpha;
- **inconclusive**: anything else.

A component that certifies nothing has a vacuous guarantee (coverage 0) and is reported as such.
Coverage above zero is not a success criterion. A violation on held-out is reported as a
finding, with the threats below as candidate causes, and does not change the thresholds.

## Confirmatory test on live data

- **Which set.** The first frozen live month whose test part has at least 20 answers from a
  certified component, read once with the thresholds frozen here. Months with fewer are not read
  for this purpose.
- **Needs.** The live ledger records each verdict's lint flags and rung, but not the cheap
  answer's stated confidence. A live reading of a confidence threshold needs that field recorded
  first. If nothing certifies here, there is no threshold to confirm, and the live sets instead
  serve as more calibration data under a new registration.
- **Decision.** Per certified component: held, violated or inconclusive as above, with Wilson.

## Threats

- **Not exchangeable.** LTT's guarantee assumes calibration and test points are exchangeable. Dev
  and held-out are split by repository, and live sets are new repositories and new months.
- **Tuned on dev.** The rules, the escalating lint and the cite line were chosen by looking at dev
  answers, so dev precision is optimistic, which makes certification easier than it should be.
- **Clusters.** 51 dev cases come from 16 repositories; cases from one repository are not
  independent, which the binomial p-value assumes.
- **Circularity.** The `environment` rule shares its pattern with the miner that labelled some
  cases, so its precision on rule-labelled cases is partly by construction.
- **Stated confidence is a model's self-report**, not a calibrated probability; it is used only to
  order answers, which LTT allows.

## Not changed here

`triage.STATES`, the default ladder (`ladder.ESCALATE`, no confidence threshold), every file under
`results/`, `benchmarks/` and `scenarios*/`, and the README headline figures.

## Deviations

- **D1, 2026-12-11, after writing the code and its synthetic tests, before any calibration on
  dev or any held-out number.** As registered, the walk down the grid stops at the first
  threshold not certified, and a threshold that no calibration answer reaches (no answer stated
  confidence 1.00, say) has p = 1, so it would stop the walk before any populated threshold was
  tested: the procedure would abstain everywhere for a reason that says nothing about precision.
  Change: a threshold with no calibration point is skipped, and the walk goes on. This is exact
  when no answer can state that confidence. When answers above the skipped threshold are possible
  but rare, the certified precision can be off by at most their share of the answers, so
  `docs/conformal.md` reports the share of held-out cheap answers above the highest confidence
  seen on dev.
