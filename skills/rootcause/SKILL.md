---
name: rootcause
description: >-
  Find the root cause of an incident or a failed CI run from logs, metrics,
  traces, deploys and config diffs. Use when someone asks why an alert fired,
  what broke after a deploy, or why CI went red and the rootcause MCP tools
  are available.
---

# rootcause

The `rootcause` MCP server serves one scenario's telemetry through read-only tools.
`/rootcause:investigate` is the entry point; this is the method behind it.

1. Read the logs and deploys first, then the config diff of the deploy just before
   the first error. Symptoms spread, so the service that paged is often not the cause.
2. Every id in the diagnosis must come from a tool result you read. The harness
   behind this repo rejects ungrounded ids; apply the same rule here.
3. Rollbacks are not available on this path. Recommend one; do not attempt it.
