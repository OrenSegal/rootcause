# Scaling the live panel past 100 repositories

The monthly live sets ([live-sets.md](live-sets.md)) are free of contamination and need no human labeller, but eight Python repositories give too few labelled breaks a month to judge anything. This document picks a larger panel by a rule written before any repository was measured, then records what the measurements showed.

## The selection rule (written 2026-12-11, before any measuring call)

**Window.** Pull-request runs created from 2026-11-11 to 2026-12-10 (30 days, UTC).

**Pool.** For each of six languages (Python, TypeScript, JavaScript, Go, Rust, Java), one call to GitHub's repository search: `language:L stars:>=2000 pushed:>=2026-12-01 archived:false fork:false`, sorted by stars, first 50 results. Nobody picks names. GitHub's primary language decides the language.

**Measurements, per candidate, read-only.**

- `failed`: the `total_count` of `actions/runs?event=pull_request&status=failure&created=WINDOW`.
- `completed`: the `total_count` of `actions/runs?event=pull_request&status=completed&created=WINDOW`.
- `rerun share`: among the newest 100 completed pull-request runs in the window, the share with `run_attempt > 1`. This is what `breaks()` reads as a re-run.
- `logs served`: the logs endpoint of the newest failed pull-request run created 2026-11-11 to 2026-11-17 (the oldest week of the window) answers with a redirect to the archive (HTTP 302), not 410 or 404. No such run counts as not served. `freeze` reads runs again up to five weeks after they fail, so a repository that expires logs sooner cannot feed a set.

*Amended before the pool was searched:* the first draft read logs from 2026-11-11 to 2026-11-13 and by HEAD request. A mechanics check on two repositories (`aio-libs/yarl`, `microsoft/vscode`) found three days often hold no failed run and that the endpoint refuses HEAD. GitHub's `total_count` also stops at 2,500 for a filtered run query, so `completed` reads as at least 2,500 there; it is reported, not used to select.

**Eligible** when `failed >= 30` (about one a day), `rerun share > 0`, and logs are served.

**Selected.** In each language, the 18 eligible repositories with the most `failed` runs, ties by name. A language with fewer than 18 eligible gives all it has; the shortfall is not filled from another language. The eight repositories of the current default panel (deviation D2 in [monitor-live-prereg.md](monitor-live-prereg.md)) stay in whatever they measure. The canonical `full_name` from the API is recorded, because the dev/test split hashes the name.

**Second amendment, after the first pool was measured and before the second was searched.** The first pool of 300 gave 77 selected repositories, 85 with the default eight: short of 100. The rule is kept as it is, thresholds and quota included; only the pool grows. For each language, the search's second page (results 51 to 100, same query and order) is measured the same way, and each language's 18 are taken from both pages together. This amendment was made knowing the first pool's outcomes, which is why it changes no threshold.

**Not used to select.** Labels, triage outcomes, the dev/test side of a repository, and any parser result. Those are measured after the list is fixed.

## The result

The pool held 600 repositories, 100 per language. 293 failed the logs check (163 had no failed pull-request run in the first week, 130 answered 404: logs gone or Actions logs not kept that long), 297 had no re-run among their newest 100 pull-request runs, and 235 had fewer than 30 failed runs. 154 passed all three. The quota took 103 of them: 18 each in Python, TypeScript, Go and Rust, all 14 eligible in JavaScript, and all 17 in Java. With the eight D2 repositories the panel is **111 repositories**: 49 on the dev side, 62 on the test side. `pandas-dev/pandas` is the only added repository with benchmark cases.

GitHub's `total_count` stops at 2,500, so 13 `failed` counts read ">= 2,500" and their order among themselves fell to the name tie-break. Of the D2 eight, only `holoviz/panel` would pass the rule; `scrapy/scrapy` no longer serves logs of a run 24 days old, so it cannot feed a frozen set. They stay, as the rule says.

| language | repositories | dev | test |
|---|---|---|---|
| Python | 26 | 12 | 14 |
| TypeScript | 18 | 10 | 8 |
| JavaScript | 14 | 4 | 10 |
| Go | 18 | 8 | 10 |
| Rust | 18 | 7 | 11 |
| Java | 17 | 8 | 9 |
| all | 111 | 49 | 62 |

