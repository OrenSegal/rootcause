# The brief loop

`rootcause loop brief` edits the agent's instructions overnight, one line at a time. A new line stays only if a paired test shows that it helps, and a deletion only if the test rules out a real loss. It is built and tested with a fake agent. **It has not been run with a model yet.**

```mermaid
flowchart LR
  F["failures of the<br/>current brief"] --> P["propose one edit<br/>to one rule line"]
  P --> R["run both briefs<br/>on the tuning cases"]
  R --> D{"shown to<br/>be better?"}
  D -->|yes| K[keep]
  D -->|no| U[put back]
  K --> F
  U --> F
  K -.->|"95% passed, 20 rounds,<br/>or budget"| H["first against last brief,<br/>final cases, once"]
```

## Why the usual keep rule fails

The common advice is to keep a change when the pass rate goes up. On this repository's own runs, that rule keeps bad changes. `uv run python scripts/keep_rule_check.py` recomputes this section from committed rows and calls no model.

**Replay.** Earlier mutation runs altered the brief on purpose: a rule inverted, given a wrong fact, cut short or deleted. Each one is replayed here as if a loop had proposed it.

| change | briefs | kept by "the pass rate went up" | this loop could keep | this loop kept |
|---|---|---|---|---|
| rule inverted, wrong or cut | 29 | 8 | 5 | 0 |
| one rule deleted | 34 | 8 | 0 | 0 |

This shows that the usual rule fails. It does not show that this loop's rule works: the runs have 8 or 25 cases, so even a perfect brief would have been kept in only 5 of the 63. The evidence for this loop's rule is the simulation below and one change known to help: the line that asks for the guilty commit's id. On the 51 tuning cases it gains 15.7 points (3.9 to 27.5), 10 cases better and 2 worse, p = 0.039, and the loop keeps it.

**Simulation.** 51 cases drawn from the held-out Haiku runs, each with its own pass rate:

| runs per case | edit that does nothing: 'went up' keeps it | the loop keeps it | ...at least once in 20 rounds | real +12.5 points: the loop keeps it | harmless deletion kept | deletion that costs the same kept |
|---|---|---|---|---|---|---|
| 1 | 43% | 0.8% | 14% | 29% | 54% | 1.4% |
| 2 | 45% | 1.6% | 28% | 34% | 80% | 1.0% |
| 3 | 47% | 1.3% | 23% | 40% | 90% | 1.0% |

- Keeping whatever scores higher is close to a coin flip on an edit that does nothing. Over 20 rounds it is certain to keep some.
- This loop keeps such an edit about 1 round in 100. Over a 20-round night it still keeps at least one 14% to 28% of the time. That is what the final cases are for.
- The price is missed gains. At 51 cases the loop misses a real gain of 12.5 points about 7 times in 10 per try. More cases fix that. More repeats help less: three runs per case only take the 29% to 40%.

## The keep rule

`decide` in [`application/brief_loop.py`](../src/rootcause/application/brief_loop.py) keeps an edit when all of these hold:

1. **An added or rewritten rule is better** by the paired rule of `rootcause diff`: the 95% interval of the gap is above zero and the sign test gives p < 0.05. That takes 6 improved cases at the least, with none worse.
2. **A deleted rule holds.** The interval rules out a loss of 10 points, on at least 35 cases. With fewer, a loss that size could be there without showing up in any case.
3. **Neither kind of failure pays for the other.** The commit under test caused some of the failures and not the rest. Blaming the commit every time would win the cases a change caused and lose the rest. An edit that costs either kind more than 10 points goes back.
4. **The answers do not hedge.** The grader accepts an answer that cites every id ([evidence-precision-posthoc.md](../results/evidence-precision-posthoc.md)), so "cite every commit" would raise the score and help nobody. An edit goes back when ids cited per answer grow by more than half, or when answers that name two or more deploys grow by more than 10 points. In the committed Haiku runs on the held-out cases these sit at 7.6 to 8.9 ids and 1% to 9%.

Checks 3 and 4 run again on the final cases, first brief against last, since small steps can add up. They cover the two ways to game this grader that are known. The loop can find others, so the final read also writes `pairs.md`: ten final cases drawn at random, each with the first and the last brief's answer, unlabelled and in random order. Pick the better one of each, then open `pairs-key.json`.

## What is locked

