# The monitoring (spec 007)

What watches the applications and the clusters, and how it is installed. The platform it sits on is [platform.md](platform.md); the decisions are in [decisions/007-monitoring.md](decisions/007-monitoring.md).
The pull scenario installs the same charts, versions, values, rules and dashboards through ArgoCD (pull spec 008).

## What is installed

| Component | Version (pinned in `versions.env`) | Files | Namespace |
|---|---|---|---|
| kube-prometheus-stack: Prometheus Operator, Prometheus, Grafana, kube-state-metrics | `KUBE_PROMETHEUS_STACK_CHART_VERSION` | `infrastructure/monitoring/values.yaml` | `monitoring` |
| metrics-server (`kubectl top`) | `METRICS_SERVER_CHART_VERSION` | `infrastructure/monitoring/metrics-server-values.yaml` | `kube-system` |
| Rules of the applications (group `gitops-apps`, five alerts) | - | `manifests/base/prometheus-rules.yaml` | `monitoring` |
| Dashboards `GitOps applications` and `Cluster resources` (JSON files) | - | `manifests/base/dashboards/*.json`, generated into ConfigMaps by `manifests/base/kustomization.yaml` | `monitoring` |
| The Grafana route `grafana-<env>.gitops.local` | - | `manifests/{base,overlays/<env>}` | `monitoring` |
| The Secret `grafana-admin` (user and generated password) | - | `scripts/platform/grafana-admin-secret.sh` | `monitoring` |

**Not installed, and why** (decision D1): Alertmanager (nothing to notify on an experiment host; the rules still evaluate and show in Prometheus under /alerts), node-exporter (the kubelet's cAdvisor
gives the pod metrics the experiments use; a privileged DaemonSet per node is a cost), persistence (an emptyDir keeps 12 hours; 20 GiB claims are not representable on KIND), the scrapes of the KIND
control plane (those components listen on loopback of their node: the targets would be down for ever), the chart's default rules and dashboards (they depend on each other and on those components).

## How it is installed

`scripts/cd/apply-monitoring.sh --env dev|qa|prod` from a clean checkout of a commit on `origin/main`, with the kubeconfig file of `kind-<env>-cluster` (loopback), **after** the platform:

1. both charts are downloaded and **refused unless their SHA-256 is the pin** (nothing is installed if either differs);
2. the Secret `grafana-admin` is created once: the password is generated in the process and reaches the cluster through standard input only (never an argument, a file, the output or Git); an existing Secret is left as it is;
3. kube-prometheus-stack (`helm upgrade --install --atomic --wait`), then metrics-server (same);
4. the rules, the dashboards and the route of the environment (server-side apply; the route `Accepted`);
5. readiness: the operator, Grafana and kube-state-metrics rolled out, Prometheus `Available` and answering a query with data, the `metrics.k8s.io` API `Available`, `kubectl top` working.

