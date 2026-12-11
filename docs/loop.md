# The gated loop

The triage should improve itself from live data, and the eval should be able to veto every change. This page is how. Today the loop's answer is "no change, insufficient n", and the sections below say why and what would change it.

```mermaid
flowchart TD
  M["monitor, daily<br/>triage live breaks, label them later<br/>ledger on monitor-ledger"] --> F["freeze, monthly (8th)<br/>labelled breaks of last month<br/>benchmarks/live/YYYY-MM, dev and test by repository"]
  F -->|pull request, owner merges| S[("frozen sets<br/>immutable")]
  M --> P["propose, monthly (15th)<br/>each rule's live precision where it fired first<br/>dev repositories, before the newest set's month"]
  P -->|no change| N["nothing opened"]
  P -->|state change| G["gate<br/>newest set's test part, once per kind<br/>rootcause diff, baseline vs candidate"]
  S --> G
  G --> L[("gate log<br/>monitor-ledger/gate-log.jsonl")]
  G -->|better| R["pull request, ready for review"]
  G -->|insufficient| D["draft pull request, with the n it needs"]
  G -->|regression| X["no pull request"]
  R -->|owner merges| T["triage.STATES on main"]
  D -->|owner decides| T
```

## The steps

1. **Monitor** (daily, `monitor.yml`). Triages sampled live breaks and labels them when the branch goes green ([monitor.md](monitor.md)). Each verdict records the first rule that fired and what it said, held back or answering (deviation D6).
2. **Freeze** (monthly, `freeze.yml`). Last month's labelled breaks become a dated set that never changes, split by repository into dev and test with a fixed seed ([live-sets.md](live-sets.md)). The workflow opens a pull request; the owner merges it.
3. **Propose** (monthly, `loop.yml`, `rootcause loop propose`). For each rule, its live precision on labelled breaks where it fired first, with a Wilson 95% interval and n. Under [rules-stop-rule-prereg.md](rules-stop-rule-prereg.md), a held rule is proposed to answer at a lower bound of 95% or more (73 right of 73 at the least), and an answering rule is proposed to abstain when its lower bound falls below 95%. Evidence comes only from dev-side repositories and from breaks that failed before the newest set's month, so neither part of the set the gate reads informed the change. Live labels the miner gave from its environment-error pattern do not count for the `environment` rule: the pattern is a copy of the rule's, so they agree by construction.
4. **Gate** (`rootcause loop gate`). The change is judged on the newest frozen set's test part only, never on `benchmarks/ci/test` (spent for design) and never on a set whose month the evidence reached into. Each side is the ladder's answer on a case under one set of states: the rule's recorded finding where that rule answers, the ladder's recorded model answer where it abstains. Both are in the ledger, so the gate calls no model. A case without a recorded model answer is left out and counted. `rootcause diff`'s paired comparison gives the outcome:
   - **better**: the candidate wins (sign test p < 0.05 and the interval above 0);
   - **regression**: the baseline wins the same way;
   - **insufficient**: anything else, including fewer than 2 usable cases, with the n the gap would need.

   Every reading is appended to the gate log before any pull request is opened, so each look at a test part is on record even when the pull request is closed. A second look at the same test part for the same kind of change is refused.
