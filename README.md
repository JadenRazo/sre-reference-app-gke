# sre-reference-app-gke

I took a small service I had run on AWS, rebuilt it on Google Kubernetes Engine, and broke it on
purpose to see whether the alerts would catch it. They did, 25 minutes later. The
[postmortem](docs/postmortem-2026-12-15-injected-regression.md) explains why that is too slow and
what would fix it.

It runs on GKE Autopilot behind a Gateway API load balancer, with a 99% availability target in
Cloud Monitoring, two burn-rate alerts, and deploys from GitHub Actions that use no stored key.

![Cloud Monitoring dashboard during the experiment. The share of failed requests jumps from near zero to as much as 50 percent, crosses the alert threshold, and drops back after the rollback.](https://cdn.jsdelivr.net/gh/JadenRazo/sre-reference-app-gke@da6f1586c68b39463464501d507ad212e927e9c4/docs/evidence/06-experiment-spike.png)

> **This was a short lab, not a running service.** The results, screenshots and logs are from 15
> and 16 December 2026 (UTC). There is no live address to visit. All of the raw material is in
> [docs/evidence](docs/evidence).

## At a glance

- **Measured, not claimed:** one injected failure, with the alert times, the rollback and the postmortem in the repository
- **No stored cloud key:** GitHub Actions deploys and rolls back with short-lived tokens, from the `main` branch only
- **Two burn-rate alerts** on a 99% availability SLO, measured at the load balancer
- **Everything in code:** Terraform for the platform and the monitoring, Kustomize for the app

## Architecture

[![Architecture. Clients reach a global load balancer that a Kubernetes Gateway creates. It sends requests straight to two Flask pods in a GKE Autopilot cluster. Request counts go to Cloud Monitoring, where a 99 percent SLO drives a page and a ticket alert by email. GitHub Actions signs in with Workload Identity, pushes the image and rolls it out.](https://cdn.jsdelivr.net/gh/JadenRazo/sre-reference-app-gke@569723753b5232d29b01634710ef81f93ce136e3/docs/diagrams/architecture.png)](docs/diagrams/architecture.svg)

| Part | Job |
| --- | --- |
| **Gateway and load balancer** | One Kubernetes description that GKE turns into a real Google load balancer |
| **Two pods** | The Flask service, non-root with a read-only file system. A rollout never drops below two |
| **Artifact Registry** | Holds the images, tagged with the commit that built them |
| **Cloud Monitoring** | The SLO, the dashboard and both alerts, fed by the load balancer's own request counts |

[How it works](docs/how-it-works.md) goes through every piece, the keyless sign-in and the maths
behind the two alerts. The pictures open as zoomable SVG files when you click them.

## The experiment

[![Timeline of the experiment on 15 December 2026. 30 percent of requests start failing at 03:03. A ticket opens at 03:19, the page threshold is crossed at 03:24, the rollback starts at 03:26 and the page arrives at 03:28. The alert closes at 04:19.](https://cdn.jsdelivr.net/gh/JadenRazo/sre-reference-app-gke@569723753b5232d29b01634710ef81f93ce136e3/docs/diagrams/experiment.png)](docs/diagrams/experiment.svg)

| Test | Result |
| --- | --- |
| 30% error rate injected, time until the 1-hour burn rate crossed 14.4 | 21 min (predicted 8.9) |
| Time until the page arrived by email | 25 min |
| Rollback, from command to fully rolled out | 95 s |
| Pod deleted by hand under load | Replacement serving in about 12 s, no 5xx seen at the load balancer |
| Pod preempted by the cluster under load | 8 responses with a 503 at the load balancer |
| Background traffic for about 22 hours after the experiment | Hourly burn rate stayed below 1, so errors were within the SLO. The 30-day error budget was still overspent (-64%) from the experiment |
| Deploy from GitHub Actions with no stored key | 4 min 30 s |
| Rollback from GitHub Actions with no stored key | 44 s |

## Delivery

[![Three lanes. Every change runs pytest, Terraform validation and a manifest build with no cloud access. The deploy workflow trades a GitHub token for a short-lived Google token, pushes the image, rolls it out and tests it through the load balancer. The rollback workflow signs in the same way and restores the previous revision.](https://cdn.jsdelivr.net/gh/JadenRazo/sre-reference-app-gke@569723753b5232d29b01634710ef81f93ce136e3/docs/diagrams/delivery.png)](docs/diagrams/delivery.svg)

## What broke on build day

- **The billing account refused another project**, so the lab ran inside an existing one.
- **The workstation is arm64 and the nodes are amd64.** The image build moved to Cloud Build.
- **`make deploy` needed a standalone `kustomize`** that was not installed. It now edits the image with `sed` and uses the copy built into `kubectl`.
- **The SLO link returned 404.** The console wants the project number in that URL, not the service name alone.
- **`make soak-start` could not find the load balancer address.** GNU Make 4.3 does not pass exported variables to `$(shell)`, so the lookup ran without the project's kubeconfig.
- **The cluster preempted the app's pods twice.** The Deployment sets no priority, so system pods displaced them: `kube-dns` the first time, the managed Prometheus operator the second. The first time, the replacement landed in a new zone and was marked ready before the load balancer was health-checking that zone, which is the likely source of eight 503s. The second time, adding a node failed on a Compute Engine quota and one pod served alone for 5 min 56 s, with no 503s ([events](docs/evidence/preemption-events.txt)). A priority class for the app would fix this and is still open.

## Read more

| If you want to | Read |
| --- | --- |
| Understand the design | [docs/how-it-works.md](docs/how-it-works.md) |
| See what happened in the experiment | [Postmortem](docs/postmortem-2026-12-15-injected-regression.md) |
| Check the raw evidence | [docs/evidence](docs/evidence) |
| Build it in your own project | [docs/build-guide.md](docs/build-guide.md) |
| Respond to an alert | [docs/RUNBOOK.md](docs/RUNBOOK.md) |

## What is different from the AWS build

| | sre-reference-app (AWS) | this repo (GCP) |
| --- | --- | --- |
| Compute | ECS Fargate, 2 tasks | GKE Autopilot, 2 pods |
| Load balancer | ALB | Global external Application Load Balancer, created by a Kubernetes Gateway |
| SLI source | ALB CloudWatch metrics | Load balancer `request_count` metric |
| SLO and alerts | CloudWatch metric math alarms | Cloud Monitoring SLO with `select_slo_burn_rate` alert policies |
| Keyless CI | IAM OIDC provider and role | Workload Identity Federation and a deployer service account |
| Experiment driver | 13K Bash script | Python package with unit tests (`harness/`) |
| Baseline error rate | 5%, which permanently violated its own 99% SLO | 0.5%, inside the SLO, so the budget is only spent during the experiment |
| Rollback without local credentials | Not possible (open action item) | `rollback` workflow |

## Layout

```
app/                 Flask service, Dockerfile, pytest suite (carried over unchanged)
k8s/base/            Namespace, Deployment, Service, PodDisruptionBudget, Gateway, HTTPRoute, HealthCheckPolicy
k8s/loadgen/         Background traffic for the SLO soak (make soak-start, make soak-stop)
infra/platform/      Terraform: APIs, VPC, GKE Autopilot, Artifact Registry, node, build and deployer identities
cloudbuild.yaml      Image build in Cloud Build, run as its own service account
infra/monitoring/    Terraform: SLO, fast and slow burn-rate alerts, email channel, dashboard
harness/             Python regression harness (stdlib only) and its tests
docs/                How it works, build guide, runbook, postmortem, evidence
.github/workflows/   ci.yml (tests, terraform validate, kustomize build), deploy.yml and rollback.yml (manual, keyless)
```

## Quick check without a cloud account

```sh
make test                                   # both pytest suites
cd harness && python -m regress predict     # when should the alert fire?
kubectl kustomize k8s/base                  # render the manifests
```

## Known limits

- HTTP only. No certificate, no HTTPS listener.
- Public nodes, public control-plane endpoint. A production cluster would use private nodes and authorized networks.
- Terraform state is in a versioned GCS bucket in the same project, outside Terraform, so `make teardown` leaves it behind.
- The SLI is measured at the load balancer, so it cannot tell a bad pod from a bad network path between the load balancer and the pod.
- One region. A regional outage takes the service down.
- No autoscaling. Two replicas, fixed.

## License

MIT
