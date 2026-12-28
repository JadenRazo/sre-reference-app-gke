# Postmortem: injected error-rate regression on sre-app (GKE)

Blameless, third person, past tense. Numbers come from `docs/evidence/` unless a row says otherwise.

| Field | Value |
| --- | --- |
| Date | 2026-12-15 (UTC) |
| Duration, injection to rollback complete | 25 min 13 s |
| Severity | SEV-3 (controlled experiment, no users) |
| Owner | SRE on-call |
| Status | Complete, action items open |

## 1. Summary

A harness raised the service's error rate from 0.5% to 30% to test whether a fast-burn SLO alert would catch it. The 1-hour burn rate crossed its 14.4 threshold 21 minutes after the change was fully rolled out, and the alert opened and emailed about 4 minutes after that. The harness had already started rolling back by then, because it read the burn rate directly instead of waiting for the alert.

## 2. Hypothesis (written before the run)

> alert fires when the 60-minute error rate exceeds 14.4%
>
> with 10 min of baseline at 0.5%, expect the crossing about 8.9 min after injection, plus metric ingestion delay

## 3. Method (taken from the harness configuration, written up after the run)

The harness sent about 5 requests a second through the load balancer: 10 minutes of baseline, then `ERROR_RATE=0.3` rolled out as a new revision. It read the burn rate every 30 seconds, held for 60 seconds after the threshold was crossed, ran `kubectl rollout undo`, and watched 5 minutes of recovery. Background load had been running for about an hour and was stopped just before the run.

## 4. Timeline (UTC)

| Time | Event | Source |
| --- | --- | --- |
| 02:51:17 | Baseline traffic started | `started_at` |
| about 03:01:17 | New revision with the 30% error rate began rolling out | `started_at` plus the 600 s baseline |
| 03:02:59 | Rollout finished; the harness counts this as injection | `t_inject` |
| 03:15:11 | 6-hour burn rate rose above 6 | Monitoring API |
| 03:19 | Slow-burn alert opened (ticket) | alert email |
| 03:24:11 | 1-hour burn rate rose above 14.4 | Monitoring API |
| 03:25:36 | Harness first read a value above 14.4 | `t_burn_exceeded` |
| 03:26:37 | Rollback issued | `t_rollback_started` |
| 03:28 | Fast-burn alert opened (page); email received the same minute | alert email, inbox |
| 03:28:12 | Previous revision fully rolled out | `t_rollback_complete` |
| 04:02:11 | 1-hour burn rate peaked at 21.4 | Monitoring API |
| 04:19 | Fast-burn alert closed after 51 minutes | alert email, incident page |

## 5. Impact

| Phase | Requests | Errors | Error rate |
| --- | --- | --- | --- |
| Baseline (includes the rollout, see section 6) | 3,502 | 73 | 2.1% |
| During | 7,091 | 2,153 | 30.4% |
| Recovery | 1,502 | 9 | 0.6% |

The 2,235 errors are about 1.7% of a 30-day error budget at the harness's rate of 5 requests a second. Requests sent during the 95-second rollback itself are not in any phase.

## 6. What went well, what did not

Went well:

- Both alerts fired and the page reached an inbox within the minute the incident opened.
- Rollback worked on the first attempt and the error rate returned to its baseline.

Did not go well:

- A 30% error rate ran for 25 minutes before anyone would have been paged.
- The ticket alert opened 9 minutes before the page. The service was about two hours old, so the 6-hour window held little more traffic than the 1-hour one while having a much lower threshold.
- The page stayed open for 51 minutes after the fix, and its burn rate kept rising for 34 of them. Healthy traffic from before the injection was leaving the window, and background load was off from 03:33 to 03:47 because of a failed restart.
- The harness overstates the baseline error rate. It closes the baseline when the rollout finishes, so 102 seconds of mixed old and new pods are counted as healthy traffic. It also starts the detection clock at that point, which makes detection look up to 1.7 minutes faster than it was.

## 7. Hypothesis versus result

Predicted 8.9 minutes to the threshold; observed 21.2 minutes, plus about 4 minutes for the alert to open.

- **The window was not as assumed.** The prediction allowed for 10 minutes of earlier traffic. The background load had left about 50 minutes of healthy requests in the 60-minute window. Redoing the calculation with the traffic actually present gives about 20 minutes, close to what happened.
- **Alerting delay.** The alert email quotes a burn rate of 14.557, which is the 03:24:11 data point, but the incident opened at 03:28. The policy has no hold duration, so the delay was on the alerting side. The slow-burn alert showed the same gap.

Not explained: the load balancer metric reported 500s in groups of eight, while application logs showed them one at a time.

## 8. Action items

| Action | Why | Owner | Done |
| --- | --- | --- | --- |
| Add a separate alert on a short window for severe error rates | Detection was slow because one hour of healthy traffic dilutes a new failure | SRE | |
| Require a 5-minute window as well as the 1-hour window on the fast-burn alert | Closes the page soon after a fix. It does not speed up detection | SRE | |
| Record injection when the change is issued, and leave the rollout out of the baseline | Baseline error rate and detection time were both distorted | SRE | |
| Feed the traffic already in the window to `predict` | The prediction was low by a factor of 2.4 | SRE | |
