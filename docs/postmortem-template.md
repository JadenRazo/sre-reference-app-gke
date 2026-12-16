# Postmortem: injected error-rate regression on sre-app (GKE)

Blameless, third person, past tense. Actions belong to roles ("the on-call engineer", "the harness", "the load balancer"), not people. Sections 2 and 3 are written before the run and left untouched afterwards. Everything else is filled in from `docs/evidence/regression-timeline.json`, the alert email, and the dashboard.

| Field | Value |
| --- | --- |
| Date | YYYY-MM-DD |
| Duration, injection to rollback complete | from `seconds_inject_to_rollback_complete` |
| Severity | SEV-3 (controlled experiment, no users) |
| Owner | SRE on-call |
| Status | Draft / Reviewed |

## 1. Summary

Three sentences: what was done, what the alert did, how it ended.

## 2. Hypothesis (written before the run)

Paste the output of `make predict`. State in one sentence when the fast-burn alert is expected to fire and why.

## 3. Method (written before the run)

Traffic rate, baseline length, injected error rate, how detection is measured (harness burn-rate reading and alert email time), and the rollback step.

## 4. Timeline (UTC)

| Time | Event | Source |
| --- | --- | --- |
| | Baseline traffic started | `started_at` |
| | Error rate raised to 30%, new revision rolled out | `t_inject` |
| | 60-minute burn rate first read above 14.4 | `t_burn_exceeded` |
| | Alert email received | inbox |
| | `kubectl rollout undo` issued | `t_rollback_started` |
| | Previous revision fully rolled out | `t_rollback_complete` |
| | Alert closed by Cloud Monitoring | incident page |

## 5. Impact

Requests and errors in each phase, from `baseline`, `during`, and `recovery`. Share of the 30-day error budget spent (errors during the run divided by 1% of a month's expected requests at this traffic rate).

## 6. What went well, what did not

## 7. Hypothesis versus result

Predicted minutes to detection against observed. Account for the difference: metric sampling and ingestion delay, the gap between the harness reading and the alert email, anything about the window that was not as assumed.

## 8. Action items

| Action | Why | Owner | Done |
| --- | --- | --- | --- |
| Add a separate short-window alert for severe error rates | A full window of healthy traffic delays detection of a 30% error rate to about 28 minutes | SRE | |
