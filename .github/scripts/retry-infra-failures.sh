#!/usr/bin/env bash
# Re-run the failed jobs of a CI run once, only when they failed because of runner infrastructure
# (hosted runner lost, or job timeout). Real failures (tests, lint) are never retried.
# Used by .github/workflows/retry.yml.
#
# Env: GH_TOKEN, REPO (owner/name), RUN_ID, RUN_ATTEMPT. DRY_RUN=1 prints the decision only.
set -euo pipefail

: "${REPO:?}" "${RUN_ID:?}" "${RUN_ATTEMPT:?}"

INFRA_PATTERN='lost communication with the server|exceeded the maximum execution time'

if [ "$RUN_ATTEMPT" != "1" ]; then
  echo "Attempt $RUN_ATTEMPT was already a retry; not retrying again."
  exit 0
fi

failed_jobs=$(gh api "repos/$REPO/actions/runs/$RUN_ID/attempts/$RUN_ATTEMPT/jobs" \
  --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled")
        | "\(.id)\t\(.name)"')

if [ -z "$failed_jobs" ]; then
  echo "No failed jobs in run $RUN_ID."
  exit 0
fi

infra=0
real=0
while IFS=$'\t' read -r job_id job_name; do
  messages=$(gh api "repos/$REPO/check-runs/$job_id/annotations" --jq '.[].message')
  if grep -qiE "$INFRA_PATTERN" <<<"$messages"; then
    echo "Runner failure: $job_name"
    infra=$((infra + 1))
  else
    echo "Real failure, not retried: $job_name"
    real=$((real + 1))
  fi
done <<<"$failed_jobs"

if [ "$real" -gt 0 ] || [ "$infra" -eq 0 ]; then
  echo "Not retrying: at least one job failed for a real reason."
  exit 0
fi

if [ "${DRY_RUN:-0}" = "1" ]; then
  echo "DRY_RUN: would re-run the failed jobs of run $RUN_ID."
  exit 0
fi

gh run rerun "$RUN_ID" --failed --repo "$REPO"
echo "Re-ran the failed jobs of run $RUN_ID."