5. **Pull request** (`loop.yml`). `rootcause loop apply` writes the change into `triage.STATES` on a `loop/` branch, and the pull request carries the evidence table and the gate reading. Only `better` marks it ready for review; `insufficient` leaves it a draft; `regression` opens nothing. Nothing is opened either when no set is frozen, when the newest test part was already read for this kind of change (it waits for next month's set), or while an earlier loop pull request is still open.

## The floor

One look at one test part means a change can read `better` only when that part alone holds enough evidence. For a promotion, the cases that differ are those where the rule fired first and the recorded model answer and the rule's finding disagree on correctness. The sign test needs at least 6 such cases, all in the rule's favour, in one month's test part. A demotion can be read only on cases triaged while the rule was still held: once a rule answers, the ladder does not ask the model on its cases, so those have no model answer to compare with. A demotion will usually read `insufficient` and stay a draft; it is the safe direction, and the owner decides it from the evidence table.

## What is automatic, and what needs the owner

Automatic: the daily monitor, the monthly freeze and its pull request, the monthly proposal, the gate reading and its log line, and the pull request for a change.

The owner: merges each freeze pull request (a set exists only once merged), and merges or closes each loop pull request. No workflow writes main.

To run it live, the owner sets:

- Settings > Actions > General > "Allow GitHub Actions to create and approve pull requests".
- `LOOP_TOKEN`: a fine-grained token for this repository with contents and pull requests read and write. Pull requests opened with the default token do not start CI.
- `MONITOR_TOKEN`: read-only, public repositories, so the monitor watches the 111-repository panel ([live-scale.md](live-scale.md)) instead of this repository alone. Without it, the ledger grew by 8 breaks in five weeks.
- `CLAUDE_CODE_OAUTH_TOKEN`, optional, billed to a subscription: the live ladder records model answers, which the gate needs. Without it there is no model answer to compare a rule with, and every reading is `insufficient`.

## What the loop does today

On the ledger of 2026-12-09 (8 breaks, all in this repository, none with a class label), `rootcause loop propose` reports no change: every rule has n = 0. No set is frozen, so the gate has nothing to read and would report `insufficient`. That is the right answer. [live-sets.md](live-sets.md) estimates the n a month can bring and the gap it can detect: too few for months.

## The seam for a model-backed proposer

`application/loop.Proposer` is the interface a proposer implements: it reads the ledger (and could read the dev parts) and returns a `Proposal` of its own kind, such as `brief`. The gate judges it the same way, once per test part and kind. Only `RuleLifecycle`, which is free, is built. A model-backed proposer, one that drafts a brief edit or a rule from the dev parts' failures, is not: the owner's rule is zero spend. It would cost one model call per proposal, and judging a brief change would also need the candidate brief run on every test case, about $0.03 per case per run with the ladder's models ($11.41 for 351 runs in the committed sweep), since recorded answers exist only for the brief that ran.

## What a flip pull request must update

A merged flip changes `triage.STATES` on main. The tests this work added pin the states they need or derive their expectations from `STATES`, and `tests/test_rule_states.py` checks only that each state is valid. Flipping each rule in turn and running the whole suite (2026-12-09) left three older tests that assume a rule is held, which a flip pull request must update by hand:

- `one_commit_named` to answers: `tests/test_ladder.py::test_ladder_command_follows_the_rule_states_by_default` and `tests/test_surfaces.py::test_ci_triage_names_a_rule_that_fired_but_is_set_to_abstain`.
- `matrix_minority` to answers: `tests/test_rule_states.py::test_flipping_a_state_moves_the_verdict_stamps_rules_hash`, and the `image` job in `ci.yml`, whose beets example expects that rule held.

`environment` and `docs_only` flips pass the suite. The README, the demo text and `docs/rule-audit.md` describe every rule as held back, and need editing too.

## Threats

- **Label noise from one labelling function.** Every live label comes from `adapters/github_actions.label`, rules written by the same person who wrote the triage rules, and no live label is reviewed. A rule and the labeller can share a blind spot. The `environment` exclusion removes the one known circularity; others may exist, and the loop cannot see them.
- **Small n.** A rule needs 73 right of 73 to answer, and a test part of 20 cases detects only gaps above about 23 points. Most readings will be `insufficient` for a long time, and the loop says so instead of passing a change.
- **The panel was chosen by one person.** The first eight watched repositories were picked as mid-sized and active, not at random (deviation D2 in [monitor-live-prereg.md](monitor-live-prereg.md)). The other 103 come from a written rule over GitHub's most-starred repositories in six languages (D7, [live-scale.md](live-scale.md)): a rule, but not a random sample either. A rule that is precise on them may not be precise elsewhere. With few repositories, one repository's habits can decide a test part.
- **Only the ladder's recorded answers.** The gate compares states using answers recorded at triage time. Once a rule answers, the ladder stops asking the model on its cases, so a later demotion has almost no usable cases (see "The floor").
- **The panel overlaps the spent benchmark.** Six of the eight panel repositories have cases in the benchmark's held-out split, which the rule audit read rule by rule: `pytest-dev/pytest-asyncio`, `aio-libs/yarl`, `urllib3/urllib3`, `scrapy/scrapy`, `networkx/networkx` and `pydantic/pydantic`. `holoviz/panel` is a benchmark dev repository and sits on the live test side. Live cases are new runs, and benchmark runs are excluded, but the rules were shaped by failures from the same repositories. Of the 103 repositories D7 added, only `pandas-dev/pandas` is a benchmark repository.
- **Findings pool versions of the rule code.** A rule's live precision counts every break where it fired, whatever version of its code fired. The stamp's `rules_hash` cannot separate versions, because a `STATES` flip moves it too. A change to a rule's code should start its count again; today nothing enforces that.
