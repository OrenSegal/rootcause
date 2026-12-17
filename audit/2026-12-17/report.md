# Audit report 2026-12-17

Lens run: decision-complexity-audit only (shipreal-skills not reachable from the cloud container; see plan.md). Severity 1-4, 4 worst. 99 raw findings (not ~84) across 7 slices; after dedupe and root-cause clustering, 12 findings. No code changed.

## Verdict

The core is sound and unusually well evidenced, but the project's weakest points sit at its edges: the public demo has an unbounded-by-validation quota burn and a no-timeout subprocess, the headline README claims run ahead of the committed rows, and the one-way doors (SQLite log schema, native Anthropic path, Python >=3.14) are neither recorded nor tested against the real thing. The CI and release plumbing pins everything by hand and updates none of it (Dependabot covers only github-actions), and `monitor.yml` runs every step with write tokens. Nothing found is a live money-loss bug: model spend is capped by `model_per_day`, and the sealed-evidence rules are respected in committed files, but the guard against breaking them is convention only.

Spot-check of the original top 5 (read at the cited lines): 3 held, 2 downranked.
- A3-01 monitor.yml workflow-wide `contents: write` / `issues: write` (monitor.yml:40-43, global npm install at :74, push at :164): holds.
- A2-D7 quota taken before fetch validation (web.py:158-166): holds.
- A2-D8 `gh` via `subprocess.run` with no timeout (github_actions.py:89): holds.
- A2-D6 spoofable `x-amzn-request-context` (web.py:120-127): downranked S3 -> S2. The code does trust the header, but the docstring's premise (Lambda Web Adapter overwrites it) is the deployed topology; exploitable only off-Lambda. Daily cap still bounds it.
- A3-07 public Function URL as a money risk (variables.tf:48-52): downranked S3 -> S2. The 300/day `per_day` counter (composition.py:734) gates heuristic runs; model spend is separately capped by `model_per_day=40` x budget (composition.py:725-735). Harm is availability (DoS of the demo), not spend.
- Also checked: `git tag` is empty here, so `@v0.5.0` refs (README.md:198) are unresolvable in this checkout (tags may simply not be fetched; confirm on the remote).

## Top 10

