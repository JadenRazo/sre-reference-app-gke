# Runbook: sre-app burn-rate alert

You were paged or ticketed because the service is spending its error budget too fast. Work top to bottom. Every command can be pasted as written once `kubectl` points at the cluster (`make credentials PROJECT=...`).

## 1. Confirm it is real (2 minutes)

```sh
ADDRESS=$(kubectl -n sre-app get gateway sre-app -o jsonpath='{.status.addresses[0].value}')
for i in $(seq 1 50); do curl -s -o /dev/null -w '%{http_code}\n' "http://$ADDRESS/"; done | sort | uniq -c
```

More than a handful of 500s in 50 requests confirms it. Zero 500s with the alert still open usually means the problem already stopped and the one-hour window has not drained yet.

## 2. Find what changed (the most common cause is a rollout)

```sh
kubectl -n sre-app rollout history deployment/sre-app
kubectl -n sre-app get pods -o wide
kubectl -n sre-app describe deployment sre-app | sed -n '/Environment/,/Mounts/p'
```

Common causes, most likely first:

1. A new revision went out in the last hour (new image or changed environment variable).
2. Pods are restarting or failing readiness (`RESTARTS` climbing, `READY 0/1`).
3. Only one pod is serving (the other is pending or was evicted).
4. The load balancer marks backends unhealthy (step 4 below).
5. A dependency outside the service. This app has none, so suspect this last.

## 3. Mitigate

Roll back first, ask questions later, when the timing matches a rollout:

```sh
kubectl -n sre-app rollout undo deployment/sre-app
kubectl -n sre-app rollout status deployment/sre-app --timeout=300s
```

If pods are crash-looping on the current revision and there was no rollout, read the logs before restarting anything:

```sh
kubectl -n sre-app logs deployment/sre-app --tail=100
kubectl -n sre-app get events --sort-by=.lastTimestamp | tail -20
```

## 4. Check the load balancer's view

```sh
kubectl -n sre-app describe gateway sre-app
kubectl -n sre-app get healthcheckpolicy sre-app -o yaml
gcloud compute backend-services list
gcloud compute backend-services get-health <name-from-list> --global
```

All backends `UNHEALTHY` with pods `Ready` points at the health check (wrong path or port), not the app.

## 5. Confirm recovery, then write it up

Repeat step 1. The alert closes on its own once the bad minutes leave the window, which can take up to an hour for the fast alert and six for the slow one. Do not close it by hand.

Fill in `docs/postmortem-template.md` the same day, while the timeline is fresh.