- **The proposer can only hand back an edit.** It is one model call with one tool, `propose_edit`, and no file access. It sees the rules, the failed answers with the steps behind them and the check each one failed, and earlier rounds. It never sees the truth. The loop writes the files, and it never writes the starting brief.
- **An edit is one rule line.** A new rule that names a tuning case's id, service or deciding evidence is refused before anything runs, since that is an answer key and not an instruction.
- **The spec, cases, starting brief and grader are hashed** when a loop starts. A loop resumed with any of them changed is refused.
- **The final cases are read once.** Each read is logged in `results/loops/final-looks.jsonl` before it starts, and a second loop of the same mode on any of those cases is refused.
- **A round with missing runs is not judged.** Harness errors are retried. If some remain, the loop stops, and the same command picks up from there.

## Using it

```bash
uv run rootcause loop failures results/sweeps/ci-dev-pilot-2026-11-23:haiku-5.5-high   # free
uv run rootcause loop brief sweeps/brief-loop-ci.yaml --dry-run                        # free
uv run rootcause loop brief sweeps/brief-loop-ci.yaml --concurrency 4                  # calls models
```

Start with `failures`. It lists every failed run of a finished sweep, grouped by the check it failed, with what the agent said and the steps it took. On the sweep above, 7 of 11 failures blame the change and do not cite the guilty commit. In all 7 the agent had listed the commits first, so the brief has to ask for the citation, not for more looking.

`mode: prune` in the loop file asks the opposite question: which rules does the agent no longer need? It tries deleting each rule in turn, with no proposer model. Use it when the model changes.

The result is `better`, `holds` (no worse, which is enough for a shorter brief), `regression`, `insufficient` or `unchanged`. `brief.md` and `report.md` in the loop's directory hold the brief and the evidence. Nothing in the repository changes until a person copies the brief over.

## The first run

`sweeps/brief-loop-ci.yaml` gives the loop a problem with a known answer. It starts Haiku 5.5 from the brief without the commit line, which is worth 15.7 points on the tuning cases and 12.5 on the final ones, and does not say so. If the loop finds an edit that does as much, it works on a problem of this kind. If it finds none, that says little, since one good proposal is missed about 7 times in 10.

It is capped at $35 at list price. A round is 102 runs, about $1.09 at the cost of the committed runs on these cases, and the final read is 702 runs, about $7.50. Through a Claude subscription nothing is billed per call, but the runs use its limits.

## Limits

- **No final set is unread today.** The 117 held-out cases are spent for design ([live-sets.md](live-sets.md)): the rule audit read them. The first run uses them to test the loop, and its result is exploratory. A brief that ships needs a frozen live set, and none exists yet.
- **Five held-back cases are not enough.** With five, even five of five improving gives p = 0.06, so the loop reports `insufficient`.
- **The tuning score flatters the brief.** Edits are chosen on those cases. Only the final read counts.
- **The leak check matches names.** A rule can still describe one case without naming it.
- **The simulation understates noise.** It takes 0 to 3 passes of 3 as each case's true rate.

## Against the usual recipe

The loop follows a common recipe for agent evals. Where each step lives:

| step | here |
|---|---|
| Read past runs with their steps, and name the failures | `rootcause loop failures` |
| Collect about 20 real cases with answers | 168 failed CI runs ([ci-benchmark.md](ci-benchmark.md)), 41 scripted incidents |
| Keep answers where the agent cannot read them | cases are staged without their truth (`adapters/claude_code.stage_case`) |
| Grade pass or fail, not 1 to 5 | `application/evals.py` |
| Lock the cases and the grader, change one line, fix the most common failure first | `rootcause loop brief` |
| Stop at 95% or 20 rounds, then read the held-back cases once | `target`, `max_rounds` and `final` in the loop file |
| Put cost and speed next to the score | the loop's report, and `report.md` in each round's directory |
| Compare old and new answers blind | `pairs.md`, picked by a person |
| Delete rules a newer model does not need | `mode: prune` |

Where it departs, and why:

| the recipe | here | why |
|---|---|---|
| Keep a change when the pass rate goes up | keep it when a paired test shows a gain | an edit that does nothing passes the first rule 43% of the time and this one 0.8% (simulated, 51 cases) |
| Run each case three times | once per round, three times in the final read | three runs cost three times as much and take the chance of keeping a real gain from 29% to 40% |
| Hold back five unread cases | 117, which an earlier audit has read | five cannot show a gain: five of five improving gives p = 0.06 |
| Let another model judge | no model judges | the grader compares with a known answer in code. A judge would read only the explanation, and first needs a person's picks to be checked against; `pairs.md` collects those |

What is still missing:

- **A model run.** Everything above is tested with a fake agent.
- **Hard cases.** The recipe asks for a third. The model the first run tunes fails 11 of its 51 tuning cases, 22%.
- **Labels checked by hand.** The blind sheet in [`audit/`](../audit/README.md) is empty. It needs someone other than the author of the labelling rules.
- **Deleting tools.** `prune` deletes rules of the brief. The agent's tools are fixed.
