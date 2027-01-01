# Spec draft: the kit adapter

Status: draft, 2026-12-31. Nothing here is built. Each section names the code it would reuse and
what is missing.

## The question

Can someone else's agent get the three answers this repository got for its own, without importing
this repository's types?

1. **Power.** How large a change can my eval set detect?
2. **Mutation.** If I break my prompt on purpose, does my eval notice?
3. **Gate.** Is this change better, and have I already looked at this test set?

Today only the first half of the third works on outside results: `rootcause diff` reads a plain
JSONL file. The rest reads sweep rows, scenarios and diagnoses.

## The contract

The kit needs one thing from an outside agent: a results file. A command that produces that file on
request is optional and unlocks more.

### Level 0: a results file

JSONL, one run per line. Only `case` and `passed` are required.

```json
{"case": "ticket-0412", "passed": true, "variant": "baseline", "rep": 0, "cost": 0.012,
 "error": false, "stratum": "refund", "guards": {"cited": 3.0}}
```

| field | meaning |
|---|---|
| `case` | case id. The kit never reads the case or its answer key. |
| `passed` | the owner's grader said pass. |
| `variant` | which prompt produced the run. One file can hold a baseline and its mutants. |
| `rep` | repeat index, so a missing run can be told from a failed one. |
| `cost` | spend in dollars. Counts toward cost per solved case even when the run failed. |
| `error` | harness failure (crash, timeout, wrong model). Never counted as a wrong answer. |
| `stratum` | a class of case. The gate refuses a gain that one class paid for. |
| `guards` | numbers that should not grow with the score, for example ids cited per answer. |

`case`, `passed`, `cost` and `error` exist today in `RunRecord`
(`src/rootcause/application/diff.py:32`). The first change renames its `truth_class` field to
`stratum`, a free string. Files that say `truth_class` still load, new files are written with
`stratum`, and `diff --class` still takes `change` or `not_change`. `variant`, `rep` and `guards`
are new. A file with no `variant` is one variant. A record with no `rep` takes its order of
appearance within its case, as today.

### Level 1: a run command

One executable, called once per prompt and repeat:

```bash
your-runner --prompt PROMPT_FILE --cases CASES_FILE --rep N --out RESULTS_FILE
```

It runs the agent with that prompt on the listed case ids, grades each run with its own grader and
writes the records above without `variant` and `rep`. The kit adds those.

- The kit calls it with an argument list, never through a shell, with a timeout. A timeout or a
  non-zero exit marks every case of that call as an error.
- Variants are interleaved inside each repeat, as `run_sweep` does, so a rate limit or the time of
  day does not land on one prompt.
- A call whose output file already has a record without `error` for every case is skipped, so a
  stopped job resumes and a failed call runs again.
- The kit cannot cap spend inside someone else's process. `--max-usd` is checked between calls from
  the reported `cost`, so a job overshoots by at most one call.

A subprocess, not a Python protocol: the outside agent need not be Python, and this package needs
Python 3.14, which `uvx` supplies in its own environment.

## Commands

A `rootcause kit` group. Level 0 commands read files and call no model.

### `kit power RESULTS [--gap 5]`

Reads one variant with at least two repeats per case. Reports:

- cases, runs per case, and how many cases pass every run (only those can show a mutant kill);
- the smallest paired gap this set detects 80% of the time, and the cases a `--gap` would need;
- how often "keep it if the pass rate went up" keeps an edit that does nothing, against the paired
  rule. In this repository's simulation on 51 cases at two runs each that is 45% against 1.6%
  (`docs/brief-loop.md`).

With one file there is no pair, so the spread comes from each case's own pass rate under "no
change". The report says that observed rates understate run-to-run noise.

Reuses `mde80` and `n_for_mde` (`application/stats.py:124`) and the simulation in
`scripts/keep_rule_check.py`. Missing: the simulation lives in a script and must move into the
application layer.

### `kit mutate`

- `make PROMPT --out DIR`: writes one broken copy per rule line and a `mutants.json` in litmus's
  format (name, operator, site). A rule line is one that starts with `- `, as in `rules`; other
  lines are left alone. Built in: delete one line. Reuses `rules` and `apply_edit`
  (`application/brief_loop.py:94`). Inverted rules and wrong facts come from litmus.
