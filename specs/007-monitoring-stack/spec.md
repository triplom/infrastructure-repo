# Feature Specification: Monitoring stack for the push scenario (kube-prometheus-stack, metrics-server), pinned and declarative

**Feature Branch**: `007-monitoring-stack`

**Created**: 2026-12-15

**Status**: Draft (awaiting owner review)

**Input**: Issue triplom/infrastructure-repo#9; baseline findings P-05, P-08, P-20; handover from #7 (the legacy `deploy-monitoring.yaml` is rebuilt here). The `ServiceMonitor` CRD that the applications of spec 005 need becomes real.

**Milestone**: M1 Artefacts | **Depends on**: 002 (clusters), 005 (CD scripts, runner), 006 (platform: the Gateway the Grafana route attaches to) | **Counterpart**: pull spec 008 (the same chart versions, values, rules and dashboards through ArgoCD)

## Facts that shape this spec (checked on 2026-12-15)
- `infrastructure/monitoring` holds a `helm-values.yaml` that no workflow installs correctly, a `PrometheusRule` written for an application that does not exist (`app="gitops-app"`) and a metric that no application emits (`http_request_duration_seconds_bucket`), an overlay per environment with replicas and 10 to 30 GiB volumes (the KIND clusters have no such capacity), a hard-coded Grafana password (`adminPassword: "gitops-admin"`) and two dashboards downloaded from grafana.com at install time. `deploy-monitoring.yaml` is the "simulation mode" workflow of the baseline (five `|| true`, `kubectl config use-context`, a hosted runner). Two scripts under `kind/` (`monitoring-stack.sh`, `simple-monitoring.sh`) switch the kubectl context (P-20) and install an unpinned chart.
- The applications expose Prometheus metrics by contract (`docs/app-contract.md`: `app_request_count_total{method,endpoint,http_status}` and the `app_request_latency_seconds` histogram on `/metrics`) and ship a `ServiceMonitor` (apps/app1 and app2): until now no cluster had the CRD, and the tests carried a stub of it. Spec 006 provides the Gateway that serves HTTPS.
- A **spike on a real KIND cluster** (2026-12-15, a temporary kubeconfig, the cluster removed) installed the platform, then kube-prometheus-stack chart 92.22.0 and metrics-server chart 3.14.0 with the values below: the stack was ready in 114 s; 15 targets up; the `ServiceMonitor` of `app1` was scraped (`app_request_count_total` and the latency histogram queryable); `kubectl top` worked; Grafana, behind the Gateway at `grafana-dev.gitops.local`, answered 200, accepted the password of a Secret and refused a wrong one, and listed the two dashboards loaded from ConfigMaps; every expression of both dashboards returned a result. The whole stack uses roughly 650 MiB (Grafana with its two sidecars 425 MiB, Prometheus 170 MiB, the operator and kube-state-metrics 35 MiB).
- What the spike showed that a design on paper would have missed: a Secret created from standard input **keeps the trailing newline** of the generated password (Grafana then rejects the password that `$(...)` strips): the generator must not emit one; the chart ignores unknown value keys silently (no schema): the effect of each key has to be checked on a cluster; with the default dashboards turned off the datasource list still holds an Alertmanager datasource for an Alertmanager that is not installed.
- kube-prometheus-stack moves fast (chart 96.2.2 was published on the day of the spike); the pin is the last patch of the 92 line (92.22.0, Prometheus Operator v0.94.2, published 6 Nov 2026, Kubernetes >= 1.25), five weeks old, not the newest. The pull repository pins 83.7.0 and metrics-server 3.13.0.
- The runner and the Environments of spec 004 are as for spec 006; the clusters have the StorageClass `standard` (local-path) but the experiment does not need persistent metrics: Prometheus keeps 12 hours in an emptyDir (the data of a run is exported by the harness, spec 010).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One script installs the monitoring of an environment, or fails loudly (Priority: P1)
As the maintainer I want `scripts/cd/apply-monitoring.sh` to install kube-prometheus-stack and metrics-server of one environment from a published commit, with pinned and verified charts, a generated Grafana password that is never in Git, the application rules and the dashboards, so that the monitoring is the same every time and a problem stops the job.

