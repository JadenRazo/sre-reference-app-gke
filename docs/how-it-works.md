# How it works

The design of this lab piece by piece: how a request travels, how a deploy signs in without a
key, how the alerts are calculated, and how the experiment runs. For the measured results, read
the [README](../README.md) and the [postmortem](postmortem-2026-12-15-injected-regression.md).

## 1. The request path

```mermaid
flowchart LR
  user(["Client or load generator"])
  subgraph gcp["GCP project"]
    lb["Global external Application Load Balancer<br/>created by the Gateway"]
    subgraph gke["GKE Autopilot cluster in a VPC subnet"]
      gw["Gateway, HTTPRoute, HealthCheckPolicy"]
      svc["Service sre-app (ClusterIP)"]
      p1["Pod 1, Flask app"]
      p2["Pod 2, Flask app"]
    end
    ar[("Artifact Registry")]
    logs[("Cloud Logging")]
    mon[("Cloud Monitoring")]
  end
  user -->|"HTTP port 80"| lb
  lb -->|"straight to pod IPs"| p1
  lb --> p2
  gw -.->|"describes the load balancer"| lb
  svc -.->|"selects pods by label"| p1
  svc -.-> p2
  ar -.->|"image pull"| p1
  ar -.-> p2
  p1 -->|"JSON log lines"| logs
  p2 --> logs
  lb -->|"request counts by response class"| mon
```

What each piece does and why it is there:

| Piece | What it does | Why this choice | AWS counterpart |
| --- | --- | --- | --- |
| GKE Autopilot | Runs the pods. Google manages the nodes and bills per pod request. | No node pools to size or patch for a two-pod lab. | ECS Fargate |
| Deployment | Keeps two copies running and replaces them one at a time on change. | `maxUnavailable: 0` means a rollout never reduces capacity. | ECS service |
| Service (ClusterIP) | Gives the pods a stable name and selects them by label. | The Gateway needs a Service to point at. It does not need a node port. | Target group membership |
| Gateway + HTTPRoute | A Kubernetes description of a load balancer and its routing. GKE reads it and builds a real Google load balancer. | Gateway API is the current standard; Ingress is the older one. | ALB and listener rules |
| HealthCheckPolicy | Tells the load balancer to probe `/health` on port 8080. | Without it the load balancer probes `/`, which fails on purpose some of the time. | Target group health check |
| Network endpoint groups | The load balancer sends traffic directly to pod IPs, skipping node-level forwarding. | Fewer hops and the load balancer knows about each pod's health. | `awsvpc` task networking with IP targets |
| PodDisruptionBudget | Blocks voluntary evictions that would leave fewer than one pod. | Autopilot upgrades nodes on its own schedule. | Deployment minimum healthy percent |
| Artifact Registry | Stores the container image. | Nodes pull with a dedicated service account that can only read this repository. | ECR |
| Dedicated node service account | Identity the nodes use for logs, metrics, and image pulls. | The default one often has project-wide Editor. | Task execution role |

Two details that are easy to miss:

- **Readiness versus load balancer health.** Kubernetes uses the readiness probe to decide whether a pod belongs in the Service. The Google load balancer runs its own separate health check. Both point at `/health`. If only one were configured, a pod could be "Ready" to Kubernetes while the load balancer refuses to send to it, or the reverse.
- **The `preStop` sleep.** When a pod is told to stop, the load balancer takes a few seconds to notice. The 15-second sleep keeps the old pod answering during that gap so in-flight and late-arriving requests do not fail.

## 2. How a deploy happens with no stored keys

```mermaid
sequenceDiagram
  participant You
  participant GH as GitHub Actions job
  participant STS as Google Security Token Service
  participant SA as Deployer service account
  participant AR as Artifact Registry
  participant GKE as GKE cluster
  You->>GH: Run the deploy workflow
  GH->>GH: Request an OIDC token signed by GitHub
  GH->>STS: Present the token to the Workload Identity provider
  STS-->>GH: Federated token, only if the repository claim matches
  GH->>SA: Ask to impersonate the deployer
  SA-->>GH: Access token valid for about an hour
  GH->>AR: Push image tagged with the commit SHA
  GH->>GKE: kubectl apply, then wait for the rollout
  GH->>GKE: Smoke test /health through the load balancer
```

There are two locks:

1. The provider's `attribute_condition` rejects any token that does not come from this repository's `main` branch. A fork, another branch, or a different repository with a copied workflow file fails here.
2. The IAM binding on the deployer service account grants impersonation only to principals from this repository.

Nothing long-lived exists to leak. The four values stored as GitHub repository variables are identifiers, not secrets.

## 3. The SLO and the two alerts

```mermaid
flowchart TD
  req["Every request through the load balancer"] --> m["Metric: https/request_count<br/>labelled with response class"]
  m --> sli["SLI: share of requests that are not 5xx"]
  sli --> slo["SLO: SLI is at least 99% over a rolling 30 days<br/>so the error budget is 1%"]
  slo --> br["Burn rate: error rate in a window, divided by 1%"]
  br --> fast{"Last 1 hour above 14.4?"}
  br --> slow{"Last 6 hours above 6?"}
  fast -->|yes| page["Fast-burn alert, treated as a page"]
  slow -->|yes| ticket["Slow-burn alert, treated as a ticket"]
  page --> email["Email with a link to the runbook"]
  ticket --> email
```

### The vocabulary

- **SLI** (indicator): the measurement. Here, the share of requests that did not get a 5xx.
- **SLO** (objective): the target for the SLI. Here, 99% over 30 days.
- **Error budget**: what the SLO lets you get wrong. 100% minus 99% is 1% of requests.
- **Burn rate**: how fast you are spending the budget compared with "exactly on target". Error rate divided by budget. At a 1% error rate the burn rate is 1 and the budget lasts exactly 30 days. At 2% it is 2 and the budget lasts 15 days.

### Where 14.4 and 6 come from

They are picked so that each alert means "a fixed share of the month's budget is gone".

| Alert | Window | Burn rate | Error rate that triggers it | Budget spent in that window | Budget gone in |
| --- | --- | --- | --- | --- | --- |
| Fast | 1 hour | 14.4 | 14.4% | 2% of the month | 50 hours |
| Slow | 6 hours | 6 | 6% | 5% of the month | 5 days |

The arithmetic for the fast one: a 30-day month has 720 hours. Spending 2% of the budget in 1 hour means burning at 0.02 × 720 = 14.4 times the sustainable rate. For the slow one: 5% in 6 hours is 0.05 × 720 / 6 = 6. `harness/regress/burn.py` has these as functions with tests.

Why two alerts: a single threshold is either too twitchy or too slow. The fast alert catches an outage within minutes. The slow alert catches a smaller problem that would never trip the fast one but would still use up the month.

### Why measure at the load balancer

It sees what the user sees. If both pods are down, the application logs nothing, but the load balancer still records the failed requests. The cost is that this SLI cannot say whether a failure came from the app or from something between the load balancer and the pod.

### What changed from the AWS build, and why

The AWS version ran with a 5% baseline error rate against a 99% SLO. That means it was out of compliance all the time (5 times over budget), and the slow-burn threshold of 6 sat just above the baseline. Here the baseline is 0.5%, a burn rate of 0.5, so the budget is healthy until the experiment spends it. A demo signal should not break the thing it is demonstrating.

## 4. The experiment

```mermaid
sequenceDiagram
  participant H as Harness
  participant K as Deployment
  participant L as Load balancer
  participant M as Cloud Monitoring
  Note over H: Phase 1 baseline, 10 minutes at 5 requests per second
  H->>L: Steady traffic, about 0.5% errors
  Note over H: Phase 2 inject
  H->>K: kubectl set env ERROR_RATE=0.30
  K-->>H: New revision rolled out, T_INJECT recorded
  Note over H: Phase 3 observe
  loop every 30 seconds
    H->>M: Read the 60-minute burn rate
    M-->>H: Current value
  end
  M-->>H: Value above 14.4, T_BURN_EXCEEDED recorded
  Note over H: Phase 4 roll back
  H->>K: kubectl rollout undo
  K-->>H: Previous revision restored, T_ROLLBACK recorded
  Note over H: Phase 5 recover, 5 minutes
  H->>L: Steady traffic, errors back to baseline
  H->>H: Write regression-timeline.json
```

### How fast should the alert fire?

The alert looks at every request in the last hour. Healthy requests already in that window dilute the bad ones. So detection time depends on how much healthy traffic came first:

| Healthy traffic before injection | Time from injection to crossing 14.4 |
| --- | --- |
| None | Immediately (the window holds only bad traffic) |
| 10 minutes | About 9 minutes |
| A full hour or more | About 28 minutes |

Add the metric delay on top: load balancer metrics are sampled every minute and take a few more minutes to become visible.

`python -m regress predict --baseline-minutes 10` computes this, and the harness writes the prediction into the timeline before it starts. In the recorded run it
predicted 8.9 minutes and the threshold was crossed after 21.2. The window held about 50 minutes
of healthy background traffic, not the 10 the prediction assumed. The
[postmortem](postmortem-2026-12-15-injected-regression.md) works through the difference.

This comes straight from the AWS build. There the hypothesis was 60 to 70 minutes and the alarm fired at 3 minutes 5 seconds, because the window held almost no healthy traffic. That postmortem concluded the window is a maximum that depends on what is already in it, not a minimum. This repo turns that finding into a tested function.

The practical point for a real service: a 30% error rate on a service with a full hour of healthy history takes almost half an hour to page on the 1-hour window. That is why production setups pair each long window with a short one (for example 1 hour and 5 minutes). This lab does not. It is the first thing to add.

### Action items from the AWS postmortem that this repo closes

| AWS postmortem said | Here |
| --- | --- |
| The hypothesis about alarm latency was wrong; the docs should explain dilution | `predict_detection_minutes` in `harness/regress/burn.py`, with tests, and the table above |
| The traffic generator's counters were lost when the script was killed | The harness keeps every result in memory and writes the timeline on every exit path |
| Rollback needed local cloud credentials | `.github/workflows/rollback.yml` rolls back from GitHub with the same keyless identity |
| The dashboard did not show the alarm threshold | The 5xx chart draws a line at 14.4% |

Still open, same as before: no latency alert.

### What the harness guarantees

- It rolls back whenever an injection has started, including on Ctrl-C and on errors.
- If it cannot read Cloud Monitoring, it notes that once and keeps going with its own client-side error rate.
- After the rollback it checks that `ERROR_RATE` is back to the original value and flags it if not.
- Everything that touches the outside world (kubectl, HTTP, the clock) is passed in, so the tests run the whole experiment in milliseconds with fakes.

## 5. Design questions

**Why Autopilot and not Standard?**
For two pods there is nothing to tune at the node level, and Autopilot removes node patching and sizing. The trade is less control: no privileged pods, no custom node images, and billing per pod request.

**What happens on `kubectl apply` of the Gateway?**
The GKE Gateway controller sees it and creates a forwarding rule, a target proxy, a URL map, a backend service, a health check, and network endpoint groups in the project. Those are real Compute Engine resources that Terraform does not know about, which is why teardown deletes the Kubernetes objects first.

**The pods are healthy, but the load balancer returns 502 or 503. What to check first?**
The HealthCheckPolicy path and port, `gcloud compute backend-services get-health`, and whether the firewall rule for Google's health check ranges exists. Pod readiness and load balancer health are separate systems.

**What does the SLI miss?**
Anything the client experiences before the load balancer (DNS, their network) and slow responses that still return 200, because there is no latency SLO. It also cannot separate app faults from network faults behind the load balancer.

**Why `rollout undo` instead of setting the variable back?**
It is the general rollback. It works the same whether the bad change was an environment variable or a bad image, and it is the step in the runbook. The harness then checks that the value returned to baseline.

**What would have to change for production?**
HTTPS with a managed certificate, private nodes, a priority class for the app, a latency SLO, short-window alert conditions, autoscaling, and a second region.

## 6. Glossary

| Term | Meaning here |
| --- | --- |
| NEG | Network endpoint group. A list of pod IP and port pairs the load balancer sends to directly. |
| URL map | The load balancer's routing table. Its name is the label used to filter metrics to this service. |
| Revision | One version of a Deployment's pod template. Each change creates a new one; `rollout undo` returns to the previous one. |
| Workload Identity Federation | Letting an outside identity (a GitHub job) obtain Google credentials without a key. Not the same as GKE Workload Identity, which does the equivalent for pods. |
| Custom service | The object in Cloud Monitoring that an SLO attaches to. It is only a named container. |
| Lookback | The window a burn-rate alert evaluates, 60 minutes or 360 minutes here. |