The panel is in [`monitor-repos.txt`](monitor-repos.txt), which the workflow reads when `MONITOR_REPOS` is unset and `MONITOR_TOKEN` exists. Every row, as measured on 2026-12-11 (window 2026-11-11 to 2026-12-10); "breaks" is what the dry pass below found in each repository's last three days:

| repository | language | failed PR runs / 30d | completed PR runs / 30d | rerun share | logs served | breaks in the dry pass (3 days) | side |
|---|---|---|---|---|---|---|---|
| Significant-Gravitas/AutoGPT | Python | >= 2,500 | >= 2,500 | 0.01 | yes | 9 | dev |
| home-assistant/core | Python | >= 2,500 | >= 2,500 | 0.01 | yes | 37 | dev |
| huggingface/transformers | Python | 2,445 | >= 2,500 | 0.29 | yes | 41 | dev |
| langgenius/dify | Python | 2,362 | >= 2,500 | 0.08 | yes | 31 | test |
| crewAIInc/crewAI | Python | 1,879 | >= 2,500 | 0.06 | yes | 46 | dev |
| python/cpython | Python | 1,834 | >= 2,500 | 0.01 | yes | 61 | dev |
| apache/airflow | Python | 1,674 | >= 2,500 | 0.34 | yes | 40 | dev |
| github/spec-kit | Python | 489 | >= 2,500 | 0.64 | yes | 238 | test |
| HKUDS/DeepTutor | Python | 436 | >= 2,500 | 0.01 | yes | 52 | test |
| HKUDS/nanobot | Python | 369 | 1,101 | 0.10 | yes | 67 | test |
| pandas-dev/pandas | Python | 335 | >= 2,500 | 0.01 | yes | 33 | test |
| browser-use/browser-use | Python | 283 | >= 2,500 | 0.01 | yes | 30 | test |
| mvanhorn/last30days-skill | Python | 217 | >= 2,500 | 0.08 | yes | 31 | dev |
| hindsightai/hindsight | Python | 152 | 908 | 0.05 | yes | 29 | test |
| Imbad0202/academic-research-skills | Python | 144 | 1,769 | 0.17 | yes | 18 | test |
| ultralytics/ultralytics | Python | 89 | >= 2,500 | 0.03 | yes | 7 | dev |
| MemPalace/mempalace | Python | 86 | 661 | 0.04 | yes | 8 | test |
| TheAlgorithms/Python | Python | 75 | 796 | 0.07 | yes | 16 | dev |
| abhigyanpatwari/GitNexus | TypeScript | >= 2,500 | >= 2,500 | 0.98 | yes | 298 | dev |
| anomalyco/opencode | TypeScript | >= 2,500 | >= 2,500 | 0.02 | yes | 26 | dev |
| code-yeongyu/oh-my-openagent | TypeScript | >= 2,500 | >= 2,500 | 0.01 | yes | 41 | dev |
| heygen-com/hyperframes | TypeScript | >= 2,500 | >= 2,500 | 0.11 | yes | 58 | dev |
| n8n-io/n8n | TypeScript | >= 2,500 | >= 2,500 | 0.01 | yes | 3 | test |
| openclaw/openclaw | TypeScript | >= 2,500 | >= 2,500 | 0.01 | yes | 2 | dev |
| paperclipai/paperclip | TypeScript | >= 2,500 | >= 2,500 | 0.04 | yes | 25 | dev |
| stablyai/orca | TypeScript | >= 2,500 | >= 2,500 | 0.10 | yes | 109 | test |
| strapi/strapi | TypeScript | >= 2,500 | >= 2,500 | 0.09 | yes | 48 | dev |
| CherryHQ/cherry-studio | TypeScript | 1,662 | >= 2,500 | 0.03 | yes | 21 | dev |
| mermaid-js/mermaid | TypeScript | 1,358 | >= 2,500 | 0.02 | yes | 38 | test |
| lobehub/lobehub | TypeScript | 1,275 | >= 2,500 | 0.02 | yes | 23 | test |
| RocketChat/Rocket.Chat | TypeScript | 977 | >= 2,500 | 0.03 | yes | 33 | test |
| appwrite/appwrite | TypeScript | 933 | >= 2,500 | 0.02 | yes | 45 | dev |
| payloadcms/payload | TypeScript | 722 | >= 2,500 | 0.04 | yes | 32 | dev |
| microsoft/playwright | TypeScript | 625 | 2,127 | 0.04 | yes | 71 | test |
| thedotmack/claude-mem | TypeScript | 515 | >= 2,500 | 0.04 | yes | 77 | test |
| TryGhost/Ghost | TypeScript | 467 | >= 2,500 | 0.01 | yes | 28 | test |
| vercel/next.js | JavaScript | 1,600 | >= 2,500 | 0.04 | yes | 36 | dev |
| career-ops-hq/career-ops | JavaScript | 1,508 | >= 2,500 | 0.17 | yes | 19 | dev |
| prettier/prettier | JavaScript | 639 | >= 2,500 | 0.05 | yes | 66 | test |
| mozilla/pdf.js | JavaScript | 551 | >= 2,500 | 0.11 | yes | 81 | test |
| github/awesome-copilot | JavaScript | 521 | >= 2,500 | 0.69 | yes | 2 | dev |
| Ebony-Vinyl/dsh-our-free-model | JavaScript | 282 | 351 | 0.11 | yes | 84 | test |
| tt-a1i/archify | JavaScript | 247 | 1,274 | 0.02 | yes | 18 | test |
| OWASP/CheatSheetSeries | JavaScript | 226 | 2,134 | 0.81 | yes | 148 | test |
| bilawalsidhu/gods-eye-view | JavaScript | 225 | >= 2,500 | 0.12 | yes | 48 | test |
| mui/material-ui | JavaScript | 182 | 2,430 | 0.05 | yes | 32 | test |
| mrdoob/three.js | JavaScript | 149 | 2,331 | 0.01 | yes | 9 | test |
| GoogleChrome/lighthouse | JavaScript | 128 | 1,212 | 0.06 | yes | 88 | dev |
| serverless/serverless | JavaScript | 49 | 654 | 0.02 | yes | 19 | test |
| badges/shields | JavaScript | 32 | 676 | 0.21 | yes | 33 | test |
| seaweedfs/seaweedfs | Go | >= 2,500 | >= 2,500 | 0.27 | yes | 110 | dev |
| pingcap/tidb | Go | 1,061 | >= 2,500 | 0.01 | yes | 28 | test |
| moby/moby | Go | 1,058 | >= 2,500 | 0.03 | yes | 110 | test |
| Tencent/WeKnora | Go | 754 | >= 2,500 | 0.02 | yes | 54 | test |
| tailscale/tailscale | Go | 716 | >= 2,500 | 0.01 | yes | 53 | test |
| netdata/netdata | Go | 505 | >= 2,500 | 0.04 | yes | 65 | test |
| hashicorp/consul | Go | 410 | >= 2,500 | 0.36 | yes | 0 | test |
| juanfont/headscale | Go | 404 | >= 2,500 | 0.11 | yes | 90 | dev |
| prometheus/prometheus | Go | 363 | >= 2,500 | 0.01 | yes | 42 | dev |
| gastownhall/beads | Go | 314 | 2,277 | 0.12 | yes | 21 | dev |
| gofiber/fiber | Go | 309 | >= 2,500 | 0.16 | yes | 43 | dev |
| gogs/gogs | Go | 302 | >= 2,500 | 0.01 | yes | 0 | dev |
| rancher/rancher | Go | 286 | >= 2,500 | 0.20 | yes | 58 | dev |
| charmbracelet/crush | Go | 282 | >= 2,500 | 0.07 | yes | 35 | test |
| podman-container-tools/podman | Go | 164 | 1,548 | 0.10 | yes | 61 | test |
| traefik/traefik | Go | 151 | 2,234 | 0.04 | yes | 18 | dev |
| The-Vibe-Company/quivr | Go | 148 | >= 2,500 | 0.01 | yes | 26 | test |
| dokku/dokku | Go | 131 | 560 | 0.04 | yes | 23 | test |
| biomejs/biome | Rust | 1,957 | >= 2,500 | 0.05 | yes | 80 | test |
| rustfs/rustfs | Rust | 1,245 | >= 2,500 | 0.01 | yes | 77 | dev |
| pola-rs/polars | Rust | 1,163 | >= 2,500 | 0.01 | yes | 60 | test |
| clockworklabs/SpacetimeDB | Rust | 1,012 | >= 2,500 | 0.03 | yes | 63 | dev |
| pnpm/pnpm | Rust | 987 | >= 2,500 | 0.01 | yes | 8 | dev |
| LadybirdBrowser/ladybird | Rust | 801 | >= 2,500 | 0.01 | yes | 42 | test |
| astral-sh/ruff | Rust | 789 | >= 2,500 | 0.01 | yes | 51 | dev |
| rust-lang/rust | Rust | 664 | >= 2,500 | 0.01 | yes | 54 | dev |
| tauri-apps/tauri | Rust | 636 | >= 2,500 | 0.05 | yes | 96 | test |
| storytold/craft-anything | Rust | 495 | >= 2,500 | 0.12 | yes | 54 | test |
| servo/servo | Rust | 425 | >= 2,500 | 0.01 | yes | 25 | test |
| vercel-labs/agent-desktop | Rust | 402 | >= 2,500 | 0.01 | yes | 24 | test |
| warpdotdev/warp | Rust | 396 | >= 2,500 | 0.03 | yes | 52 | dev |
| AprilNEA/OpenLogi | Rust | 353 | 2,118 | 0.04 | yes | 18 | test |
| tinyhumansai/openhuman | Rust | 304 | 2,461 | 0.07 | yes | 44 | test |
| farion1231/cc-switch | Rust | 296 | 1,753 | 0.41 | yes | 57 | dev |
| qdrant/qdrant | Rust | 276 | >= 2,500 | 0.02 | yes | 40 | test |
| vercel-labs/agent-browser | Rust | 249 | 1,335 | 0.08 | yes | 38 | test |
| comet-ml/opik | Java | >= 2,500 | >= 2,500 | 0.05 | yes | 63 | test |
| apache/dolphinscheduler | Java | 704 | >= 2,500 | 0.17 | yes | 130 | dev |
| quarkusio/quarkus | Java | 389 | 1,783 | 0.23 | yes | 89 | test |
| netty/netty | Java | 329 | 1,964 | 0.03 | yes | 32 | dev |
| trinodb/trino | Java | 316 | >= 2,500 | 0.02 | yes | 27 | test |
| elastic/logstash | Java | 289 | 1,146 | 0.03 | yes | 31 | test |
| opensearch-project/OpenSearch | Java | 234 | >= 2,500 | 0.13 | yes | 29 | test |
| apache/druid | Java | 208 | >= 2,500 | 0.35 | yes | 69 | dev |
| conductor-oss/conductor | Java | 187 | 1,234 | 0.09 | yes | 39 | test |
| SeleniumHQ/selenium | Java | 95 | 799 | 0.14 | yes | 19 | dev |
| apache/incubator-seata | Java | 81 | 1,605 | 0.03 | yes | 7 | dev |
| apache/dubbo | Java | 58 | 151 | 0.59 | yes | 16 | dev |
| openzipkin/zipkin | Java | 55 | 103 | 0.11 | yes | 0 | test |
| apache/skywalking | Java | 47 | 345 | 0.61 | yes | 39 | dev |
| LawnchairLauncher/lawnchair | Java | 46 | 274 | 0.15 | yes | 7 | dev |
| baomidou/mybatis-plus | Java | 45 | 328 | 0.05 | yes | 8 | test |
| halo-dev/halo | Java | 30 | 1,173 | 0.01 | yes | 7 | test |
| OrenSegal/rootcause (D2 panel) | Python | 6 | 74 | 0.00 | yes | 4 | test |
| pytest-dev/pytest-asyncio (D2 panel) | Python | 12 | 46 | 0.00 | yes | 3 | test |
| aio-libs/yarl (D2 panel) | Python | 9 | 235 | 0.00 | yes | 1 | dev |
| urllib3/urllib3 (D2 panel) | Python | 128 | 803 | 0.00 | yes | 22 | test |
| scrapy/scrapy (D2 panel) | Python | 139 | 350 | 0.12 | no (HTTP 404) | 27 | test |
| networkx/networkx (D2 panel) | Python | 40 | 528 | 0.03 | yes | 5 | dev |
| pydantic/pydantic (D2 panel) | Python | 84 | 1,025 | 0.00 | yes | 6 | dev |
| holoviz/panel (D2 panel) | Python | 248 | 894 | 0.25 | yes | 54 | test |