**Acceptance Scenarios**:
1. **Given** a clean checkout of a commit on `origin/main`, the kubeconfig of `kind-<env>-cluster` (loopback) and the platform of spec 006, **Then** the script prints the commit, downloads both charts and **refuses each unless its SHA-256 equals the pin** (before any change), then: creates namespace `monitoring` and the Secret `grafana-admin` if it does not exist (the password is generated in the process, goes to the cluster through standard input and is never printed, in an argument or in a file; an existing Secret is left as it is), installs kube-prometheus-stack (`--atomic --wait`), metrics-server (`--atomic --wait`), applies the rules, the dashboards and the Grafana route of the environment (server-side), and waits until Prometheus is `Available`, Grafana and kube-state-metrics are rolled out, the Prometheus API answers a query with data, and the `metrics.k8s.io` API is `Available`.
2. **When** it runs again, **Then** it succeeds and changes nothing: the same pods keep running and the Grafana password is the same.
3. **When** the tree is dirty, HEAD is not on `origin/main`, the kubeconfig names another cluster or a non-loopback server, **Then** exit 2 before any call to the cluster; **when** the platform (the Gateway API CRDs) is missing, **Then** exit 1 naming it.
4. **When** a chart's checksum differs from the pin, or a step fails or times out, **Then** exit 1 naming the step; later steps do not run; a failed upgrade is rolled back; the pods of the cluster are printed.
5. Explicit kubeconfig files, a private Helm directory, never `use-context`, never `|| true`.

### User Story 2 - The applications are observed (Priority: P1)
As the experimenter I want the metrics of the applications, the pods and the nodes in Prometheus and in Grafana dashboards that live in Git, so that what the experiments measure is visible and reproducible.

**Acceptance Scenarios**:
1. **Given** the platform, the monitoring and the applications of an environment, **Then** the `ServiceMonitor` objects of `app1` and `app2` are accepted by the API (the CRD is real, no stub), their targets are `up`, and after a few requests `app_request_count_total` and the latency histogram of the namespace have data.
2. **Then** Prometheus holds the rule group `gitops-apps` (five rules, healthy), written against the metrics of the application contract and kube-state-metrics; Alertmanager is not installed (decision: documented).
3. **Then** Grafana is reachable over HTTPS through the Gateway at `grafana-<env>.gitops.local` (prod: `grafana.gitops.local`), accepts the password of the Secret `grafana-admin` and refuses another, and lists the dashboards `GitOps applications` and `Cluster resources` loaded from ConfigMaps in Git (no dashboard is downloaded from the internet); its Prometheus datasource is the default and there is no datasource for a component that is not installed.
4. **Then** `kubectl top nodes` and `kubectl top pods` work (metrics-server, `--kubelet-insecure-tls` on KIND).
5. The scrape interval (15 s) and the evaluation interval (30 s) are documented with the reason; the monitoring stack's own footprint (CPU, memory per pod) is recorded as evidence.

### User Story 3 - `deploy-monitoring`: the monitoring from `main` on the runner (Priority: P1)
**Acceptance Scenarios**:
1. A push to `main` that changes the monitoring files applies `dev` on `[self-hosted, linux, kind]` in the Environment `dev`; `qa` and `prod` are `workflow_dispatch` in their Environments (prod waits for the owner).
2. The workflow has the properties of `deploy-infrastructure` (spec 006): no pull-request trigger, minimal permissions, timeout, concurrency per environment, nothing in an expression inside a script, no `|| true`, no `use-context`, no kubeconfig on a hosted runner, pinned actions; the legacy workflow leaves the runner's legacy list and the ratchet baseline, and so do the two `kind/` scripts and the `Makefile` call to them.

