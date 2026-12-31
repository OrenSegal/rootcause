# Actions

This repository ships three GitHub Actions. The root action, `OrenSegal/rootcause`, is the eval gate described in the README and is unchanged. This page covers the other two:

- `OrenSegal/rootcause/triage` says whether a failed CI run was caused by the change under test.
- `OrenSegal/rootcause/diff` compares two eval result files and fails the job on a real regression.

Both install the tool from the action's own ref, not from your repository. The examples use `@v0.5.0`; you can pin the full commit sha of that tag instead.

## Triage a failed CI run

When your CI workflow fails, this action reads the failed run's jobs, log and commits, and writes a short verdict to the job summary: what failed, whether the change under test likely caused it and which commit, and the log lines behind it. The default `rules` provider is free, needs no API key and gives the same answer every time. When no rule fires, the verdict says "No rule fired; this needs a person or a model." and does not guess.

Add this file as `.github/workflows/triage.yml`. Replace `ci` with the name of your CI workflow.

```yaml
name: triage
on:
  workflow_run:
    workflows: [ci]
    types: [completed]
permissions:
  contents: read
  actions: read
jobs:
  triage:
    if: github.event.workflow_run.conclusion == 'failure'
    runs-on: ubuntu-latest
    steps:
      - uses: OrenSegal/rootcause/triage@v0.5.0
```

A verdict looks like this:

> Job `pre-commit` failed at step `Error out on pre-commit errors`. The change under test likely caused it: commit `8c59d8c7c5` (Generate GH actions worklow lockfile). The failing log lines name files only commit 8c59d8c7c5 changed.

It is followed by the log lines it cites and a footer naming the provider and the rule that fired.

### Why `workflow_run`

The triage runs in a separate workflow, triggered when CI completes. That workflow runs in your repository's context with your token, so it can read the logs of a pull request from a fork. The action never checks out or runs the pull request's code. It only reads the run and its commits through `gh`.

### Inputs

| input | default | meaning |
|---|---|---|
| `provider` | `rules` | `rules` (no key, abstains when no rule fires), `openai-compat` (your key, any OpenAI-compatible API) or `anthropic` |
| `api-key` | | key for `openai-compat`; pass it from a secret |
| `base-url` | | OpenAI-compatible URL for `openai-compat`, ending in `/v1` |
| `anthropic-api-key` | | required for `anthropic`; pass it from a secret |
| `model` | | model id; required for `openai-compat`, `claude-opus-5-5` when empty for `anthropic` |
| `budget-usd` | `0.50` | spending cap for one triage with `anthropic`; not used by `openai-compat` |
| `comment` | `false` | `true` also posts the verdict as a pull-request comment |
| `pr-number` | the run's pull request | the pull request to comment on |
| `run-id` | the run that triggered the workflow | the failed run to triage |
| `repository` | this repository | `owner/name` of the run |
| `github-token` | `github.token` | token for the `gh` calls |

The output `verdict` is the path to the verdict markdown.

### A model's verdict with your own key

Every rule is held back today, so `rules` says what failed and abstains on the cause. For a verdict, add one secret and three inputs. Any provider with an OpenAI-compatible chat endpoint works, and so does a local server. These inputs came after 0.5.0, so pin `@main` or a commit sha until the next release:

```yaml
      - uses: OrenSegal/rootcause/triage@main
        with:
          provider: openai-compat
          base-url: https://YOUR-PROVIDER/v1
          model: YOUR-MODEL
          api-key: ${{ secrets.LLM_API_KEY }}
```

From a terminal it is two variables and two flags:

```bash
export ROOTCAUSE_OPENAI_BASE_URL=https://YOUR-PROVIDER/v1
export ROOTCAUSE_OPENAI_API_KEY=YOUR-KEY
rootcause ci-triage --repo OWNER/NAME --run RUN_ID --provider openai-compat --model YOUR-MODEL
```

What this path is and is not:

- **One request, no tools.** The model sees the failed jobs, the commits under test and up to 40 failing log lines, and replies with the class, the commit, the lines it cites and one sentence. A cited line is shown only if it is one the prompt showed.
- **Not measured on hosted models.** The benchmark figures in the README come from Claude models running the tool loop. The only graded runs of this one-request path are a 0.5B open model ([finetune/RESULTS.md](../finetune/RESULTS.md)). Treat its verdict as a lead.
- **No spend cap of its own.** `budget-usd` is not applied and no cost is recorded. The bound is one request of at most 1,024 output tokens (`ROOTCAUSE_OPENAI_MAX_TOKENS`).
- **A wrong key or URL shows in the verdict**, as the provider's error, and the step fails.

