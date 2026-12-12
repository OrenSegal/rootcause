# Pre-registration: the live ladder against the commit-count rule

Status: registered on 2026-12-05, before the first live ladder verdict. Do not change this file after the first live ladder verdict is in the ledger. Record each deviation in the "Deviations" section at the end, with the date and the reason.

## Question

The 10.8x cost result is a replay of logged runs on the 117 held-out benchmark cases. On live CI failures that are not benchmark cases, is the ladder's labelled precision higher than the precision of the commit-count rule on the same labelled breaks?

## Data

- **Verdicts.** Ledger rows with the provider `ladder:claude-haiku-5-5>claude-opus-5-5`. The monitor writes them (`rootcause monitor run --provider ladder`). The ladder is the replayed ladder: the rules first, Haiku 5.5 with the cite brief when no rule fires, and Opus 5.5 with the cite brief when the lint `change_without_commit` flags the Haiku answer or Haiku gives no answer.
- **Breaks.** Breaks in the repositories of `MONITOR_REPOS`, by the definition in `adapters/monitor_github.breaks`. Benchmark cases are excluded (`benchmarks/ci/labels.csv`).
- **Labels.** `adapters/github_actions.label`, the same rules that labelled the benchmark. A label row with no class is dropped and counted.
- **The commit-count rule.** It says `not_change` when more than one commit is under test, and blames the newest commit when one commit is under test. The verdict row records `n_commits` and `head_commit` at triage time, so the rule is computed on the same break. `application/live.commit_count_correct` is the code.

## Readout

- **When.** Once, when 100 ladder verdicts have a label with a class and a commit count. The 100 are the first 100 in the order of the label's `labelled_at`, then the run id. The dashboard shows the running numbers before then. They are descriptive. No decision comes from them.
- **Late stop.** If 100 labels do not exist 90 days after the first ladder verdict, read at day 90 with the n that exists, and report the result as underpowered.

## Metric and decision rule

- **Primary metric.** Paired precision: for each of the 100 labelled breaks, is the ladder correct, and is the rule correct. An abstention by the ladder counts as wrong. A change verdict is correct only when it names the guilty commit.
- **Test.** The paired gap, ladder minus rule, with a 95% bootstrap interval (4,000 draws, seed 0), and an exact two-sided sign test on the breaks where the two disagree (`application/live.summarize`).
- **Decision.**
  - "Ladder better": the interval is above 0 and the sign test gives p < 0.05.
  - "Rule better": the interval is below 0 and the sign test gives p < 0.05.
  - Otherwise: "no detectable difference". Report the smallest gap that 100 paired breaks can detect.
- **Expected direction.** On the held-out benchmark, the ladder scored 91% balanced accuracy and the commit-count rule 66%. A live result that does not show "ladder better" is a finding, not a failure to hide.

## Also report

- Precision of each class, and balanced accuracy, for the ladder and the rule.
- Cost per correct verdict, with its interval and n.
- The share of verdicts from each rung, and how many Opus answers were correct.
- Coverage, abstention and the label backlog, each with n.
- The number of dropped labels and the reasons.

## Threats, written before any live verdict

- The labels come from the same rules as the benchmark labels. Their blind spots are the same.
- `label()` drops many pull-request re-runs. The labelled breaks are not a random sample of all breaks.
- A label exists only after the branch goes green. Breaks that someone fixes quickly are labelled first.
- The repository panel was chosen by one person, from the benchmark's repository list. It is not a random sample of Python repositories.
- Model versions can change during the collection period. The ledger records the models that served each verdict only through the provider name.

## Deviations

