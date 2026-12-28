# Evidence

Everything here was captured during the live run on 15 and 16 December 2026 (UTC). Console
screenshots show Pacific time, eight hours behind, so most of them say 14 or 15 December.

The Google Cloud project's id and number and the load balancer's address are covered in the
screenshots and replaced by `PROJECT_ID` and `PROJECT_NUMBER` in the text files. Nothing else was
changed. Image tags such as `f79f6aa` come from before this repository was prepared for
publication, so they don't match a commit here. The runbook links in the alert emails point to the
project's earlier name, `sre-reference-gke`. The runbook is now [docs/RUNBOOK.md](../RUNBOOK.md).

## Before the experiment

| File | What it shows |
| --- | --- |
| [01](01-before-slo-overview.png), [04](04-slo-page-before-experiment.png) | The 99% SLO with both alerts attached and none firing |
| [02](02-before-slow-burn-policy.png), [03](03-before-fast-burn-policy.png) | The slow-burn and fast-burn alert policies |
| [hypothesis.txt](hypothesis.txt) | When the alert should fire, written before the run |

## The experiment

| File | What it shows |
| --- | --- |
| [06](06-experiment-spike.png) | The error share rising past the threshold and falling after the rollback |
| [07](07-alert-email.png), [alert-emails.txt](alert-emails.txt) | The page as it arrived by email, and the text of all three messages |
| [08](08-incident.png) | The incident, open for 51 minutes |
| [09](09-experiment-recovery.png) | Traffic back at its baseline |
| [regression-timeline.json](regression-timeline.json) | Every reading the harness took |

## Lost pods

| File | What it shows |
| --- | --- |
| [05](05-pod-kill-dashboard.png), [pod-kill-events.txt](pod-kill-events.txt) | A pod deleted by hand under load |
| [preemption-events.txt](preemption-events.txt) | A pod pushed out by the cluster, and a failed attempt to add a node |

## Deploys and the long run

| File | What it shows |
| --- | --- |
| [10](10-keyless-deploy.png), [11](11-keyless-rollback.png) | Deploy and rollback from GitHub Actions with no stored key |
| [12](12-soak-slo.png), [13](13-soak-dashboard.png) | About 22 hours of background traffic, with the error budget overspent by the experiment |