### Permissions

The default needs only `contents: read` and `actions: read`, and writes only the job summary. In a private repository, also grant `pull-requests: read`, so the action can list the pull request's commits.

To post a comment, set `comment: "true"` and grant `pull-requests: write`:

```yaml
permissions:
  contents: read
  actions: read
  pull-requests: write
```

GitHub does not fill in the pull request of a run from a fork. In that case no comment is posted and the summary says so. Each failed run posts a new comment.

### Using a model for what the rules leave

```yaml
      - uses: OrenSegal/rootcause/triage@v0.5.0
        with:
          provider: anthropic
          anthropic-api-key: ${{ secrets.ANTHROPIC_API_KEY }}
```

The rules and a model are separate runs: a model triages every failure, not only the ones the rules abstain on.

After 0.5.0, a provider that investigates with tools (`anthropic`, and the Claude Code and LangGraph providers from a terminal) also gets two more read-only tools:

- **`get_diff`**: the patch each commit under test applied, per file.
- **`failure_history`**: up to 12 earlier runs of the same workflow on the default branch, on this branch and on other branches, with the failing lines they share with this run. Only runs last updated before this run's first job failed are listed. An earlier run that was re-run after that is left out, so a later re-run cannot leak the answer.

They add read-only `gh` calls: two triages of this repository's own runs took 11 and 16 seconds to fetch. `rootcause ci-triage --no-context` turns them off, and `--context` fetches them for any provider, for example with `--record`. The `rules`, `heuristic` and `openai-compat` providers do not use them, and neither do the monitor and the web page. **No accuracy figure in this repository was measured with these tools.** Patch text comes from the change's author, so on a fork's pull request it is untrusted, as the log already is.

## Gate on an eval regression

This action compares a baseline and a candidate result file case by case. It writes the comparison to the job summary and fails the job when the baseline is better than the candidate by more than noise: the paired 95% interval lies below zero and a sign test gives p < 0.05. It works in any repository; nothing about it is specific to rootcause.

Each file is JSONL with one run per line. `cost` is optional, and a case may have several runs:

```json
{"case": "refund-policy", "passed": true, "cost": 0.012}
{"case": "address-change", "passed": false}
```

```yaml
on: pull_request
jobs:
  diff:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7
      - uses: OrenSegal/rootcause/diff@v0.5.0
        with:
          baseline: evals/main.jsonl
          candidate: evals/pr.jsonl
```

### Results from another eval harness

`rootcause diff` and this action also read these files as they are. The formats came after 0.5.0: until the next release, pin `diff@main` or a commit sha, and from a terminal start with `uvx --from git+https://github.com/OrenSegal/rootcause`. The two sides may use different formats, as long as the case ids match:

| source | pass | case | error, not scored |
|---|---|---|---|
| [Inspect AI](https://github.com/UKGovernmentBEIS/inspect_ai) log, `.eval` or `.json` | the scorer's value | sample id; epochs are repeats | a sample with an error, or scored NaN |
| [Harbor](https://github.com/harbor-framework/harbor) job directory (Terminal-Bench 2) | the reward | task name; attempts are repeats | a trial whose reward Harbor calls invalid |
| [Every Eval Ever](https://github.com/evaleval/every_eval_ever) `_samples.jsonl` | `is_correct` | `sample_id` | none: the file's verdict is used |

```bash
rootcause diff logs/main.eval:match logs/candidate.eval:match --fail-on-regression
rootcause diff jobs/main jobs/candidate --pass-at 0.5 --fail-on-regression
```

`:NAME` picks the scorer, reward or evaluation when there are several. A score between 0 and 1 needs `--pass-at`. An unfinished, failed or invalidated log is refused, because a partial result set is not a random sample of the full one.

[nanochat](https://github.com/karpathy/nanochat) tasks and any other harness that returns a pass per example need one line each: write `{"case": ..., "passed": ...}`.

### Inputs

| input | default | meaning |
|---|---|---|
| `baseline` | required | results of the baseline, relative to the workspace |
| `candidate` | required | results of the candidate |
| `intersect` | `false` | `true` drops cases present on one side only |
| `cases` | | a file of case ids, one per line, to compare only those |
| `pass-at` | | the score that counts as a pass, for results graded in fractions |
| `fail-on-regression` | `true` | `false` reports without failing the job |

The output `diff` is the path to the comparison markdown.

### Permissions

`contents: read` is enough; add `permissions: {contents: read}` to the workflow to say so. The action reads the two files and writes the job summary.
