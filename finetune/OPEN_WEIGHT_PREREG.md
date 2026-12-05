# Open-weight models, single-prompt track: registration

This file is committed before any open-weight model runs on a benchmark case. No result of the run changes it. A change after the first run goes in "Deviations", with the date and the reason.

## Question

Can an open-weight model that anyone can run replace a frontier model for CI triage? Where on the size curve does a model beat the head-commit answer on single-commit cases?

## Design

```mermaid
flowchart LR
  C["117 held-out cases<br/>benchmarks/ci/test"] --> P["one prompt per case<br/>application/ci_prompt.render"]
  P --> M["each open-weight model<br/>free hosted API"]
  M --> G["the benchmark grader<br/>class + guilty commit"]
  G --> D["rootcause diff<br/>paired by case"]
```

- **Cases.** The 117 held-out cases. The same cases as `sweeps/ci-test.yaml`.
- **Prompt.** One request per case. The system text and the user text are `application/ci_prompt.SYSTEM` and `render(case)`: the same text that the fine-tuned adapters use. No tools.
- **Decoding.** Temperature 0. Up to 1024 output tokens (`ROOTCAUSE_OPENAI_MAX_TOKENS=1024`), so that a reasoning model can finish. The adapter removes `<think>` blocks before it reads the answer.
- **Repeats.** 1 run for each case and model. The free tiers limit the requests for each day. Temperature 0 makes repeats less informative.
- **Grade.** The benchmark grader. A change answer must name the guilty commit. A reply with no valid answer is a failure, not an error. A harness error (the API fails after all retries) is an error. Errors are run again before the readings.
- **Provider.** Groq free tier, at `https://api.groq.com/openai/v1`. The sweep records the provider and the date. A hosted model can change behind the same name. A later run can give different numbers.

## The models

The roster rule: open-weight text chat models on the Groq free tier on the day of the run, one for each family and size, at most 6. It includes the smallest and the largest model that Groq serves. The names go into `sweeps/open-weight-single.yaml` in a commit before the first run.

## Readings

Each reading is a `rootcause diff` verdict.

1. Each model against the head-commit answer, on all 117 cases and on the single-commit cases.
2. Each model against the commit-count rule, on all 117 cases.
3. The largest model against the smallest model (the effect of size).
4. For information only, not a comparison of models: each model next to the agentic Claude results in `results/sweeps/ci-test-2026-11-23/`. The agentic runs use tools and a different prompt. A gap between them mixes the model and the harness.

## Deviations

None yet.
