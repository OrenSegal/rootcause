# Security

Report a vulnerability privately through GitHub's advisory form: the Security tab of this repo, then "Report a vulnerability". Please don't open a public issue for it.

Include the version, what you did, and what happened. If the form isn't available, open an issue that asks for a private contact and leave the details out.

Only the latest release and the main branch get fixes.

## Scope

In scope: the code in this repository and what it exposes.

- **The paste-a-run web page** (`rootcause web`, written for AWS Lambda in `terraform/`, [not yet deployed](terraform/README.md)). It takes a GitHub Actions run address from any visitor, reads that public repository's run through a read-only GitHub token, and may call a model if an Anthropic key is configured. It applies per-address and daily request limits and a daily cap on model answers, escapes everything it shows and runs no script. Reports of limit bypass, spend amplification, a way to make it read private data, or injected markup are in scope. This section describes the page generically; re-read it against `src/rootcause/interfaces/web.py` when that file changes.
- **The GitHub Actions** (`OrenSegal/rootcause`, `/triage`, `/diff`) and `rootcause ci-triage`: they read logs and commits written by third parties. Text from a log, a commit or a model must not close a code block, mention anyone or trigger an action. They are read-only by default and never check out the pull request.
- **The telemetry MCP server** (`rootcause telemetry-mcp`, `telemetry-http`): read-only unless started with `--allow-rollback`.
- **Prompt injection into the agent**: a log line that talks the agent into an action is a finding if it gets past the approval gate ([decision 4](docs/decisions.md)). Merely changing an answer's wording is a quality issue, not a vulnerability.

Out of scope: results and benchmark data committed under `results/`, `benchmarks/` and `scenarios*/`, and anything that needs a leaked credential.

Response time: this is a one-person project with no service-level promise. [Proposed, owner to confirm: acknowledge within 7 days.]
