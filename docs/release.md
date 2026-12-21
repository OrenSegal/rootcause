# Release 0.5.0: the steps a person must do

This page lists every step that needs a person. Nothing here was done by the overnight session: it did not tag, publish, list or merge.

```mermaid
flowchart LR
  A[Merge the draft PRs] --> B[Add the PyPI pending publisher]
  B --> C[Create the pypi environment]
  C --> D[Publish GitHub release v0.5.0]
  D --> E[release.yml builds and publishes]
  E --> F[Check uvx --from rootcause-agent]
  F --> G[Optional: Marketplace repository]
```

## 1. Before the release

1. Merge the release pull request (version, changelog, pins) with green CI. Merge and publish on the same day: its pins say `@v0.5.0`, and that tag exists only after step 3.
2. Make sure that `pyproject.toml` says `version = "0.5.0"`. `release.yml` stops the release if the tag and the version are different.
3. Delete the draft GitHub release `0.4.0`. Leave the tag `v0.4.0` where it is: it marks a commit from 2026-12-07 at which the free rules still answer, and it was never published.

## 2. PyPI trusted publishing (one time)

Done: `rootcause-agent` 0.5.0 was published this way on 2026-12-17. The steps stay here for a rebuild of the setup.

`release.yml` uses trusted publishing: the `publish` job has `id-token: write` and the environment `pypi`, and it stores no token. Before the first release the project `rootcause-agent` did not exist on PyPI, so the first step was a pending publisher.

Go to https://pypi.org/manage/account/publishing/ and, under "Add a new pending publisher", select GitHub. Type these values exactly:

| field | value |
|---|---|
| PyPI Project Name | `rootcause-agent` |
| Owner | `OrenSegal` |
| Repository name | `rootcause` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

Then, in GitHub: Settings, Environments, New environment, name `pypi`. A required reviewer on this environment is recommended. Then each publish waits for a person's approval.

## 3. Publish the release

1. Go to Releases, Draft a new release.
2. Tag: `v0.5.0`, new tag on `main`. Title: `0.5.0`.
3. Paste the text of `docs/release-notes-0.5.0.md` into the description.
4. Click "Publish release". `release.yml` runs: it checks the tag against the version, builds, and publishes to PyPI.
5. Check, on a machine with uv:

```bash
uvx --from rootcause-agent==0.5.0 rootcause demo
```

The last lines must say `4 of 4 graded pass`.

## 4. GitHub Marketplace (optional)

The Marketplace lists only an `action.yml` at the root of a public repository, one action for each repository (see "Publishing actions in GitHub Marketplace" in the GitHub docs). Some versions of that page also say that the repository must not contain workflow files. The root of this repository holds the eval gate, and the repository has workflows. So:

- The triage action (`triage/action.yml`) cannot be listed from this repository.
- The root eval gate can perhaps be listed, if the current rule allows workflow files.

To list the triage action:

1. Create a new public repository, for example `OrenSegal/rootcause-triage`.
2. Copy `marketplace/triage-action/action.yml` and `marketplace/triage-action/README.md` to its root, and add the `LICENSE`. That `action.yml` installs `rootcause-agent` from PyPI, so do step 3 first.
3. Search the Marketplace for the name `rootcause triage`. The name must be unique. If it is taken, change `name:` in `action.yml`.
4. Accept the GitHub Marketplace Developer Agreement (the first time only).
5. In the new repository: Releases, Draft a new release, tick "Publish this Action to the GitHub Marketplace", choose the categories "Continuous integration" and "Code review", tag `v1.0.0`, and publish.
6. Add a moving tag `v1` that points to `v1.0.0`, so `@v1` in the README works.

The branding (`icon: search`, `color: gray-dark`) is already in both files.

## 5. Use it in OrenSegal/litmus (optional)

The overnight session could not read `OrenSegal/litmus`. Put this file in that repository as `.github/workflows/triage.yml`, and change `ci` to the `name:` of its CI workflow. It is read-only and posts no comment. Before PyPI and the Marketplace exist, it uses this repository's subfolder action at the release tag:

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
      - uses: OrenSegal/rootcause/triage@v0.5.0
        with:
          provider: rules
          comment: "false"
```

This repository runs the same workflow on itself: `.github/workflows/triage.yml`, with `permissions: contents: read, actions: read` and `comment: "false"`.