- `run --adapter CMD --baseline RESULTS --mutants DIR --out RESULTS --repeats 3 --max-usd X`:
  Level 1. Runs each mutant only on cases the baseline passed every time, and writes one results
  file with a variant per mutant. The other cases cannot show a kill.
- `score --baseline RESULTS --mutants RESULTS`: Level 0. The kill table and "k of n killed", with
  each mutant killed, survived, inconclusive or not run, and the list of rule lines no case defends.

Default kill rule: the k-of-n rule registered on 2026-12-05 (`kills_k_of_n`,
`application/mutation.py:75`): a case is stable when the baseline ran it at least three times and
passed every time, and a mutant dies on it at two failures. Missing: both kill functions take
sweep `Row`s but read only four fields of them, so they should take records.

### `kit gate A B --set NAME --looks FILE [--kind prompt]`

`rootcause diff`, plus three things:

- **A looks file.** Before it reads the results, the gate appends a line: set name, a hash of the
  case ids, the kind of change, the time. A second look at the same set for the same kind is refused.
- **Gaming checks.** A gain reads `regression` when one stratum lost more than 10 points to pay
  for it, or when a guard grew past its limit, as `final_verdict` does today. The default limit is
  1.5 times the baseline's value (`MAX_CITED_GROWTH`, `application/brief_loop.py`).
  `--guard NAME=+0.10` sets an absolute limit instead, which is how the existing hedging check
  works.
- **Four verdicts and exit codes.** `better` and `holds` exit 0, `regression` exits 1, and
  `insufficient` exits 3 and names the cases it would need. Bad input and a refused second look
  exit 2, as `diff` does for bad input today.

Reuses `compare` (`application/diff.py:120`), `holds`, `gamed` and `final_verdict`
(`application/brief_loop.py:222`) and the `FinalLook` line (`composition.py:1953`). Missing:
`gamed` names this repository's two classes and two guards; it should read `stratum` and `guards`.

A limit to state on the page: the gate reads files, so nothing stops someone running the test set
ten times and handing in the best file. The looks file records what the gate saw. Nothing in this
version closes that.

### `kit check --adapter CMD --cases FILE`

Runs two cases twice with the real prompt and once with an emptied one. Fails on a malformed record
or a missing case. Warns when the emptied prompt changes nothing: the runner probably ignores
`--prompt`.

## Not in the first version

- **The keep-or-revert loop over an outside agent.** `rootcause loop brief` has not run with a model
  here yet. It should work at home before it is offered elsewhere.
- **The live monitor.** It needs a source of truth that arrives later, which is different for every
  agent.
- **Reading Inspect logs or OTel traces.** Worth doing when an outside user asks. The log format was
  not checked for this draft.
- **Prompts spread over several files or built in code.** One text file, one rule per line.

## Order of work

One change per pull request, each with a test that fails without it. No step calls a model: the
tests use a fake runner.

1. `RunRecord` renames `truth_class` to `stratum` and gains `variant`, `rep` and `guards`.
   `diff --class` output is unchanged.
2. The kill rules take records. The committed runs still give 0 of 12, 2 of 14, 4 of 14 and 1 of 10.
3. `kit gate` and the looks file.
4. `kit power`.
5. The run command, `kit check`, `kit mutate make` and `kit mutate run`.
6. This repository's own agent as a runner, and one toy agent outside the package.

## Done when

- **Same numbers.** The committed mutation scores and `diff` reports come out unchanged through the
  file interface.
- **An outsider can use it.** The toy agent gets a power report, a kill table and a gate verdict
  from a runner of 30 lines or fewer, with no import from `rootcause`.

## Open decisions

1. **Litmus.** `kit mutate make` deletes lines and nothing else. Inverting a rule and planting a
   wrong fact live in litmus. Either the kit depends on litmus, or it copies those operators, or
   mutation stays split across two installs. Lean: stay split for now. `mutate run` and `score`
   already read a litmus mutant directory, so nothing is blocked.
2. **Name.** A `kit` group inside `rootcause-agent` now, or a package of its own. A group is cheaper
   and can be split out once an outside user exists.
3. **`composition.py`.** It is 2,185 lines. The kit wiring adds to it unless the layer contract
   allows a second wiring module. Lean: add to it, and split the file in a change of its own.