## Non-Python logs: what the triage reads

The log reader (`adapters/github_actions._logs`) splits each line into job, step, time and text, and is not language-specific; it read every sampled log. The language-specific part is `triage.FAILING`, which decides which lines are failure lines, and `triage.names`, which matches a line to a changed file by its full repository path.

Sample: the newest failed pull-request run of the top three selected repositories in TypeScript, JavaScript, Go, Rust and Java (15 runs, one with no log left), then one failed test job each from 27 more selected repositories in TypeScript, JavaScript, Java and Go: 17 logs read, 10 repositories with no failed test job in their last five failed runs. Every one of the 31 logs read was reviewed. Logs stayed in a scratch folder.

| log shape | example (run) | read before | now |
|---|---|---|---|
| Vitest file header, `FAIL  path/to/a.spec.ts > suite > case` (Jest prints the same header; no Jest log was in the sample) | mermaid-js/mermaid 48846079738, CherryHQ/cherry-studio 48856806961, n8n-io/n8n 48851542565 | missed: no `FAILED`, no `error` token | read (`^FAIL[\s:]`), so a full repository path in it can name a commit |
| node:test `FAIL name ... drifted: src/semver.js` | Ebony-Vinyl/dsh-our-free-model 48819191959 | missed | read (same pattern) |
| cargo test `test x ... FAILED`, `panicked at crates/.../catalog.rs:21:9:`, `error: test failed` | anomalyco/opencode 48871784487 | read | read |
| rustc `--> crates/polars-core/src/frame/mod.rs:8:5`; tsc `extensions/discord/src/monitor/thread-bindings.manager.ts(61,3): error TS2300` | pola-rs/polars 48816329097, openclaw/openclaw 48873649322 | read | read |
| Maven `[ERROR] Tests run: 186, Failures: 0, Errors: 1`, `[ERROR]   TestDisallowLocalRedirectInterceptor.testRedirectValidation:58 » ...` | trinodb/trino 48861311396 | read, but names a class, not a path | unchanged |
| Gradle `> Task :conductor-e2e:test FAILED`, `BUILD FAILED in 8m 29s` | conductor-oss/conductor 48736253378, opensearch-project/OpenSearch 48686982860 | read, but names a task, not a file | unchanged |
| Go `--- FAIL: TestX (0.04s)` | Tencent/WeKnora 48869026533, juanfont/headscale 48741077742 | missed | still missed: it names no file, so reading it could not name a commit |
| Go `handover_test.go:134:` and Java `(UnusedExclusionTest.java:104)` | seaweedfs/seaweedfs 48802161191, quarkusio/quarkus 48782912950 | basename only, so no commit is named | unchanged: matching a basename trades precision for recall (the Swift rule takes that trade only for one exact line shape) |
| JS and Rust stack frames `at fn (/home/runner/work/r/r/src/x.ts:12:5)`, `at ./src/x.rs:2901:5` | code-yeongyu/oh-my-openagent 48846504724, rustfs/rustfs 48847372182 | missed | unchanged: Python's `File "` frames are read, but these frames also print for errors a passing test logs; left for a separate change |
| Monorepo paths relative to a package, `FAIL  src/components/N8nTooltip/Tooltip.test.ts` (the file is `packages/frontend/@n8n/design-system/src/...`); tsc `src/components/editor/SourceEditor.tsx(115,21)` in a workspace | n8n-io/n8n 48851542565, heygen-com/hyperframes 48864253875 | header missed | header read, but the path is not the repository path, so no commit is named |
| Vitest pass lines with "error" in the test name, `✓ surfaces an error ...` | CherryHQ/cherry-studio 48856806961, mermaid-js/mermaid 48846079738 | read as failure lines | unchanged: they name no file, so they move no rule |

