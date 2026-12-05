# Label audit: steps for the auditor

1. Open `audit/sheet.html` in a browser.
2. Copy `audit/blank.csv` to `audit/filled.csv`.
3. For each case, read the card. Fill one row in `audit/filled.csv`:
   - `class`: `change`, `not_change` or `unsure`.
   - `guilty_commit`: for `change`, the first 10 characters of the commit. Leave it empty otherwise.
   - `minutes`: about how long the case took.
4. Do not open the benchmark files, the result files or the labels while you audit.
5. Score the audit:

```bash
uv run python scripts/audit_score.py audit/filled.csv --out audit/result.md
```

6. Commit `audit/filled.csv` and `audit/result.md` together. The decision rule is in `audit/PREREGISTRATION.md`.