1. **Public demo: quota burn before validation, no subprocess timeout, wide-open defaults** - S3, confirmed. A2-D7 (web.py:161-166), A2-D8 (github_actions.py:89, composition.py:751), A2-D10 (composition.py:311, cli.py:721), A3-07 (variables.tf:48-52), A2-D6 (downranked, web.py:120), A2-D16 (aws.py:44-48), A6-12 (SECURITY.md:7). Action: charge quota after fetch validates, add `timeout=` to `_gh`, document the abuse ceiling.
2. **Headline claims run ahead of committed rows** - S3, confirmed. A6-01 (README.md:25 vs ladder.md:7: 6.1-pt gap paired with the 8.5-pt gap's interval/p), A6-05 (README.md:5 "168 ... known answers" vs :218), A6-10 (README.md:43 omits Haiku 4 of 14, results/litmus/2026-11-22-rule-suite-haiku.md:5). Action: recompute with `rootcause report` and fix the three lines; this is the project's own stated rule.
3. **monitor.yml: write tokens workflow-wide, no ledger-push retry, shared concurrency group** - S3, confirmed (A3-01) / inferred (A3-14). monitor.yml:41-43, :74, :149-164, :46-53. Action: job-level permissions; isolate the ledger push in its own job.
4. **Pin and update cluster: Dependabot covers only github-actions; hand-pinned versions drift** - S3, confirmed. A3-02 (dependabot.yml:3), A3-03 (uv 0.13.1 in ~12 places), A3-04 (setup-uv two SHAs, already drifted), A3-06 (floating base images, Dockerfile:8), A3-12 (floors only, pyproject.toml:11-19), A4-01 (finetune pinned to py3.12), A4-10 (floating HF base model), A2-D13 (prices cached 2026-10-06). Action: add uv, docker, terraform, npm ecosystems to dependabot.yml; single source for the uv version.
5. **Unprovenanced one-way doors: SQLite log schema, native Anthropic wire types, Python >=3.14, AWS Lambda** - S3, confirmed absent from register / inferred harm. A1-D01 (ports.py:12, :25), A1-D02 (agent.py:195), A2-D17 + A5a-02 + A5b-D03 (sqlite_events.py:40-48), A2-D4, A6-06 (decisions.md:3), A6-07, A6-08, A3-16, A1-D03 (freeze.py:24). Action: write decision docs (below) with revisit conditions.
6. **Tests: mocks stand in for the real boundaries that carry the one-way doors** - S3, inferred. A5a-01 (test_budget_and_provider.py:52-93), A5b-D07, A5b-D10 (claude-code harness: no-op spawn plus one fixture), A5a-07, A5a-08, A5b-D05/D06, A5b-D08, A5b-D15. Action: commit one recorded real response per boundary (Anthropic, gh, claude-code stream, MCP) and replay it.
7. **Sealed-evidence guard is convention only** - S4 as filed, downranked to S3, inferred. A4-03 (freeze_ci_benchmark.py:41-42, :282: `rmtree` of benchmarks/ci/{dev,test,provenance} with no refuse-if-exists), A4-04 (leak guard only in ft_build_dataset), A5b-D02, A5a-06. Confirmed no guard; harm depends on a re-run nobody has done. Action: refuse when `labels.csv` exists unless `--force`; have the test-split guard apply to every entry point.
8. **Release and deploy artifacts are not identifiable** - S3, confirmed. A6-02 (README.md:198, docs/actions.md:8: `@v0.5.0` unresolved), A3-05 (gemini-extension.json:3 says 0.3.0 vs 0.5.0), A3-08 (ECR MUTABLE, `latest`, main.tf:10-11), A3-10 (no workflow builds or pushes images), A3-09, A3-11, A6-11 (release.md is a handoff note). Action: tag or stop advertising the tag; add a version-sync check; push images by digest.
9. **Money-path constants and retry semantics are unowned** - S3, mixed. A2-D13 (anthropic_provider.py:16-17), A1-A04 (executor.py:42, :179: retry gated on a self-declared `idempotent` flag), A1-A05 (monitor.py:30-31: alpha/power hard-coded), A5a-12, A1-C01 (two gate methods), A4-05 (model-backed scripts hard-code provider). Action: one owner and a dated staleness check for prices; record the retry trait contract.
10. **Wiring and application layers absorb policy and rendering** - S2, confirmed. A2-D1 (composition.py 1857 lines), A2-D2 (web_verdict quota/fallback in wiring), A2-D3 (vendor `anthropic.APIError` in composition.py:817), A2-D14 (cli.py 1013 lines), A1-A01 (dashboard.py in application), A1-C02, A1-S02, A2-D5, A2-D11. Action: set a size ceiling and move web/monitor wiring into their own composition modules.

## Per-lens

Counts as filed: decision 31, abstraction 21, debt 15, smell 11, complexity 8, twelvefactor 8, dependency 3, buildbuy 2.

**Decision.** Findings cluster into 5 (one-way doors), 7 (sealed evidence), 8 (release identity). Also: A5b-D14 rule-state flip tested by `setitem` not the gate; A5b-D04 only one old ledger fixture; A1-DEBT01 legacy row defaults have no removal condition.

**Abstraction.** Cluster 10 plus A1-A03 (single-conformer ports Retriever, Tracer, ApprovalPolicy), A2-D15 (Quota union with no protocol), A2-D12 (regex duplicated on purpose, tied only by a comment), A1-A02 (`strict_service` threaded through three layers), A2-D9 (gh CLI as runtime dependency).

**Debt.** A6-03 (CHANGELOG says 8 repos; docs and workflow say 111), A6-04 (CHANGELOG omits post-0.5.0 work), A6-09 (decision commit hashes unresolvable here), A4-06/A4-07 (one-shot scripts; 1388-line data-as-code), A4-13 (no tests for the scripts that produce cited numbers), A4-02, A4-08, A4-11, A4-12 (undeclared external `litmus` import via sys.path).

**Smell.** A1-S01 (process-global `CURRENT_RUN` ContextVar), A1-S02, A5a-03/A5b-D01 (tests hash regex or source text), A5a-04, A5a-05 (author repo name and run ids hard-coded), A5a-11, A5b-D11, A5b-D12.

**Complexity.** A1-C01, A1-C02, A4-07, A4-11, A2-D14: concept budget exceeded in application, finetune, and CLI; no finding is a defect.

**Twelve-factor.** Cluster 3 (A3-01, A3-14); A3-13 config mostly in env (pass, with model-id gaps); A3-15 logs and backing services pass; A2-D11 ad hoc `os.environ` reads in five places, `load_secrets` mutates global env.

**Dependency.** Cluster 4. A3-12 matters most for PyPI users of `rootcause-agent`, who do not get the lockfile.

**Buildbuy.** A2-D5 (eight providers behind one enum, several single-use) and A3-16 (hand-wired Lambda + DynamoDB for a paste page).

## Dedupe notes

Merged on shared evidence: SQLite schema (A2-D17, A5a-02, A5b-D03); native Anthropic path (A2-D4, A5a-01, A5b-D07); pins (A3-02, A3-06); legacy row defaults (A1-A02, A1-DEBT01); size (A1-C02, A1-S02); per-IP limit (A2-D6, A5b-D09). Positive findings (A1-A06 keep stats.wilson, A5b-D04 and A5b-D13 are strengths) are listed under their lens, not ranked.

## Open questions

- Does the `v0.5.0` tag exist on the remote? `git tag` is empty here (A6-02).
- Is the demo Function URL deployed? terraform is described as undeployed (A5a-09); if so, cluster 1 is latent, not live.
- Does the Lambda Web Adapter always overwrite `x-amzn-request-context` on Function URLs? Assumed from the code comment, unverified (A2-D6).
- Were A6-01's cited intervals recomputed from `results/sweeps/ci-test-2026-11-23`? Pairing mismatch checked from README text only.
- Is any other tool (finetune, mine_ci) allowed to write under `benchmarks/ci`?
- Do any replayed event logs from before an SDK bump exist (A1-D02)? Not checked.

## Proposed decision docs

1. `docs/decisions` entry: event-log persistence (SQLite schema, `user_version` refusal, BetaUsage replay, SDK version range, migration trigger).
2. Engine of record: claude-code CLI vs native Anthropic path, with the revisit condition tied to `docs/native-anthropic-prereg.md`.
3. Python >=3.14 floor and the finetune py3.12 split.
4. Public demo threat model and abuse ceiling (daily spend, DoS bound, bind address, header trust), also the content for SECURITY.md scope.
5. Dependency and pin policy: who bumps uv, base images, gh, claude-code, and how often; what Dependabot covers.
6. Release identity: tag, PyPI name `rootcause-agent`, manifest versions, image digests, rollback.
7. Sealed-set discipline: `SPLIT_SEED`, freeze-script refusal, test-split guard coverage.
8. Revisit conditions for the six existing decisions (four say "not recorded").
