#!/usr/bin/env bash
# Entrypoint of the scheduled monitor task (deploy/aws/monitor.tf).
#
# 1. Copy the ledger down from S3 (an empty ledger on the first run).
# 2. Sample, triage and label failed CI runs in each repository.
# 3. Copy the ledger back up, before any alert, so a failed publish loses no rows.
# 4. Report. Exit 1 from the report means a regression: publish the report to SNS.
#
# Environment (set by the task definition): LEDGER_URI, MONITOR_REPOS (space-separated
# owner/name), SAMPLE_RATE, PROVIDER, SNS_TOPIC_ARN, GH_TOKEN (from Secrets Manager),
# ANTHROPIC_API_KEY (only with PROVIDER=anthropic).
set -euo pipefail

: "${LEDGER_URI:?}" "${MONITOR_REPOS:?}" "${SNS_TOPIC_ARN:?}" "${GH_TOKEN:?}"
SAMPLE_RATE="${SAMPLE_RATE:-1}"
PROVIDER="${PROVIDER:-rules}"
ROOTCAUSE="${ROOTCAUSE:-/app/.venv/bin/rootcause}"

work="$(mktemp -d)"
ledger="$work/ledger.jsonl"
report="$work/report.md"

if aws s3api head-object --bucket "$(cut -d/ -f3 <<<"$LEDGER_URI")" \
  --key "$(cut -d/ -f4- <<<"$LEDGER_URI")" >/dev/null 2>&1; then
  aws s3 cp --only-show-errors "$LEDGER_URI" "$ledger"
else
  echo "No ledger at $LEDGER_URI yet; starting an empty one."
  : >"$ledger"
fi

run_failed=0
for repo in $MONITOR_REPOS; do
  echo "Monitoring $repo"
  if ! "$ROOTCAUSE" monitor run --repo "$repo" --ledger "$ledger" \
    --sample "$SAMPLE_RATE" --provider "$PROVIDER"; then
    # One repository failing (rate limit, deleted repo) must not stop the others.
    echo "monitor run failed for $repo" >&2
    run_failed=1
  fi
done

aws s3 cp --only-show-errors "$ledger" "$LEDGER_URI"

status=0
"$ROOTCAUSE" monitor report --ledger "$ledger" --fail-on-alert >"$report" || status=$?
cat "$report"
aws s3 cp --only-show-errors "$report" \
  "$(dirname "$LEDGER_URI")/reports/$(date -u +%Y-%m-%dT%H%M%SZ).md"

if [ "$status" -eq 1 ]; then
  # SNS caps a message at 256 KB; the report is a short table, but cut it to be safe.
  aws sns publish --topic-arn "$SNS_TOPIC_ARN" \
    --subject "rootcause monitor: regression alert" \
    --message "$(head -c 200000 "$report")" >/dev/null
  echo "Alert published to SNS."
  exit 0 # Alerting is the job here, so the task itself succeeded.
fi
if [ "$status" -ne 0 ]; then
  echo "monitor report exited $status" >&2
  exit "$status"
fi
exit "$run_failed"
