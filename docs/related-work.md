# Related work: has someone already labelled CI failures as change-caused or not, with held-out repositories?

**Verdict: none of the four sources checked does both.** None releases a per-failure label that says "the change under test caused this" against "something else did", and none evaluates on repositories held out from tuning.

The closest is **arXiv 2602.02307, "Understanding and Detecting Flaky Builds in GitHub Actions"** (Ge and Zhang, 2026). It labels failed jobs as flaky or not from re-run outcomes, which is the same signal that produced 37 of this benchmark's 60 `not_change` cases. So the `not_change` half of this benchmark is not a new idea, and the re-run mining method is not new either. What remains different from that paper: it has no "which commit is guilty" truth, its non-flaky class is "the re-run failed again" and not "a commit under test caused it", it is Java, its dataset is available on request only, and what its project page shows of the detector is tuned and reported per project. That last point is from the project page; the paper text could not be read from this session.

The second overlap is **BugSwarm**. Every artifact carries `reproducibility_status.status` with a `Flaky` value and a `classification` of the fix as build, code or test. Neither is a change-caused label: `Flaky` describes whether BugSwarm's own reproduction was stable, and `classification` is the share of changed files of each kind in the fail-to-pass diff. BugSwarm has no data split.

Limits of this check: four sources were asked for and four were checked. This is not a literature survey. Work on intermittent or "brown" job failures in industrial CI (Mozilla, Ubisoft, TELUS) is the most likely place for a closer match and was not read; see [Not checked](#not-checked).

For reference, the data card of this benchmark ([`benchmarks/ci/README.md`](../benchmarks/ci/README.md)) says: "168 failed GitHub Actions runs on pull requests from 55 public Python repositories", with truth `change` (citing the guilty commit) or `not_change`, and "The split is by repository, so no repository is in both."

## Comparison

"Verified" below means read from a file in this session. Anything else is marked.

| | BugSwarm | GitBug-Java (built with GitBug-Actions) | CI-Repair-Bench | arXiv 2602.02307 (flaky builds) |
|---|---|---|---|---|
| Unit of a case | A fail-pass pair of CI jobs (`failed_job`, `passed_job`) packaged as a Docker image | A bug-fix commit and its parent (`commit_hash`, `previous_commit_hash`) with test results from local GitHub Actions runs | A failing commit (`sha_fail`) with its workflow and logs, and a later passing commit (`sha_success`) | A failed GitHub Actions job, flaky or not by re-run outcome (paper, not read); the public table lists flaky failures by run id |
| Labels (field names and values as released) | `classification.build` / `.code` / `.test`, each `Yes`, `No`, `Partial` or `NA`; `classification.exceptions` (list); `reproducibility_status.status`: `Reproducible`, `Unreproducible`, `Flaky`, `Broken`; `stability` (for example `5/5`); `reproduce_attempts`, `reproduce_successes`, `reproduced`, `is_error_pass`, `match`, `filtered_reason` | `strategy`: `PASS_PASS` (192) or `FAIL_PASS` (7); `change_type`: `SOURCE_ONLY` (161) or `MIXED` (38); `bug_patch`, `test_patch`, `non_code_patch`, `actions_runs`, `issues` | Harness reads `id`, `repo_name`, `repo_owner`, `head_branch`, `sha_fail`, `sha_success`, `logs`, `workflow`, `workflow_path`, `diff`. Twelve error categories assigned by an LLM prompt (list below). Label file not read | Project page table columns: Failure Category, Repository, Run ID, Root Cause, Analysis, Mitigation, Screenshots. 15 failure categories. The flaky / non-flaky job label file is not public |
| Size | Unknown from the files read; the live dataset was not reachable | 199 bugs in 55 repository files (verified by counting) | 567 instances per the arXiv listing; repository count is reported as 103, 105, 145 or 101 depending on the source (see below) | Page states 294 flaky failure cases in 15 categories; paper abstract (search snippet) says 1,960 Java projects |
| Languages / CI | `lang` (sample: Java); `ci_service`: `travis` or `github` | Java; GitHub Actions run locally | Python only (`config.example.yaml`); GitHub Actions, re-executed on GitHub | Java; GitHub Actions |
| Change-caused vs not-caused label? | No. `Flaky` is about reproduction stability, and pairs that do not reproduce are filtered, so non-change failures are mostly excluded, not labelled | No. Flaky bug-fixes are discarded (`filter_bugs.py` writes `non-flaky.json` and `flaky.json`; only non-flaky are kept) | No. Every instance is assumed repairable by a code patch. Transient causes appear only as examples inside categories ("Network errors during package download", "Flaky test timeouts") | Partly. Flaky vs non-flaky from re-runs overlaps `not_change` vs `change`, but non-flaky means "failed again on re-run", which also covers persistent non-change breaks |
| Names the guilty commit? | No. It records `failed_job.trigger_sha` and `passed_job.trigger_sha`; the failing commit is not asserted to be the cause | No. It names the fixing commit and its parent; the bug may have been introduced any time earlier | No. `sha_fail` is the failing commit, with no claim about which commit broke it | No, as far as the page shows |
| Split by repository / held-out repos? | No split in the schema or tooling | No split | One split, `test`, with no dev set | Not held-out as far as the page shows: "Each model was tuned independently per project" and results are "on a per-project basis" over 10 repositories. Paper not read |
| Lacks, relative to this benchmark | Change vs not-change truth; guilty commit; any split; not PR-run based | Any failure-cause label; any non-change case; Python; real CI runs (tests are re-run locally); split | Non-change cases as a class; guilty commit; dev/test split by repository | Guilty commit; a change-caused class; Python; public labels; held-out repositories |
| Has, that this benchmark lacks | Executable reproduction of both jobs in Docker with a measured stability figure; Travis and GitHub; continuous growth | Executable reproduction, five-run flakiness filtering by default, test-level results per run, linked issues | Outcome verified by re-running the real workflow; a 12-way failure taxonomy; about three times as many cases | Scale (thousands of projects in the study); a 15-way taxonomy of flaky failures with written root cause and mitigation per case; a trained detector |

This benchmark's labels were proposed by the author's own rules, the review was not blind, and nothing was re-executed (all stated in its data card). BugSwarm, GitBug-Java and CI-Repair-Bench each verify by execution. That is a real weakness of this benchmark against all three, separate from the labelling question.

## BugSwarm

**Read:** `github.com/BugSwarm/bugswarm` at commit `2b276ac5c475bcc71c9d62384943206c7768408f`:

- `database/database/schema/artifact_schema.py` and `common_schema.py` (the artifact schema and its enums)
- `pair-classifier/README.md` (how `classification` is computed)
- `github-reproducer/packager.py` (how `stability` and `reproducibility_status` are computed)
- `github-reproducer/reproduced_results_analyzer.py`
- `tests/common/database-api/artifact-gwtbootstrap3-gwtbootstrap3-92837490.json` (one real artifact record used as a test fixture)

Also cloned: `BugSwarm/common` (`b65d878`), `BugSwarm/client` (`d927fd0`), `BugSwarm/CI-Bench` (`ebfc74c`).

**Not reached:** the dataset itself. Artifact records are served from bugswarm.org through an API, and that host was not reachable from this session. `BugSwarm/dataset` and `BugSwarm/database` do not clone anonymously. The mongo dump in the repository (`database/dump/bugswarm/`) holds only `minedProjects` and `accounts`. So the field names and allowed values are verified from the schema and one fixture record; the distribution of values across the dataset is not.

**Field-level evidence:**

- `classification` is a dict with `build`, `code`, `test` (each one of `Yes`, `No`, `Partial`, `NA`) and `exceptions` (list of strings). The classifier README defines each as a ratio: number of build (or test, or code) files changed divided by total files changed between the failed and passed commits; `Yes` at 1, `No` at 0, `Partial` in between. It describes what the fix touched. It does not say what caused the failure. A pair whose fix touched only code files is strong evidence the failure was change-related, and this benchmark's own first mining pass used the same idea ("proposed a label from what the fix touched"). BugSwarm stops at the file-kind ratio and does not turn it into a cause label.
- `reproducibility_status.status` allows `Reproducible`, `Unreproducible`, `Flaky`, `Broken`. In `packager.py`: `Reproducible` when `reproduce_successes == reproduce_attempts`, `Flaky` when `0 < reproduce_successes < reproduce_attempts`, otherwise `Unreproducible`. `stability` is the string `successes/attempts`. A "success" is a reproduction whose result matched the original log. So `Flaky` means BugSwarm's re-execution of the pair in Docker did not always match the historical outcome. That is related to, but not the same as, "the original CI failure was transient". By inference from that code, not from data: a failure caused by a network outage on the day would more likely come out `Unreproducible` and be dropped than be kept as `Flaky`.
- `failed_job` and `passed_job` each carry `trigger_sha`, `base_sha`, `build_id`, `job_id`, `failed_tests`, `num_tests_failed`, `num_tests_run`. There is no culprit field.
- `is_error_pass` (bool), `match` (int), `filtered_reason`, `pr_num`, `ci_service` (`travis` or `github`), `status` (`candidate`, `active`, `deprecated`) are present. No field assigns an artifact to a train, dev or test set.

**`BugSwarm/CI-Bench`** is a separate thing that shares part of the name in question 3: a harness for running repair, test-generation and localization tools (SWE-agent, Agentless, AutoCodeRover) on BugSwarm artifacts. Its README was read. It adds no failure-cause labels.

**Fair statement of overlap:** BugSwarm's schema has flakiness as a per-artifact attribute and a build/code/test breakdown of the fix. A reader could derive a rough change vs not-change proxy from `classification` plus `stability`. Nobody is handed that label, and the mining design (keep pairs that reproduce) removes most non-change failures before release.

## GitBug-Actions and GitBug-Java

**Read:**

- `github.com/gitbugactions/gitbug-java` at commit `fe986fb7919be62c2a6f611ee16659e849646798`: all 55 files under `data/bugs/*.json` (one JSON object per line), parsed and counted.
- `github.com/gitbugactions/gitbugactions` at commit `7a528d1d2b1adb825b9f6dfa328eb02ba9fe54da`: `README.md`, `filter_bugs.py`, and the strategy names in `test/integration_tests/`.

GitBug-Actions is the tool; GitBug-Java is the dataset built with it. No repository named `gitbugactions/gitbug-actions` was found; the tool lives at `gitbugactions/gitbugactions`.

**Field-level evidence (GitBug-Java, verified over all 199 records):**

- Keys on every record: `repository`, `language`, `clone_url`, `collection_timestamp`, `commit_hash`, `commit_message`, `commit_timestamp`, `previous_commit_hash`, `previous_commit_message`, `previous_commit_timestamp`, `time_to_patch`, `bug_patch`, `bug_patch_file_extensions`, `test_patch`, `test_patch_file_extensions`, `non_code_patch`, `non_code_patch_file_extensions`, `change_type`, `actions_runs`, `strategy`, `issues`.
- `language` is `java` on all 199. `strategy` is `PASS_PASS` on 192 and `FAIL_PASS` on 7. `change_type` is `SOURCE_ONLY` on 161 and `MIXED` on 38.
- `actions_runs` holds per-run test results (`failed`, and a `tests` list with `classname`, `name`, `time`, `results`).
- The tool's tests also name strategies `FAIL_FAIL` and `FAIL_PASS_BUILD`; neither appears in GitBug-Java.

**What the labels mean:** `strategy` is the test outcome before and after the fix when run locally. `PASS_PASS` means the parent commit passed its own tests and failed only once the fix's new tests were added, so in 192 of 199 cases the original CI run was green. These are bugs found by later tests, not CI failures. There is no failure-cause label because there is, mostly, no CI failure.

**Flakiness:** `filter_bugs.py` runs each candidate several times (`n_executions`, default 5), classifies it `FLAKY` if any run differs, and writes `non-flaky.json` and `flaky.json`. The README says the output is "a list of non-flaky bug-fixes". The released dataset is the non-flaky side only. Flaky cases are a discard pile, not a labelled class.

**Split:** none.

**Overlap with this benchmark:** small. It is a program-repair dataset. It is the wrong comparison for a triage benchmark, and saying "unlike GitBug-Java, we label cause" would be knocking down something it never tried to do.

## CI-Repair-Bench

**Which artifact this is.** Several things answer to the name:

1. **CI-Repair-Bench**, arXiv 2604.27148, "CI-Repair-Bench: A Repository-Aware Benchmark for Automated Patch Validation via CI Workflows", by Rabeya Khatun Muna, Md Nakhla Rafi and Tse-Hsun (Peter) Chen. Title, authors and the "567 CI failure instances from 103 repositories" figure come from web search results for the arXiv listing; the paper itself was not read (arxiv.org unreachable). This is the artifact covered here.
2. Its code, in two near-identical GitHub repositories: `CI-Repair/CI-Repair-bench` (commit `276233e587452ec523c57f3e1b19b5a47947a108`, dated 2026-01-25) and `RabeyaMuna/CI-REPAIR-BENCH` (commit `938310f45d5b76dfed56e2cfd7be344aed5b3de1`, dated 2026-04-28). Both were cloned and read.
3. Its data, on Hugging Face as `ci-benchmark-user/ci-repair-bench`, file `ci_repair_dataset.parquet`, split `test` (names taken from `baselines/main.py` and `benchmark.py`). **Not read:** huggingface.co was unreachable.
4. **JetBrains Long Code Arena "CI builds repair"** (`JetBrains-Research/lca-ci-builds-repair` on Hugging Face; harness in `JetBrains-Research/lca-baselines` under `ci-builds-repair/`, read at commit `5b1b5640dda26f405be409413bbda00a0b7b549e`). CI-Repair-Bench's harness is derived from it: same file names (`benchmark.py`, `benchmark_utils.py`, `run_benchmark.py`), the same output files (`jobs_ids.jsonl`, `jobs_results.jsonl`), and its `config.example.yaml` still opens with the comment "Long Code Arena CI Builds Repair". The LCA harness reads `id`, `repo_name`, `repo_owner`, `sha_fail`, `workflow`, `diff`, `difficulty`, split `test`, Python only. Its dataset file was not read either.
5. `BugSwarm/CI-Bench` (see the BugSwarm section) and a second Hugging Face listing, `awdadaw/ci-repair-bench`, seen only as a search result.

**Size is not settled.** 567 instances is consistent across the arXiv listing and the README of `RabeyaMuna/ci-repair-memory` (commit `1feae2c`). The repository count is not: 103 (arXiv listing, via search), 105 (Hugging Face card, via search snippet), "145 unique repositories" (`ci-repair-memory` README, read), and 565 instances from 101 repositories as cited by a later paper (RETRACE, arXiv 2610.04658, via search snippet). A baseline output file in the repository, `baselines/results/gpt-4o-mini_bm25/log_details.json`, has 559 entries; that is one run's output, not the dataset.

**Field-level evidence (from code, not from the parquet):**

- `benchmark_functions.py` and `baselines/main.py` read `id`, `repo_name`, `repo_owner`, `head_branch`, `sha_fail`, `sha_success`, `logs`, `workflow`, `workflow_path`, `diff`.
- The 12 categories are defined in the prompt in `scripts/verify_types.py`: Code Formatting, Code Linting, Configuration Error, Environment Error, Syntax Error, Dependency Issues, Package Installation Error, Runtime Error, Test Failure, Assertion Error, Documentation or Docstring Error, Type Checking Error. The script asks an LLM to map each failure to these (`error_category`, `error_subcategory`), and writes to a file named `ci_failure_error_types_deepseek.jsonl`. So the category labels are model-assigned. `ci-repair-memory` also contains an `annotation/` directory with two annotators' CSV files; whether the released categories were human-checked was not established.
- No category is "not caused by the change". "Network errors during package download" is an example under Package Installation Error, and "Flaky test timeouts" is an example under Test Failure. A transient failure, if one is in the set, sits inside a repair category.

**Task and split:** given a failing commit and logs, produce a patch; success is the real workflow going from failure to pass on re-execution. One split named `test`. No dev set and no partition of repositories.

**Overlap with this benchmark:** same raw material (failed GitHub Actions runs in Python repositories, logs, a later green commit) and a larger set. Different question: it asks "can you fix it" and presumes a code fix exists; this benchmark asks "should anyone be fixing code at all". A case where the right action is "re-run" has no place in CI-Repair-Bench's scoring.

## arXiv 2602.02307: Understanding and Detecting Flaky Builds in GitHub Actions

**What it is:** a paper by Wenhao Ge and Chen Zhang, submitted 2 February 2026. Identified through web search results for the arXiv listing. Per those snippets: an empirical study of flaky builds in GitHub Actions using re-run data from 1,960 open-source Java projects; 3.2% of builds are re-run and 67.73% of re-run builds are flaky; flaky builds are defined, following prior work, as builds whose outcome changes after a re-run with no code change; the authors propose a machine-learning detector for flaky failures at the job level; they describe releasing a large CI build dataset from 1,960 Java projects and a curated flaky-failure dataset from 10 projects.

**Not read:** the paper (arxiv.org unreachable from this session; only search snippets were available). Everything in the paragraph above is from snippets and should be checked against the PDF before it is cited.

**Read:** the project page source, `github.com/flaky-build/flaky-build.github.io` at commit `405b4fca39fa5b772fca102bba628c6a683a89a7`, file `index.html`.

**Field-level evidence from the page:**

- One table of flaky failures with columns Failure Category, Repository, Run ID, Root Cause, Analysis, Mitigation, Screenshots. The page's note says "This table contains 294 failure cases across 15 categories." A parse of the HTML found 279 rows carrying a run id, from 116 repositories; the difference from 294 was not resolved (rowspans or rows without an id).
- The 15 categories (listed here in no particular order): Network Fluctuation, Dependency Resolution Issue, API Service Unavailable, Git Repository Errors, External Environment Inconsistency, Cache Errors, File System Interaction Error, Concurrency Issue, Execution Crash, Memory Limit, Compilation Error, Static Analysis Error, Code Logic Errors, Plugin/Tool Errors, Build Script Errors.
- Every row in that table is a flaky failure. The non-flaky failures the detector is trained against are not on the page.
- Data availability, quoted: "Due to the large file size, our complete dataset of build failures and feature annotations is available upon request." Code is linked on anonymous.4open.science (three links: CI reproducer, feature extractor, models); those were not opened.
- Detector evaluation, quoted: "We performed extensive hyperparameter optimization across 10 repositories", "Hyperparameter search was conducted over 500 iterations using 5-fold cross-validation across diverse repositories. Each model was tuned independently per project to account for project-specific characteristics", and a results table "on a per-project basis". This reads as within-project evaluation. Whether the paper also reports a cross-project experiment is unknown.
- The page has commented-out placeholder text (including an "89.2% F1" sentence and "Insert your line chart here"). It is template filler inside an HTML comment and is not a result.

**Fair statement of overlap:** this is the strongest prior claim on the `not_change` side. "Failed, then passed on re-run of the same commit, therefore not caused by the change" is this paper's definition of a flaky build, applied at far larger scale, with a finer taxonomy of why. A detector that separates flaky from non-flaky failed jobs is doing most of what a `change` / `not_change` classifier does. The differences that survive:

- Non-flaky is not change-caused. A re-run that fails again may be a persistent upstream break or a broken base branch. This benchmark files those under `not_change` (a handful of `review` cases, by its own data card).
- No commit attribution.
- Java against Python.
- Labels on request against labels in the repository.
- Per-project tuning (as far as the page shows) against a repository-disjoint dev/test split.

## Not checked

These were outside the four sources requested and were not read in this session. They are listed from memory as leads, not as citations; titles, venues and claims need verifying before any of them is quoted:

- Work on "brown builds" at Ubisoft (Olewicki et al., around ICSE 2022), which classifies failed CI jobs as intermittent or not and, as recalled, includes cross-project experiments.
- Work on intermittent job failures at Mozilla (Lampel et al., around FSE 2021).
- Work on flaky job failure diagnosis on GitLab CI at TELUS (Aïdasso et al., 2025).
- Earlier re-run studies on Travis CI that the flaky-builds paper says it follows.

If any prior dataset combines an intermittent-vs-real label with cross-project evaluation, it is most likely in this group. The verdict at the top covers only the four sources checked.

## What this benchmark should not claim

- **Not "the first dataset of flaky versus real CI failures".** Labelling failed builds as flaky from re-run outcomes is established (arXiv 2602.02307, and the prior work it follows). BugSwarm's artifact schema has a `Flaky` status per artifact.
- **Not "the first to mine re-run-passed runs".** That is the mining method of arXiv 2602.02307, at much larger scale.
- **Not "no prior benchmark separates cause classes".** BugSwarm's `classification` separates build, code and test fixes, and CI-Repair-Bench has 12 failure categories. Neither is the change / not-change axis, but both are cause-like labels.
- **Not "the first held-out-repository evaluation of CI failure classification".** Only four sources were checked, and the industrial brown-build literature was not read. The supportable sentence is: "of BugSwarm, GitBug-Java, CI-Repair-Bench and arXiv 2602.02307, none partitions cases by repository into dev and test."
- **Not "larger" or "more rigorous" than any of these.** It is smaller than CI-Repair-Bench and BugSwarm. Its labels are rule-proposed and reviewed non-blind by one author with no agreement figure, and nothing was re-executed. BugSwarm, GitBug-Java and CI-Repair-Bench all verify by execution.
- **Not that `change` means "verified regression".** `change` labels come from what the fix touched, which is the same kind of evidence as BugSwarm's `classification`, with a manual review on top.
- **Not that naming the guilty commit is a hard, distinguishing task.** The data card's own baseline shows that blaming the head commit is right in 102 of 108 `change` cases. The commit truth is a real difference from the four sources, and a thin one.
- **Not anything about the paper text of arXiv 2602.02307 or 2604.27148.** Neither PDF was read here.

What it can say, with the scope stated: among the four sources checked, it is the only one whose released per-case truth is "caused by a commit under test (and which one) or not", on real pull-request runs, with a repository-disjoint dev/test split. The closest prior work is the flaky-builds paper for the labels and CI-Repair-Bench for the raw material.
