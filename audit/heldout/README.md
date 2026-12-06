# Held-out labelling sheet

A second, stricter sheet beside the registered 40-case audit in `audit/`. It does not replace or change that audit: `audit/PREREGISTRATION.md`, `audit/sheet.html` and `audit/blank.csv` are untouched.

## What is here

| file | what it is |
|---|---|
| `draw.csv` | the 30 drawn case ids, in sheet order, with the seed (20261206). The labeller does not open this file. |
| `sheet.html` | what the labeller reads: cards H01 to H30 |
| `blank.csv` | what the labeller fills |

`scripts/heldout_sheet.py` writes all three. Running it again gives identical files, and `tests/test_heldout_sheet.py` fails if the committed files differ from the draw.

## The draw

A simple random sample of 30 from the 117 held-out (test) cases, seed 20261206. The draw reads only each case's id and split. It is not stratified by class, so the labeller cannot count on a fixed number of each class.

5 of the 30 are also in the first audit's draw of 40. The two sheets show different evidence for them, so one person should not fill both.

## What a card shows

1. The commits under test: 10-character id and headline.
2. The diff summary: the files each commit changed, and whether each was added, modified or removed. The benchmark stores no patch text, so there are no line counts or hunks.
3. The failing log excerpt: the failed job's lines up to its last error line, at most 60, plus the last error lines of other failed jobs.

## What a card does not show

The stored label, the class, the category, the guilty commit, the label source, the mining round, the verdict notes, the case id, the repository, the run link, the pull-request title field, and what the next green run changed. The first audit's sheet shows that last item, and its "the same commit ran again" line gives a not_change case away. This sheet leaves it out.

## Limits

- **The log names the project.** Paths and package names in the excerpt often show which repository a card comes from. A labeller who knows the benchmark's repository table could use that. The card does not state it.
- **The commit list carries class signals.** Cases not caused by the change more often have several commits, and some list a merge of the base branch. That is real evidence a reviewer would also see, so it stays. Read the agreement figure with it in mind.
- **30 cases is small.** At 30 cases a kappa of 0.8 has a 95% interval roughly 0.3 wide. This sheet can show a gross labelling problem. It cannot certify the labels.
- **No decision rule is registered for this sheet.** Write one, with the date, before the first row is filled, or use the first audit's thresholds and say so.

## Steps for the labeller

1. Open `audit/heldout/sheet.html` in a browser. Use only that page.
2. Copy `blank.csv` to `filled.csv` and fill one row per card: `class` (`change`, `not_change` or `unsure`), `guilty_commit` (10 characters, for `change` only) and `minutes`.
3. The benchmark's author must not fill the sheet. Claude must not fill it.

Then, by anyone:

```bash
uv run python scripts/heldout_sheet.py --unblind audit/heldout/filled.csv
```

```bash
uv run python scripts/audit_score.py audit/heldout/filled-by-case.csv --out audit/heldout/result.md
```

The scorer prints the first audit's decision line. It applies to this sheet only if that rule was adopted for it beforehand.
