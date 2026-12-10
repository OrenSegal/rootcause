# rootcause triage

When CI fails, this action says whether the change under test caused the failure, and which commit. It writes the verdict and the log lines behind it to the job summary.

- The default `rules` provider is free. It needs no API key. It gives the same answer every time. When no rule fires, it says so and does not guess.
- It reads the failed run through a read-only token. It never checks out or runs the pull request's code.
- On a benchmark of 117 held-out real CI failures, the rules answered 77. The evidence and the limits are in [the rootcause repository](https://github.com/OrenSegal/rootcause/blob/main/docs/ci-benchmark.md).

## Use it

Add `.github/workflows/triage.yml`. Change `ci` to the name of your CI workflow.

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
    timeout-minutes: 15
    steps:
      - uses: OrenSegal/rootcause-triage@v1
        with:
          provider: rules
```

## Inputs

| input | default | what it does |
|---|---|---|
| `provider` | `rules` | `rules` (no key) or `anthropic` |
| `model` | `claude-opus-5-5` | model for `anthropic` |
| `budget-usd` | `0.50` | spending cap for one triage with `anthropic` |
| `anthropic-api-key` | empty | needed for `anthropic` |
| `comment` | `false` | `true` also posts the verdict on the pull request. It needs `pull-requests: write`. |
| `rootcause-version` | `0.5.0` | the `rootcause-agent` release on PyPI to run |
| `run-id`, `repository`, `pr-number`, `github-token` | from the `workflow_run` event | override only for a manual run |

The output `verdict` is the path to the verdict markdown.
