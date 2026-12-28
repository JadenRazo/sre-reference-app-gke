# Build it yourself

About four hours, most of it waiting. The steps are in order, and each one lists what to save as
evidence. This is the sheet the recorded run followed on 15 December 2026 (UTC); what went wrong
that day is in the [README](../README.md#what-broke-on-build-day).

This creates billable resources. Step 10 removes them.

## Before you start

Tools on the machine you will work from: `gcloud`, `kubectl` (its built-in kustomize is enough), `terraform` 1.9 or newer, Python 3.11 or newer, `make`. Docker is not needed: the image is built in Cloud Build, so the CPU type of your own machine does not matter.

On a machine without a browser, add `--no-launch-browser` to both login commands and paste the code back.

```sh
gcloud auth login
gcloud auth application-default login        # Terraform uses this
gcloud projects create YOUR_PROJECT_ID --name "sre-reference-app-gke"
gcloud config set project YOUR_PROJECT_ID
```

Link the project to a billing account in the console (Billing > My projects). Use a new project, so teardown is clean and nothing else is at stake.

```sh
export PROJECT=YOUR_PROJECT_ID
export EMAIL=you@example.com
export KUBECONFIG=$PWD/.kubeconfig     # the Makefile uses this file too; keeps this cluster apart from any other
gcloud services enable compute.googleapis.com cloudresourcemanager.googleapis.com --project $PROJECT
```

Run the deploy and rollback workflows from `main`: the identity pool rejects tokens from any other branch.

## Step 1. Prove what can be proven offline (10 minutes)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r app/requirements-dev.txt pytest
make test
terraform -chdir=infra/platform init -backend=false && terraform -chdir=infra/platform validate
terraform -chdir=infra/monitoring init -backend=false && terraform -chdir=infra/monitoring validate
kubectl kustomize k8s/base > /dev/null && echo manifests render
```

If `terraform validate` reports an unknown argument, the provider has changed since this was written: read the resource's page in the provider docs and fix it.

## Step 2. Platform (15 to 20 minutes)

```sh
make platform PROJECT=$PROJECT
```

`make platform` first runs `make state`, which creates a versioned bucket named `PROJECT-tfstate` for Terraform state.

Read the plan before typing `yes`. You should see about 31 resources: 10 API enablements, a network and subnet, a registry, three service accounts (nodes, build, deployer) and their bindings, the build source bucket, the cluster, and the identity pool and provider.

Evidence: the plan summary line, and the cluster page showing Autopilot mode.

## Step 3. Look around the cluster (10 minutes)

```sh
make credentials PROJECT=$PROJECT
kubectl get nodes                 # may be empty: Autopilot adds nodes when pods need them
kubectl get gatewayclass          # gke-l7-global-external-managed must be listed
kubectl get crd | grep -E "gateway|healthcheck"
```

If the gateway classes are missing, the Gateway API is still installing. It can take a while after cluster creation.

## Step 4. Image (5 minutes)

```sh
make image PROJECT=$PROJECT
```

This uploads `app/` to the build source bucket and runs `cloudbuild.yaml` as the build service account. Follow the log link it prints.

Evidence: the build in Cloud Build history showing the service account it ran as, and the image in Artifact Registry with its tag.

## Step 5. Deploy (10 to 15 minutes)

```sh
make deploy PROJECT=$PROJECT
kubectl -n sre-app get pods -o wide          # two pods, ideally in different zones
kubectl -n sre-app get gateway sre-app -w    # wait for an ADDRESS and PROGRAMMED=True
```

`make deploy` edits `k8s/base/kustomization.yaml` to point at your image. Do not commit that change.

The load balancer takes several minutes to start answering after the address appears. Then:

```sh
ADDRESS=$(make -s address)
curl -i http://$ADDRESS/health
for i in $(seq 1 200); do curl -s -o /dev/null -w '%{http_code}\n' http://$ADDRESS/; done | sort | uniq -c
```

Expect roughly one 500 in 200 (the 0.5% baseline).

By hand, in the console: Network services > Load balancing. Open the load balancer GKE created and find its URL map name, backend service, and health check. Run `gcloud compute backend-services get-health NAME --global` and see both pods healthy.

Evidence: `kubectl get pods -o wide`, the Gateway status, the load balancer page, the curl tally.

## Step 6. Monitoring (5 minutes, then wait)

```sh
make monitoring PROJECT=$PROJECT EMAIL=$EMAIL
terraform -chdir=infra/monitoring output slo_console_url
```

Open the SLO page. It shows no data until the load balancer metrics arrive, which needs traffic. Start the in-cluster load generator (about four requests a second) and leave it running; it is also what builds the multi-day SLO history:

```sh
make soak-start
kubectl -n sre-loadgen logs deploy/loadgen --tail=5   # silent is normal
```

Open Metrics Explorer and chart `loadbalancing.googleapis.com/https/request_count` grouped by `response_code_class`. Seeing the 200 and 500 series there confirms the SLO's filters match real data.

Evidence: the SLO page with compliance near 99.5%, both alert policies listed, the dashboard.

## Step 7. Kill a pod under load (10 minutes)

This repeats the 78-second test from the AWS build. Keep the load generator from step 6 running, then:

```sh
kubectl -n sre-app get pods -w &
date -u +%T; kubectl -n sre-app delete pod $(kubectl -n sre-app get pods -o name | head -1 | cut -d/ -f2)
```

Record the time from the delete to the replacement pod showing `1/1 Running`. Check the dashboard: did the 5xx share move at all?

Evidence: the timestamps, and the dashboard during the event.

## Step 8. The experiment (35 minutes)

State the hypothesis first and save the output:

```sh
mkdir -p docs/evidence
make -s predict | tee docs/evidence/hypothesis.txt
```

Stop the load generator from step 6 (the harness sends its own traffic), then:

```sh
make soak-stop
make experiment PROJECT=$PROJECT
```

When it finishes, `make soak-start` resumes the soak. The gap and the injected errors will be visible in the SLO history; say so in the write-up.

It runs 10 minutes of baseline, injects a 30% error rate, polls the burn rate every 30 seconds, rolls back a minute after the threshold is crossed, and watches recovery for 5 minutes. Ctrl-C at any point after injection still rolls back.

While it runs, watch three things: the harness output, the dashboard, and your inbox. Note the time the alert email arrives. The email time and the harness's `t_burn_exceeded` will differ; explaining that gap is part of the postmortem.

```sh
cp harness/regression-timeline.json docs/evidence/
```

Evidence: the timeline JSON, the alert email, the incident page in Monitoring > Alerting, the dashboard across the whole run.

## Step 9. Keyless deploy from GitHub (15 minutes, optional)

In a fork, first set `github_repository` in `infra/platform` to your own `owner/name`, or Google rejects the token.

Set four repository variables from the Terraform outputs (`terraform -chdir=infra/platform output`): `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_WIF_PROVIDER`, `GCP_DEPLOYER_SA`. Then run the `deploy` workflow from the Actions tab.

Then run the `rollback` workflow once. It performs the runbook's rollback from GitHub, so an on-call engineer with no cloud credentials on their laptop can still roll back.

Evidence: both green workflow runs, and the "Authenticate to Google Cloud" step showing no key was used.

## Step 10. Tear down (15 minutes)

```sh
make teardown PROJECT=$PROJECT
```

The order matters. The Gateway's load balancer was created by GKE, not Terraform, so the Kubernetes objects go first; otherwise the network cannot be deleted. Then verify nothing is left billing:

```sh
gcloud container clusters list
gcloud compute forwarding-rules list
gcloud compute backend-services list
gcloud compute networks list
```

All four should be empty. If you are done with the project entirely, `gcloud projects delete $PROJECT` is the certain way.

## Step 11. Write it up (the same day)

Copy `docs/postmortem-template.md` to `docs/postmortem-YYYY-MM-DD-injected-regression.md` and fill
it in from the timeline, the alert email and the dashboard. Write down what broke as well.

## If something goes wrong

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `terraform apply` fails on an API not enabled | API enablement had not finished | Run apply again |
| Cluster create fails on quota | Quota in that region | Try another region with `REGION=us-central1` |
| Pods stuck `Pending` for a few minutes | Autopilot is adding a node | Wait; `kubectl describe pod` shows the scale-up event |
| `make image` fails with a permission error | The build identity is missing a role, or your account cannot act as it | The error names the permission; compare with `infra/platform/build.tf` |
| Pods `ImagePullBackOff` | Wrong image path, or the node service account cannot read the registry | Compare the image in `kubectl describe pod` with `terraform output image_repository` |
| Pod rejected by Pod Security | A securityContext field does not meet `restricted` | The error names the field; fix it in `deployment.yaml` |
| Gateway has no address after 10 minutes | Gateway API not ready, or the class name is wrong | `kubectl describe gateway sre-app -n sre-app` and read the events |
| Address answers 502 or 503 | Health check failing or still warming up | `kubectl get healthcheckpolicy -n sre-app -o yaml`, then `get-health` on the backend service |
| SLO create fails on a filter | Filter syntax | Build the same filter in Metrics Explorer, copy what works, adjust `infra/monitoring/main.tf` |
| SLO page shows no data | No traffic yet, or metrics still arriving | Send traffic for 10 minutes |
| Dashboard resource fails | A chart definition the API rejects | Comment out `dashboard.tf`, continue, fix later |
| Harness prints `burn=n/a` | It cannot read the Monitoring API | The run continues on client-side numbers; check `gcloud auth print-access-token` works and the SLO name is right |
| Re-apply fails on the identity pool | Deleted pool ids stay reserved for 30 days | `export TF_VAR_wif_pool_id=github2`, then `make platform` |
| Network delete fails at teardown | Load balancer pieces or firewall rules left by GKE | List and delete leftover forwarding rules, backend services, NEGs, and `gke-` or `gkegw` firewall rules, then destroy again |

## What it costs

The main meters are the load balancer forwarding rule, the two pods' CPU and memory, and the cluster management fee (one Autopilot cluster per billing account is covered by the GKE free tier). Check Billing > Reports the day after teardown to confirm it stopped.