- **D1, 2026-12-05, before any label with a class.** The first backfill ran on `OrenSegal/rootcause` (7 breaks in 30 days, `monitor-backfill/ledger.jsonl` on the branch `claude/legit-live-ladder`). 4 of the 7 breaks had no commit under test. On each, Haiku said `change` with no commit, the lint `change_without_commit` fired, and Opus gave the same kind of answer. Those 4 escalations cost $0.88 of the $0.90 spent. With no commit under test, no answer can name a commit, so escalation cannot help. From D1, the ladder does not escalate when no commit is under test; the Haiku answer stands, with a note. No label with a class existed when this change was made. The 7 verdicts before D1 stay in the ledger with their costs.
- **D2, 2026-12-08, before any ladder verdict in the live ledger.** The default `MONITOR_REPOS` in `monitor.yml` changes from this repository alone to this repository plus `pytest-dev/pytest-asyncio`, `aio-libs/yarl`, `urllib3/urllib3`, `scrapy/scrapy`, `networkx/networkx`, `pydantic/pydantic` and `holoviz/panel`, when the `MONITOR_TOKEN` secret exists. The default triage cap becomes 5 new breaks per repository per pass, a pass now takes the newest breaks first (before: oldest first), and it reads at most three times the cap in new breaks. The seven are from the starter panel in `docs/monitor.md`, picked by one person as mid-sized repositories to keep the request count down, not at random. A rules-only pass ran on some of them on this date before this entry; no model ran. The variable `MONITOR_REPOS` still overrides the default.
- **D3, 2026-12-09, before any ladder verdict in the live ledger.** The threat "the ledger records the models that served each verdict only through the provider name" is addressed going forward. Each new verdict row records the model ids the provider responses reported for each rung, the package version and commit, and hashes of the rules source and the brief (`docs/monitor.md`, "The stamp"). The readout definition does not change. If more than one model served a rung among the 100 readout verdicts, the readout also reports each stamp's numbers next to the pooled ones. Rows written before this date, including the backfill, have no stamp.
- **D4, 2026-12-09, before any ladder verdict in the live ledger.** The monitor now runs 9 known-answer canaries from the benchmark's dev split each day (`docs/monitor.md`, "Canaries"). Canary rows have their own kind and never count as ladder verdicts, so the readout's data does not change. On the ladder they share the daily cap with live triage and run first. They spend 3 model triages a day (Haiku, and Opus when the ladder escalates), so on a day the cap binds, slightly fewer live breaks are triaged.
- **D5, 2026-12-09, before any ladder verdict in the live ledger.** "The rules first" now means the rules as set in `triage.STATES`. Every rule is set to abstain, because none passes the stop rule in `docs/rule-audit.md` (Wilson lower bound of at least 95% on dev and on test); see `docs/rules-stop-rule-prereg.md`. A rule that fires and is set to abstain leaves the case to Haiku, so the ladder's first rung answers nothing until a rule is set back to answer. A rules-provider ledger row still records the rule that fired. The commit-count rule, the metric and the decision rule are unchanged.
- **D6, 2026-12-09, before any ladder verdict in the live ledger.** Each new verdict row, for every provider, also records `finding`: what the first rule that fired said (rule, class, blamed commit), whether that rule answered or was held back. Before this, a held rule's row named the rule but not its class or commit, so its live precision could not be graded. The rule lifecycle (`docs/loop.md`) reads it; the readout, the metric and the decision rule do not change. Older rows have no finding.
- **D7, 2026-12-11, before any ladder verdict in the live ledger.** The default panel, used when `MONITOR_TOKEN` exists and `MONITOR_REPOS` is unset, grows from the eight repositories of D2 to 111: the D2 eight plus 103 repositories in Python, TypeScript, JavaScript, Go, Rust and Java, listed in `docs/monitor-repos.txt`. They were selected by a rule written in `docs/live-scale.md` before any repository was measured: GitHub's 100 most-starred active repositories per language, kept when they had at least 30 failed pull-request runs in 30 days, any re-run, and logs still served after about four weeks, then the 18 busiest per language. The rule was amended twice before its outcome was used: once for API mechanics, before the pool was searched, and once to measure a second page of 50 per language after the first gave 77 repositories; no threshold changed. The selection looked at run counts, re-run shares and log availability only, never at labels, triage outcomes or the dev/test side. On the same day, a rules-only pass ran over all 111 into a scratch ledger, not the live one; no model ran. The live ledger then held 12 rules verdicts and 2 class labels, all on `OrenSegal/rootcause`, and no ladder verdict. Consequences for the readout: the ladder still runs under the daily cap and the workflow walks the list in order, so its verdicts come first from the D2 eight and the Python repositories at the top of the list; any non-Python breaks that reach the readout are ones the benchmark behind the expected direction never held, and busy repositories, where the 1,000-run listing limit leaves only quickly fixed breaks labelled, are over-represented among them. The threat "the repository panel was chosen by one person" now applies to the D2 eight only. The same change lets `triage.FAILING` read Vitest `FAIL path` header lines. `failing_lines` also picks the lines the model rungs are shown and feeds the `blamed_commit_unnamed` lint, so the ladder's input changes, and `rules_hash` in the stamp changes. On the 168 benchmark cases it adds failure lines to three and changes no rule verdict; none of the three is a canary. The workflow's time limits rise to 360 and 330 minutes. The question, the metric, the commit-count rule and the decision rule do not change.