Every step fails the job (exit 1) and stops the ones after it; a refusal before any change is exit 2. A second run repeats the steps and changes nothing (the same pods, the same password). The workflow is
`.github/workflows/deploy-monitoring.yaml` (same shape as `deploy-infrastructure`: a push to `main` applies dev; qa and prod by hand, prod after the owner's approval). The ServiceMonitors of the
applications need the CRD that the chart installs: **platform, then monitoring, then applications** (`apply-env.sh` names the missing kind at its server-side dry run).

## What you can see

| Where | How |
|---|---|
| Grafana | `https://grafana-dev.gitops.local:8443/` (qa `grafana-qa...:9443`, prod `grafana.gitops.local:10443`), name resolved to `127.0.0.1`, certificate of the cluster's CA (see [platform.md](platform.md)); user `admin`, the password is the Secret: `kubectl --kubeconfig <file> -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d` |
| Prometheus | not exposed: `kubectl --kubeconfig <file> get --raw /api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy/api/v1/query?query=up` (the tests use the same path), or `kubectl port-forward` |
| `kubectl top` | `kubectl --kubeconfig <file> top nodes` / `top pods -A` |

## Intervals and sizes

- **Scrape interval 15 s, evaluation interval 30 s, retention 12 h.** The experiments measure events of a few seconds to a few minutes (change detection, deployment); 15 s gives at least two samples inside
  the shortest of them without making Prometheus the biggest consumer of a 4 CPU host. The data of a run is exported by the harness (spec 010); the emptyDir is not a store.
- **Footprint**: about 650 MiB for the whole stack per cluster in the spike (Grafana with its two sidecars 425 MiB, Prometheus 170 MiB, the operator and kube-state-metrics 35 MiB); the acceptance test records it
  for each cluster (`footprint.csv`).

## The real runs

`scripts/cd/tests/real-monitoring-runs.sh --github --evidence DIR --phase prepare|run|finish|abort` dispatches the real `Deploy Monitoring` workflow from `main` on the self-hosted runner, as spec 005 and 006 did for
their workflows, and needs the owner's go-ahead because it uses the runner and the host. **One cluster exists at a time** (see Capacity): for dev, then qa, then prod it creates a throw-away KIND cluster, installs the
platform from this checkout (the prerequisite), publishes the kubeconfig to the runner, dispatches the workflow, checks what the cluster shows (Helm releases, Prometheus targets and rules, Grafana through the Gateway with
the Secret's password accepted and another refused, the dashboards, `kubectl top`) and removes the cluster. dev runs twice (the second run changes nothing); prod waits for the owner's approval of the Environment, which
only the owner gives, in the Actions UI. The run that the merge started by itself, before any cluster existed, is recorded first: it fails loudly (`kubeconfig ... is not readable`), it never simulates. For a screenshot
of Grafana, `REAL_HOLD_FILE=PATH` keeps the dev cluster until `PATH` exists and `scripts/cd/tests/grafana_window.py` opens a loopback-only window that adds the login itself, so that no password passes through a
terminal or a browser session of an agent.

## Capacity: one full stack at a time beside three clusters

The development host has 4 CPUs and 16 GB, and the IDE, its language servers and other containers already use about 6.7 GB of it. One cluster with the platform, the applications and the monitoring
uses about 2.7 GB (control plane 1.2 GB, workers 0.6 and 0.8 GB); the stack is about 0.9 GB of that. Three complete clusters therefore leave almost nothing: the first acceptance run installed all
three stacks at once and the host thrashed (swap full, a load average near 70, `etcdserver: request timed out`, control planes restarting, Grafana restarted by its liveness probe, the monitoring of prod
not ready after 600 s where one stack alone takes about two and a half minutes). Another agent's containers then took 5 GB more during a second attempt and the load average reached 250. The scripts were
right and the host was too small, so the acceptance test

- refuses to start a three-cluster run on a busy host (less than 8.5 GB available or a load of 4 or more: a failure there says nothing about the scripts);
- keeps dev's stack only for dev's checks and releases it (`mon_release`); qa and prod carry only the real ServiceMonitor CRD, taken from the pin-verified chart, so that the applications can be applied (the
  order is platform, monitoring, applications), and get their whole stack **one at a time** in step 8b, each checked in full and then released (`mon_install`, `mon_repeat`, `observe_env`, `mon_release`
  in `scripts/cd/tests/acceptance.sh`);
- samples the load of the host every 15 s (`host.csv`), summarised in the evidence tables.

Step 8b comes after the promotions on purpose: the baseline release of `app2` that qa and prod run before them (a real older release) serves `/metrics` with the content type `text/html`, which Prometheus 3
refuses (`received unsupported Content-Type`), so half of their targets would be down until the promoted release arrives. That is a property of that old image, not of the monitoring.

The experiments run one environment at a time for the same reason (see Chapter 6).

## The install time and the timeout of the workflow

The install of the stack took 197 to 647 s on the development host (acceptance runs 197, 375 and 320 s; the real runs 499, 207 and 398 s; one run failed at 647 s when a pull of the prometheus-operator image failed once and the load average was 11 to 13). The workflow `deploy-monitoring.yaml` therefore gives each wait of `apply-monitoring.sh` 900 s (`--timeout 900`; it was 600 s, the edge of that range); the job itself is limited to 40 minutes. A failed install prints the events and the container states of the cluster.

## Limits (stated in Chapter 6)
- **Observer effect.** The monitoring runs in the clusters it observes and uses CPU and memory of the same host; its footprint is recorded.
- **Prometheus data is volatile** (emptyDir): a pod restart loses the last hours.
- **The chart's CRDs are installed on the first install only** (Helm does not upgrade CRDs): a version bump of the chart is a deliberate change that must also look at the CRDs.
- **No notifications**: the rules are visible, nothing is sent.
- The control plane of KIND, node-level metrics and the Gateway's own metrics are not scraped.
- Kubernetes 1.32.2 only; one replica of everything.
