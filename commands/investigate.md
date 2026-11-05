---
description: Investigate an incident or failed CI run with rootcause's read-only telemetry tools and return a cited diagnosis.
argument-hint: <what fired, e.g. the alert text or a CI failure>
---

Investigate this: $ARGUMENTS

Use only the tools of the `rootcause` MCP server: `query_logs`, `query_metrics`,
`search_traces`, `get_trace`, `list_deploys` and `diff_config`. They serve one
recorded scenario (set `ROOTCAUSE_SCENARIO` to an absolute scenario directory
before starting Claude Code to change which; the default is
`scenarios/001-checkout-pool-config`). For a failed GitHub Actions run, record it
first with `rootcause ci-triage --repo owner/name --run <id> --record scenarios/`
and point `ROOTCAUSE_SCENARIO` at the directory it writes.

How to work:

- Gather evidence before concluding. Check what changed, and when, relative to the
  first errors: the paging service is not always the cause.
- Cite evidence only by ids a tool returned (log, metric, trace, deploy or config
  change ids). Do not cite an id you have not seen.
- This server is read-only. There is no rollback tool and no operator gate on this
  path, so never run a rollback or any other command that changes production.
  Put the rollback in `recommended_action` for the operator to decide.
- If the evidence shows nothing is wrong, say `no_incident`.

Finish with the diagnosis as: category (`config_change`, `bad_code_deploy`,
`resource_exhaustion`, `dependency_failure`, `infrastructure` or `no_incident`),
service, a two or three sentence summary, the evidence ids, the recommended
action, and a confidence from 0 to 1.
