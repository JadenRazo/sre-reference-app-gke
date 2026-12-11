# Every target prints the command it runs, so the Makefile doubles as a cheat sheet.
# Required: PROJECT. Optional: REGION (default us-west1), TAG (default current commit).

REGION ?= us-west1
TAG    ?= $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)
IMAGE   = $(REGION)-docker.pkg.dev/$(PROJECT)/sre-app/sre-app
ADDRESS = $(shell kubectl --namespace sre-app get gateway sre-app -o jsonpath='{.status.addresses[0].value}' 2>/dev/null)

.PHONY: help guard-project test platform monitoring credentials image deploy address predict experiment teardown

help:
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

guard-project:
	@test -n "$(PROJECT)" || (echo "set PROJECT=<gcp project id>" && exit 1)

test: ## run both Python test suites
	cd app && python -m pytest -q
	cd harness && python -m pytest -q

platform: guard-project ## create network, cluster, registry, and deploy identity
	terraform -chdir=infra/platform init
	terraform -chdir=infra/platform apply -var project_id=$(PROJECT) -var region=$(REGION)

credentials: guard-project ## point kubectl at the cluster
	gcloud container clusters get-credentials sre-app-gke --region $(REGION) --project $(PROJECT)

image: guard-project ## build and push the app image
	gcloud auth configure-docker $(REGION)-docker.pkg.dev --quiet
	docker build -t $(IMAGE):$(TAG) app
	docker push $(IMAGE):$(TAG)

deploy: guard-project ## apply the manifests with the image just pushed
	cd k8s/base && kustomize edit set image sre-app=$(IMAGE):$(TAG)
	kubectl apply -k k8s/base
	kubectl --namespace sre-app rollout status deployment/sre-app --timeout=300s

address: ## print the load balancer address once the Gateway has one
	@echo $(ADDRESS)

monitoring: guard-project ## create the SLO, both burn-rate alerts, and the dashboard (needs EMAIL)
	@test -n "$(EMAIL)" || (echo "set EMAIL=<where alerts go>" && exit 1)
	terraform -chdir=infra/monitoring init
	terraform -chdir=infra/monitoring apply -var project_id=$(PROJECT) -var alert_email=$(EMAIL)

predict: ## state the hypothesis before the experiment
	cd harness && python -m regress predict --baseline-minutes 10

experiment: guard-project ## run the regression experiment end to end (about 30 minutes)
	cd harness && python -m regress run \
		--url http://$(ADDRESS)/ \
		--project $(PROJECT) \
		--slo-name "$$(terraform -chdir=../infra/monitoring output -raw slo_name)"

teardown: guard-project ## delete everything, load balancer first
	-kubectl delete -k k8s/base --wait=true
	@echo "waiting 90s for GKE to remove the load balancer it created"
	@sleep 90
	-terraform -chdir=infra/monitoring destroy -var project_id=$(PROJECT) -var alert_email=unused@example.com
	terraform -chdir=infra/platform destroy -var project_id=$(PROJECT) -var region=$(REGION)
