# sre-reference-gke

The same small Flask service from [sre-reference-app](https://github.com/JadenRazo/sre-reference-app), rebuilt on Google Cloud: GKE Autopilot behind a Gateway API load balancer, a 99% availability SLO in Cloud Monitoring with fast and slow burn-rate alerts, keyless deploys from GitHub Actions, and a regression experiment driven by a Python harness instead of a Bash script.

> **Status: scaffold, not yet applied.** The Python is tested (63 tests pass). The Terraform and manifests are syntax-checked but have not been run against a real project. `docs/BUILD-DAY.md` is the run sheet for the first apply. Replace this note with dated results once the build is done.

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
- Terraform state is in a versioned GCS bucket in the same project, so it is deleted with the project.
- The SLI is measured at the load balancer, so it cannot tell a bad pod from a bad network path between the load balancer and the pod.
- One region. A regional outage takes the service down.
- No autoscaling. Two replicas, fixed.

## License

MIT