The one fix adds `^FAIL[\s:]` to `FAILING`. `failing_lines` also chooses the log lines shown to the model rungs (`ci_prompt.py`) and feeds the `blamed_commit_unnamed` lint, so the model rungs now see these headers too, and `rules_hash` in the stamp changes. The test is built from the mermaid line (`tests/test_ladder.py`). `^FAIL\b` was tried first and also matched an environment variable line (`FAIL="--screenshot ..."`) in three holoviz/panel benchmark cases, so the pattern needs a space or colon after `FAIL`. On the 168 benchmark cases the fix adds failure lines to three (a coverage line and two unittest `FAIL:` lines) and changes no rule's verdict, class or commit.

## The dry pass

On 2026-12-11, one rules-only pass over all 111 repositories with `--provider rules --max-new 1 --since 3d`, each into its own ledger in a scratch folder: not `monitor-ledger`, not `results/`. No model ran.

- **Crashes: none.** All 111 passes exited 0 with no traceback. (Four extra failed invocations were the scratch script reading words of the list file's comment as repository names; the workflow drops comment lines.)
- **Breaks found:** 4,909 in three days. 76 repositories had 25 or more, so the cap of 5 new breaks a day binds for most of the panel.
- **Triaged:** 89 breaks. 59 breaks were skipped because the failed jobs had no log (a job cancelled or never started), 5 because the branch was force-pushed, 1 on a failed `gh` call.
- **Abstention: 89 of 89 (100%).** Every rule is set to abstain (deviation D5), so this is expected. A rule fired on 36 (matrix_minority 24, one_commit_named 5, docs_only 4, environment 3).
- **Labels:** 35 breaks had resolved; 8 got a class (5 change, 3 not_change) and 27 were dropped, 14 of them because a pull-request re-run tested a new merge.
- **Time:** 4,945 seconds of passes in total, 36 seconds median and 187 at most per repository. Run one after another, as the workflow does, that is 82 minutes for rules alone at one new break each. The workflow's 45-minute step would have stopped every day at the same place in the list, so the job and step limits are raised to 360 and 330 minutes. With five new breaks a repository and the ladder, a day's pass may still not fit; the owner should watch the first runs.

## What a month could detect

Two counts matter, and the second is the one that binds.

**Rules verdicts.** If a day's pass finishes, the dry pass's rate (89 triaged breaks from 111 repositories at one new break each) puts about 50 a day on the test side, about 1,500 a month. At the dry pass's class-label rate, 8 of 89 (9%; Wilson 95% interval 5% to 17%, biased low because the newest breaks had the least time to resolve), that is about 70 to 250 labelled test-side breaks a month. At the cap of five new breaks a day the ceiling is about five times that. The dry pass listed three days and read one break per repository; production lists 49 days and reads up to 15, so the time and request cost of a full day is not measured.

**Cases the gate can use.** The gate ([loop.md](loop.md)) compares states on the ladder's recorded answers, so a test-part case needs a ladder verdict, not only a rules verdict. The ladder runs under `MONITOR_DAILY_CAP_USD`, $1 by default. At the replayed ladder's $0.034 per solved case, $1 a day buys about 25 to 30 ladder triages after the canaries, about 800 a month, and the workflow spends it in list order: the D2 eight first, then the Python repositories at the top of `monitor-repos.txt`. At 5% to 17% labelled and about half on the test side, that is about 20 to 70 usable test-side cases a month, almost all Python, whatever the panel's size.

Minimum detectable effect for a flip of `triage.STATES`, from `scripts/live_power.py`'s inputs (sd 0.348 on the 117 held-out cases, `stats.mde80` at 80% power):

| labelled cases in a month's test part | detectable gap (points) |
|---|---|
| 20 | 23.0 |
| 40 | 15.8 |
| 70 | about 12 |
| 150 | 8.0 |
| 250 | about 6 |
| 600 | 4.0 |

A 10-point gap needs 96 cases and a 5-point gap 381. With the $1 cap, a month at the new scale detects about 12 to 23 points, better than the 0 cases the eight-repository panel gave but short of 10. Rules volume alone would reach 6 to 12 points. Closing the gap needs a larger daily cap (about $3 to $5 for 96 usable cases a month at the low label rate) and a list order that does not spend it on the same repositories every day; both are the owner's call. These are projections from one three-day dry pass; `scripts/live_power.py LEDGER` gives real counts once a month is in the ledger.

## Limits

- **The 1,000-run listing limit.** `list_runs` reads at most 1,000 runs per query, and 69 of the 111 repositories complete 2,500 or more pull-request runs in 30 days. A pass there sees only the last few days, so a break whose fix lands later is never labelled. Busy repositories yield labels only for quick fixes.
- **Not a random sample.** The rule picks the most-starred, busiest repositories per language. Labels from them are not labels from GitHub at large.
- **Request budget.** A pass lists up to 10 pages per repository and reads several calls per break; at five new breaks across 111 repositories that is several thousand requests a day, which needs `MONITOR_TOKEN` (5,000 an hour) and does not fit the default token.
