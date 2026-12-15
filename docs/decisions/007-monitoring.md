# Decision 007: a lean kube-prometheus-stack with a generated Grafana password, dashboards in Git and metrics-server

**Status**: proposed (the author's choices, for the owner's review) | **Spec**: `specs/007-monitoring-stack/` | **Issue**: #9

## Context
The experiments need the metrics of the applications and the clusters, the same in both scenarios, on a 4 CPU / 16 GB host that runs three clusters. The legacy files installed nothing correctly, carried a hard-coded Grafana password, rules for an application that does not exist and dashboards downloaded from grafana.com at install time.

## D1: which components
| | Option | For | Against |
|---|---|---|---|
| A | **Prometheus, Grafana, kube-state-metrics, the operator, metrics-server; no Alertmanager, no node-exporter, no persistence, no control-plane scrapes** (chosen) | About 650 MiB per cluster; every target is up; what the experiments use (application metrics, pod CPU and memory from cAdvisor, replicas and restarts from kube-state-metrics) is there | No notifications, no node-level metrics, volatile data |
| B | The chart's defaults | Everything the chart offers | Alertmanager and node-exporter for nothing, 20 GiB claims that KIND cannot give, scrape targets that are down for ever, about twice the memory |
| C | Only Prometheus and Grafana, no operator | Smaller | The ServiceMonitors of the applications (a spec 005 contract) need the operator's CRDs |

metrics-server is in because `kubectl top` is the quickest check of the cost of a deployment and the experiment harness may use it; it needs `--kubelet-insecure-tls` on KIND.

## D2: the Grafana password is generated, not configured
`scripts/platform/grafana-admin-secret.sh` creates the Secret once; the password never touches Git, an argument, a file or the output. Grafana reads it with `admin.existingSecret`. The script is shared so that the ArgoCD bootstrap of the pull scenario can run it. The test of the script proves the properties with deliberate defects (the password as an argument, a trailing newline, an existing Secret replaced, a non-loopback server, the password printed, a short password); the first spike showed why the trailing newline matters (Grafana rejects the password that a shell command substitution strips).

## D3: dashboards are JSON in Git
Two dashboards as files, one ConfigMap each, loaded by the chart's sidecar. `gnetId` imports (downloaded at install time) are forbidden by a static check; the chart's default dashboards are off because they need the default rule set, which is off. Every query of a dashboard uses a metric that exists (checked by a static check and, on real clusters, by the acceptance test that lists the dashboards).

## D4: 15 s / 30 s / 12 h
See [monitoring.md](../monitoring.md): the shortest events the experiments measure are a few seconds; 15 s is the coarsest interval that still gives two samples inside them.

## D5: Grafana through the Gateway, Prometheus through the API server proxy
Grafana has a route like the applications (the same HTTPS and CA); Prometheus is never exposed: the tests ask it through the API server's service proxy.

## Consequences
- One script, one workflow and shared files; tested without a cluster (stub test, Secret test), on three real clusters (acceptance test) and from `main` on the runner (real runs).
- The thesis states the footprint, the intervals, what is not installed and why, and the observer effect.
