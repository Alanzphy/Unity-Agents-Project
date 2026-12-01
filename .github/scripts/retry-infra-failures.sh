#!/usr/bin/env bash
# Re-run the failed jobs of a CI run once when they failed because of runner infrastructure.
# Used by .github/workflows/retry.yml.
#
# A failed job counts as a runner failure only when BOTH hold:
#   - none of its steps concluded "failure" (a failing test or lint step always does), and
#   - an annotation says the runner was lost or the job hit its timeout-minutes.
# A real failure in any job means no retry. A job that hangs until its timeout is retried once:
# a hung runner and a hung test look the same, and the second timeout still fails the run.
#
# Env: GH_TOKEN, REPO (owner/name), RUN_ID, RUN_ATTEMPT. DRY_RUN=1 prints the decision only.
set -euo pipefail

: "${REPO:?}" "${RUN_ID:?}" "${RUN_ATTEMPT:?}"

INFRA_PATTERN='lost communication with the server|exceeded the maximum execution time'

if [ "$RUN_ATTEMPT" != "1" ]; then
  echo "Attempt $RUN_ATTEMPT was already a retry; not retrying again."
  exit 0
fi

# One line per failed job: id, number of failed steps, name.
failed_jobs=$(gh api --paginate "repos/$REPO/actions/runs/$RUN_ID/attempts/$RUN_ATTEMPT/jobs" \
  --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "cancelled")
        | "\(.id)\t\([.steps[]? | select(.conclusion == "failure")] | length)\t\(.name)"')

if [ -z "$failed_jobs" ]; then
  echo "No failed jobs in run $RUN_ID."
  exit 0
fi

real=0
while IFS=$'\t' read -r job_id failed_steps job_name; do
  if [ "$failed_steps" -gt 0 ]; then
    echo "Real failure (a step failed), not retried: $job_name"
    real=$((real + 1))
  elif ! messages=$(gh api --paginate "repos/$REPO/check-runs/$job_id/annotations" \
    --jq '.[].message'); then
    echo "Could not read annotations, not retried: $job_name"
    real=$((real + 1))
  elif grep -qiE "$INFRA_PATTERN" <<<"$messages"; then
    echo "Runner failure: $job_name"
  else
    echo "Real failure (no runner message), not retried: $job_name"
    real=$((real + 1))
  fi
done <<<"$failed_jobs"

if [ "$real" -gt 0 ]; then
  echo "Not retrying: $real job(s) failed for a reason other than the runner."
  exit 0
fi

if [ "${DRY_RUN:-0}" = "1" ]; then
  echo "DRY_RUN: would re-run the failed jobs of run $RUN_ID."
  exit 0
fi

gh run rerun "$RUN_ID" --failed --repo "$REPO"
echo "Re-ran the failed jobs of run $RUN_ID."
