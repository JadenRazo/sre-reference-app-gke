# Every target prints the command it runs, so the Makefile doubles as a cheat sheet.
# Required: PROJECT. Optional: REGION (default us-west1), TAG (default current commit).

REGION ?= us-west1
TAG    ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
IMAGE   = $(REGION)-docker.pkg.dev/$(PROJECT)/sre-app/sre-app
ADDRESS = $(shell KUBECONFIG=$(CURDIR)/.kubeconfig kubectl --namespace sre-app get gateway sre-app -o jsonpath='{.status.addresses[0].value}' 2>/dev/null)

# kubectl, kustomize and the harness all read this file instead of ~/.kube/config,
# so nothing here can act on another cluster by accident.
export KUBECONFIG := $(CURDIR)/.kubeconfig

# Names that infra/platform also derives from the project id.
STATE_BUCKET = $(PROJECT)-tfstate
BUILD_BUCKET = $(PROJECT)-build-source
BUILD_SA     = projects/$(PROJECT)/serviceAccounts/sre-app-build@$(PROJECT).iam.gserviceaccount.com

.PHONY: help guard-project test state platform monitoring credentials image deploy address soak-start soak-stop predict experiment teardown

help:
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

guard-project:
	@test -n "$(PROJECT)" || (echo "set PROJECT=<gcp project id>" && exit 1)

test: ## run both Python test suites
	cd app && python -m pytest -q
	cd harness && python -m pytest -q

state: guard-project ## create the versioned bucket that holds Terraform state (safe to repeat)
	gcloud storage buckets describe gs://$(STATE_BUCKET) --project $(PROJECT) >/dev/null 2>&1 || \
		gcloud storage buckets create gs://$(STATE_BUCKET) --project $(PROJECT) --location $(REGION) \
			--uniform-bucket-level-access --public-access-prevention
	gcloud storage buckets update gs://$(STATE_BUCKET) --project $(PROJECT) --versioning

platform: guard-project state ## create network, cluster, registry, build and deploy identities
	terraform -chdir=infra/platform init -backend-config=bucket=$(STATE_BUCKET) -backend-config=prefix=platform
	terraform -chdir=infra/platform apply -var project_id=$(PROJECT) -var region=$(REGION)

credentials: guard-project ## point kubectl at the cluster
	gcloud container clusters get-credentials sre-app-gke --region $(REGION) --project $(PROJECT)

image: guard-project ## build the image in Cloud Build (amd64) and push it
	gcloud builds submit app --project $(PROJECT) --config cloudbuild.yaml \
		--service-account $(BUILD_SA) \
		--gcs-source-staging-dir gs://$(BUILD_BUCKET)/source \
		--substitutions _IMAGE=$(IMAGE):$(TAG)

deploy: guard-project ## apply the manifests with the image just pushed
	@# Same effect as `kustomize edit set image`, without needing the standalone kustomize binary.
	sed -i -E 's|^( *newName: ).*|\1$(IMAGE)|; s|^( *newTag: ).*|\1$(TAG)|' k8s/base/kustomization.yaml
	kubectl apply -k k8s/base
	kubectl --namespace sre-app rollout status deployment/sre-app --timeout=300s

address: ## print the load balancer address once the Gateway has one
	@echo $(ADDRESS)

monitoring: guard-project ## create the SLO, both burn-rate alerts, and the dashboard (needs EMAIL)
	@test -n "$(EMAIL)" || (echo "set EMAIL=<where alerts go>" && exit 1)
	terraform -chdir=infra/monitoring init -backend-config=bucket=$(STATE_BUCKET) -backend-config=prefix=monitoring
	terraform -chdir=infra/monitoring apply -var project_id=$(PROJECT) -var alert_email=$(EMAIL)

soak-start: ## steady background traffic through the load balancer, for SLO history
	@test -n "$(ADDRESS)" || (echo "the Gateway has no address yet" && exit 1)
	kubectl apply -k k8s/loadgen
	kubectl --namespace sre-loadgen set env deployment/loadgen TARGET=http://$(ADDRESS)/

soak-stop: ## stop the background traffic (do this before the experiment)
	kubectl delete -k k8s/loadgen --ignore-not-found

predict: ## state the hypothesis before the experiment
	cd harness && python -m regress predict --baseline-minutes 10

experiment: guard-project ## run the regression experiment end to end (about 30 minutes)
	cd harness && python -m regress run \
		--url http://$(ADDRESS)/ \
		--project $(PROJECT) \
		--slo-name "$$(terraform -chdir=../infra/monitoring output -raw slo_name)"

teardown: guard-project ## delete everything, load balancer first (the state bucket goes with the project)
	-kubectl delete -k k8s/loadgen --ignore-not-found
	-kubectl delete -k k8s/base --wait=true
	@echo "waiting 90s for GKE to remove the load balancer it created"
	@sleep 90
	-terraform -chdir=infra/monitoring destroy -var project_id=$(PROJECT) -var alert_email=unused@example.com
	terraform -chdir=infra/platform destroy -var project_id=$(PROJECT) -var region=$(REGION)
