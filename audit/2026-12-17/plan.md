# Audit plan 2026-12-17

Lens: decision-complexity-audit (only lens installed; shipreal-skills folder was not reachable from the cloud container).
Inventory: audit/2026-12-17/inventory.md
Evidence dirs (never audited as code, never modified): results/, scenarios*/, benchmarks/ci/, sweeps/, corpus/, finetune/cv/, monitor-backfill/, tests/fixtures/, src/rootcause/demo/
Prior audit: none (existing audit/ content is the project's own rater audit; ignore).

| slice | area | paths | status |
|---|---|---|---|
| decisions__A1-core | domain + application | src/rootcause/domain, src/rootcause/application | done (14) |
| decisions__A2-edges | adapters, interfaces, composition | src/rootcause/adapters, interfaces, composition.py | done (17) |
| decisions__A3-build | CI, terraform, Docker, packaging | .github, terraform, Dockerfile, action.yml, triage, diff, marketplace, pyproject.toml | done (16) |
| decisions__A4-tooling | offline tooling | scripts, micro, finetune (not cv) | done (13 findings) |
| decisions__A5a-tests | tests a-l | tests/test_[a-l]*.py, conftest.py | done (12) |
| decisions__A5b-tests | tests m-z | tests/test_[m-z]*.py | done (15) |
| decisions__A6-docs | docs and claims | docs, README, CHANGELOG, CONTRIBUTING, SECURITY, CLAUDE.md | done (12) |
| merge | all findings | findings/*.jsonl -> report.md | pending |
