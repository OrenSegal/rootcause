# External root-cause benchmarks: OpenRCA and RCAEval

Two public benchmarks whose labels were written by other people, so the agent can be compared with published numbers. Checked on 2026-12-11. Each fact says **verified** (read from the named file or page that day) or **not verified**. No dataset file had been downloaded when this was written. Data was downloaded later that day for the pilots and runs, and deviations D3 and D5 in the [registration](external-rca-prereg.md#deviations) correct two facts below: RE2-OB has 91 cases, and the `record.csv` headers are now known. Results are in [external-rca-results.md](external-rca-results.md).

## OpenRCA

| Fact | Value | Status and source |
|---|---|---|
| Code license | MIT | Verified: GitHub API license field and README badge, [microsoft/OpenRCA](https://github.com/microsoft/OpenRCA) |
| Data license | Not stated apart from the repo's MIT license | Not verified that the Drive data is covered by it |
| Paper | Xu et al., "OpenRCA: Can Large Language Models Locate the Root Cause of Software Failures?", ICLR 2025 | Verified: README citation. The paper itself was not read: OpenReview served a bot check, which was not bypassed |
| Size | 335 failures from three systems (Telecom, Bank, Market), over 68 GB of logs, metrics and traces | Verified: site source `docs/src/pages/Home.tsx` and `docs/src/data/modelData.ts` |
| Cases per system | Unknown | Not verified |
| Download | Open link to a Google Drive folder, `https://drive.google.com/drive/folders/1wGiEnu4OkWrjPxfx5ZTROnU37-5UDoPM`, no request form. README asks for 80 GB of disk and 32 GB of memory | Verified: README, `dataset/README.md`. File sizes on Drive: not verified |
| Layout | `{SYSTEM}/query.csv`, `{SYSTEM}/record.csv`, `{SYSTEM}/telemetry/{YYYY_MM_DD}/{log,metric,trace}/*.csv`. Market is split into `Market/cloudbed-1` and `Market/cloudbed-2`. Telecom has no logs | Verified: README; `rca/run_agent_standard.py`; `basic_prompt_*.py` |
| `query.csv` | Columns `task_index`, `instruction`, `scoring_points` | Verified: `main/generate.py` |
| `record.csv` | Has `timestamp`, `component`, `reason`, `datetime` and a `description` column. Full header not seen | Partly verified: `main/generate.py` reads the first four; `run_agent_standard.py` skips `description` |
| Row alignment | Query row i is generated from record row i | Verified: `main/generate.py` loop; `run_agent_standard.py` pairs `gt_data.iloc[idx]` with query row `idx` |
| Telemetry columns | Headers and one sample row per file, per system | Verified: `rca/baseline/rca_agent/prompt/basic_prompt_{Bank,Market,Telecom}.py` |
| Time | All faults recorded in UTC+8. Metric timestamps in seconds (Bank, Market) or ms (Telecom); trace timestamps in ms | Verified: README FAQ and the prompt files. Span duration units: not documented |
| Tasks | Seven task types: any non-empty mix of occurrence time, component and reason. Tasks 1 to 3 easy, 4 to 6 middle, 7 hard. The instruction is prose written by an LLM from a spec giving a 30-minute range and the number of failures | Verified: `main/task_specification.json`, `main/generate.py`, `main/prompt.py`, `main/evaluate.py` |
| Scoring | `main/evaluate.py`: regex-reads a JSON-like answer, one entry per failure. Each asked-for field is a criterion: component and reason by exact string, time within 60 seconds. A different number of answers than failures scores 0. Failures are matched in the best order. Score = criteria met / criteria, rounded to 2 places. "Correct" = share of queries scoring 1.0; "partial" = share of queries scoring strictly between 0 and 1 (not the mean score: the archive gives 17.31% only that way, verified 2026-12-11) | Verified: `main/evaluate.py` |
| Agent rule | A submitted agent must not read `record.csv`; closed agents must describe their tools | Verified: README FAQ |
| Baseline input | RCA-Agent got the system's schema and clarification text (`schema`) and the candidate components and reasons (`cand`), grouped by node, pod and service. The Balanced prompting baseline also got `cand` | Verified: `rca/baseline/rca_agent/controller.py`, `rca/run_sampling_balanced.py`, the three prompt files. The Oracle baseline's input: not verified |

Published leaderboard (correct / partial, all 335 queries), verified from `docs/src/data/modelData.ts`, dated 2025-01-23:

| Method | Model | Correct | Partial |
|---|---|---|---|
| RCA-Agent | Claude 3.5 Sonnet | 11.34% | 17.31% |
| RCA-Agent | GPT-4o | 8.96% | 17.91% |
| RCA-Agent | Gemini 1.5 Pro | 2.69% | 6.87% |
| RCA-Agent | Llama 3.1 Instruct | 3.28% | 5.67% |
| Prompting (Balanced) | Claude 3.5 Sonnet / GPT-4o / Gemini 1.5 Pro | 3.88% / 3.28% / 6.27% | 18.81% / 14.33% / 24.18% |
| Prompting (Oracle) | Claude 3.5 Sonnet / GPT-4o / Gemini 1.5 Pro | 5.37% / 6.27% / 7.16% | 17.61% / 15.82% / 23.58% |
| Prompting (Balanced) | Mistral Large 2 / Command R+ / Llama 3.1 Instruct | 3.58% / 4.18% / 2.99% | 6.40% / 8.96% / 14.63% |
| Prompting (Oracle) | Mistral Large 2 / Command R+ / Llama 3.1 Instruct | 4.48% / 4.78% / 3.88% | 10.45% / 7.46% / 14.93% |

The RCA-Agent (Claude) predictions are archived in the repo as `rca/archive/agent-{Bank,Market-cloudbed-1,Market-cloudbed-2,Telecom}.csv`. They were not fetched. `rootcause openrca-rescore -p PRED.csv -q query.csv ...` scores such files with the ported scorer, which is how the port is checked against 11.34% / 17.31%.

## RCAEval

| Fact | Value | Status and source |
|---|---|---|
| Code license | MIT | Verified: GitHub API, [phamquiluan/RCAEval](https://github.com/phamquiluan/RCAEval) |
| Data license | MIT per the README and the Hugging Face card; CC-BY-4.0 per the Zenodo record | Verified, and the sources disagree. Not reconciled |
| Paper | Pham et al., "RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data", arXiv 2412.17015 (v5, 2025-02-03); WWW 2025 Companion, pp. 777 to 780 | Verified: arXiv abstract page; Hugging Face card citation |
| Size | 735 cases: RE1 375 (metrics only), RE2 270 (metrics, logs, traces), RE3 90 (code-level faults). Each suite has Online Boutique, Sock Shop and Train Ticket: 125, 90 and 30 cases per system | Verified: README, Zenodo description, and a count of the case directories on Hugging Face |
| Baselines | 15 in the repo (README list) | Verified: README |
| Download | Open, no request. Zenodo record 14590730: the brief's 14504480 is the concept DOI and resolves to it; an older version, 14504481, has 3 files. Nine zips, 5,161,758,943 bytes in all, about 38 GB unpacked. Also Hugging Face (Parquet, 3.4 GB, per case) and figshare | Verified: Zenodo API for both ids; README; Hugging Face card |
| Zip sizes (bytes) | RE1-OB 30,966,778; RE1-SS 79,089,075; RE1-TT 279,663,965; RE2-OB 1,191,025,569; RE2-SS 245,629,018; RE2-TT 2,801,345,134; RE3-OB 190,838,064; RE3-SS 101,485,651; RE3-TT 241,715,689 | Verified: Zenodo API |
| Layout read by upstream's `main.py` | `<dataset>/<service>_<fault>[_<batch>]/<n>/` holding `inject_time.txt` and a metrics CSV: `simple_data.csv` if present, else `data.csv` (RE1), else `simple_metrics.csv` (RE2, RE3); RE2 and RE3 add `logs.csv`, `traces.csv`, `logts.csv`, `tracets_err.csv`, `tracets_lat.csv`, `cluster_info.json`, `metrics.csv` | Verified: `RCAEval/benchmark/datasets.py`, `RCAEval/agent/export.py` |
| Conflicting layout | The README and the Hugging Face card call the originals `metrics.json`, `logs.csv`, `traces.csv`. Which of the two the zips hold, and the top directory inside each zip, were not seen | Not verified |
| Metrics | Wide: a `time` column in Unix seconds, then one column per `<service>_<metric>`; `main.py` drops `_latency-50` | Verified: `main.py`, `export.py` |
| Logs | `timestamp`, `container_name`, `message` | Verified: Hugging Face card (Parquet copy) and `RCAEval/agent/toolkit.py` |
| Traces | `traceID`, `spanID`, `parentSpanID`, `serviceName`, `operationName`, a start-time column, `duration` (microseconds), `statusCode` | Partly verified: column names from `toolkit.py` and the Hugging Face card; the full header was not seen |
| Labels | The case directory name: service and fault | Verified: `case_labels` in `datasets.py`; Hugging Face card |
| Window | `main.py` default `--length 20`: ten minutes either side of the injection | Verified: `main.py`, `export.py` |
| Scoring | AC@k: share of cases whose answer is in the top k; Avg@5: mean of AC@1 to AC@5. Service level folds each prediction with `to_service` (text before the first `_`, minus `-db`) after a strip and lowercase. LLM agents submit `{"case_id", "ranks"}` lines to `rcaeval-agent evaluate` | Verified: `RCAEval/benchmark/evaluation.py`, `scoring.py`, `RCAEval/agent/predictions.py`, arXiv HTML v5 |

Published numbers: only Table 6 of the paper has results. It is RE2-TT (90 cases), service level, eleven method rows, though its caption says eight. Read from the arXiv HTML v5 on 2026-12-11. The AVERAGE column, AC@1 / AC@3 / Avg@5:

| Source | Method | AC@1 | AC@3 | Avg@5 |
|---|---|---|---|---|
| Metric | BARO | 0.67 | 0.82 | 0.80 |
| Metric | CausalRCA | 0.22 | 0.47 | 0.43 |
| Metric | CIRCA | 0.32 | 0.47 | 0.46 |
| Metric | MicroCause | 0.10 | 0.22 | 0.20 |
| Metric | RCD | 0.09 | 0.13 | 0.13 |
| Trace | MicroRank | 0.16 | 0.37 | 0.31 |
| Trace | TraceRCA | 0.66 | 0.79 | 0.77 |
| Multi-source | BARO | 0.69 | 0.82 | 0.81 |
| Multi-source | CIRCA | 0.06 | 0.11 | 0.13 |
| Multi-source | PDiagnose | 0.48 | 0.70 | 0.67 |
| Multi-source | RCD | 0.10 | 0.64 | 0.54 |

The README says later code changes moved MicroCause and the random-walk methods away from their paper numbers (upstream issues 88 and 96). The paper reports no LLM agent.

## How rootcause runs them

```bash
uv run rootcause eval-external openrca PATH/TO/OpenRCA/dataset --provider heuristic
uv run rootcause eval-external rcaeval PATH/TO/RE2/RE2-TT --provider rules --runs-out runs.jsonl
```

`--list` prints the selected case ids; `--case ID` (repeatable) and `--sample N --seed S` choose cases. `--runs-out` writes rows `rootcause diff` reads. A case that fails to load or run is recorded as a harness error and the run goes on. Code: `src/rootcause/adapters/rca_benchmarks.py` (loading), `src/rootcause/application/rca_benchmarks.py` (scoring).

**OpenRCA case.** One query row. The harness reads `record.csv` for one thing only: the failure's half hour, which the query already states in prose (bucket `timestamp // 1800`, as `generate.py` does). It refuses a row whose component or reason is missing from that row's scoring points, since that would mean the two files are out of step. The agent gets the instruction, the loaded time range, the services present in the telemetry, the published candidate components and reasons, and the answer format. Telemetry loaded: the half hour plus the half hour before it, all CSVs of that day, times in UTC+8.

**RCAEval case.** One case directory. The id hashes the directory path, because the path names the answer. The agent gets the injection time, the candidate services (the services in the metrics header), and a page on the entry service upstream uses as the SLI (`frontend`, `front-end`, `ts-ui-dashboard`). Telemetry loaded: ten minutes either side.

**Grading.** `grading: openrca` runs the ported `evaluate()` on the diagnosis summary. `grading: rcaeval` folds the diagnosis service with `to_service` and checks it against the label (AC@1). A case passes when its benchmark score is 1.0. The repo's own checks (tool calls, cited evidence) are recorded and do not gate. The report prints the rate over all cases with harness errors as misses, with a case-bootstrap 95% interval, beside the usual pass rate. That is how OpenRCA's evaluator and `rcaeval-agent evaluate` count. RCAEval's `main.py`, which produced Table 6, skips a case whose result holds an error.

**Where this differs from upstream.**

- RCA-Agent could read every day of telemetry through Python. Here the agent sees one hour through the fixed tools, and the tools cap their output.
- RCA-Agent also got upstream's schema and clarification text, and its candidates grouped by node, pod and service. Here the candidates are one flat list each and the schema text is not given.
- An answer here is one service, a one-item ranking. Its RCAEval AC@1 is comparable with Table 6; its Avg@5 equals AC@1 and is not.
- Log level is not in either dataset. It is read from the message: `error`, `exception`, `fatal`, `severe`, `fail` give error; `warn` gives warn; else info.
- OpenRCA span durations pass through unconverted (units undocumented). RCAEval durations are divided by 1000 (microseconds, per upstream's reader).
- The free providers score 0 by construction. The heuristic pages the alerted service, which in OpenRCA is the system name, and stops at the step limit. Neither it nor the rules engine writes OpenRCA's JSON answer.
- Not supported: the Hugging Face Parquet copy (no Parquet reader is installed), RCAEval's `metrics.json`, the indicator level, and the derived series (`logts.csv`, `tracets_*.csv`).
