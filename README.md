# sre-reference-gke

The same small Flask service from [sre-reference-app](https://github.com/JadenRazo/sre-reference-app), rebuilt on Google Cloud: GKE Autopilot behind a Gateway API load balancer, a 99% availability SLO in Cloud Monitoring with fast and slow burn-rate alerts, keyless deploys from GitHub Actions, and a regression experiment driven by a Python harness instead of a Bash script.

> **Status: built and tested on a live GKE cluster on 2026-12-15 (UTC).** Results are below, the raw evidence is in [docs/evidence](docs/evidence), and the experiment is written up in the [postmortem](docs/postmortem-2026-12-15-injected-regression.md).

## Results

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

## What broke on build day

- **The trial billing account refused another project**, so the lab ran inside an existing one.
- **The workstation is arm64 and the nodes are amd64.** The image build moved to Cloud Build.
- **`make deploy` needed a standalone `kustomize`** that was not installed. It now edits the image with `sed` and uses the copy built into `kubectl`.
- **The SLO link returned 404.** The console wants the project number in that URL, not the service name alone.
- **`make soak-start` could not find the load balancer address.** GNU Make 4.3 does not pass exported variables to `$(shell)`, so the lookup ran without the project's kubeconfig.
- **The cluster preempted the app's pods twice.** The Deployment sets no priority, so system pods displaced them: `kube-dns` the first time, the managed Prometheus operator the second. The first time, the replacement landed in a new zone and was marked ready before the load balancer was health-checking that zone, which is the likely source of eight 503s. The second time, adding a node failed on a Compute Engine quota and one pod served alone for 5 min 56 s, with no 503s ([events](docs/evidence/preemption-events.txt)). A priority class for the app is the open fix.

## Start here

| If you want to | Read |
| --- | --- |
| Understand every piece and explain it to someone else | [docs/EXPLAINER.md](docs/EXPLAINER.md) |
| Build it, step by step, and collect evidence | [docs/BUILD-DAY.md](docs/BUILD-DAY.md) |
| Respond to an alert | [docs/RUNBOOK.md](docs/RUNBOOK.md) |
| Write up the experiment | [docs/postmortem-template.md](docs/postmortem-template.md) |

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
docs/                Explainer with diagrams, build-day run sheet, runbook, postmortem template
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