### User Story 4 - Evidence for the thesis (Priority: P2)
The scripts' behaviour on three real clusters (order, idempotence, refusals), the scrape and rule results, Grafana's answers, the footprint, the stub test with its defects, and the real workflow runs from `main` (the owner approves prod), in the format of `docs/evidence.md`, for Chapter 5 §5.7 and Appendix A.2 / C.5.

## Edge Cases
- The Grafana password is read by the acceptance test only to prove that the Secret is what Grafana uses (an authenticated API call); only status codes reach the evidence, never the value.
- kube-prometheus-stack's CRDs are installed by the chart on the first install and are not upgraded by Helm: a version bump of the chart is a deliberate change with its own check of the CRDs (documented; not automated here).
- Prometheus keeps its data in an emptyDir: a pod restart loses the last hours; stated.
- `ServiceMonitor`s of other namespaces are selected (`serviceMonitorSelectorNilUsesHelmValues: false`): the applications of every environment namespace are scraped without a label contract.
- The pull scenario installs the same charts and values through ArgoCD (spec 008), which creates no Secret: the shared script `scripts/platform/grafana-admin-secret.sh` is its bootstrap step.

## Requirements *(mandatory)*
### Functional Requirements
- **FR-001**: `versions.env` MUST pin, for kube-prometheus-stack and metrics-server, chart version, repository URL and SHA-256 of the archive; `docs/versions.md` is generated; the pins and the values are shared with the pull repository.
- **FR-002**: Values and manifests live in Git: `infrastructure/monitoring/{values.yaml,metrics-server-values.yaml}` and `manifests/{base,overlays/<env>}` (rules, route, dashboards as JSON files and generated ConfigMaps). No password in any file, no dashboard downloaded at install time, no volume claims, no Alertmanager.
- **FR-003**: `scripts/platform/grafana-admin-secret.sh` (shared) MUST create `grafana-admin` once, without the secret reaching an argument, a file or the output, without a trailing newline, and leave an existing Secret untouched.
- **FR-004**: `scripts/cd/apply-monitoring.sh` MUST implement User Story 1 with exit codes 0 / 1 / 2; the chart download and checksum logic is the one of `apply-platform.sh` (shared in `lib.sh`).
- **FR-005**: `deploy-monitoring.yaml` MUST implement User Story 3; the logic lives in the script.
- **FR-006**: Static checks, a stub test (fake `kubectl` and `helm`, the real `kustomize`) with deliberate defects, a test of the Secret script, and the real-cluster acceptance test (extended) MUST exist; the stub of the `ServiceMonitor` CRD is removed from the acceptance test.
- **FR-007**: The legacy `infrastructure/monitoring/{base,overlays}`, `kind/monitoring-stack.sh`, `kind/simple-monitoring.sh`, the legacy workflow's runner exemption and its ratchet entries are removed (baseline: P-05, P-20).
- **FR-008**: `docs/monitoring.md` and `docs/decisions/007-monitoring.md` document the components, the intervals, the decisions (no Alertmanager, no node-exporter, no persistence, metrics-server in) and the limits.

### Key Entities
kube-prometheus-stack release, metrics-server release, Secret `grafana-admin`, rule group `gitops-apps`, dashboards, `HTTPRoute` `grafana`.

## Success Criteria *(mandatory)*
- **SC-001**: On three real clusters: the stack and metrics-server `deployed`; targets up; the application metrics queryable in all three environments; Grafana 200 over HTTPS with the Secret's password and 401 with another; two dashboards listed; five rules healthy; `kubectl top` working; a second run changes nothing (same pods, same password).
- **SC-002**: Every refusal and failure of the script has its exit code and leaves the cluster unchanged.
- **SC-003**: The stub test, the Secret test and the static checks catch every deliberate defect; hosted CI is green.
- **SC-004**: The real `deploy-monitoring` runs from `main` (dev, qa, prod after the owner's approval) end green.
