# Implementation Plan: Monitoring stack for the push scenario

**Branch**: `007-monitoring-stack` | **Date**: 2026-12-15 | **Spec**: [spec.md](spec.md)

## Summary
One script installs kube-prometheus-stack and metrics-server of an environment (charts verified by checksum, the Grafana password generated into a Secret that Git never sees), applies the application rules, two dashboards stored as JSON and a Grafana route; one workflow runs it on the self-hosted runner. Values and manifests are shared with the pull repository. The legacy monitoring files, the simulation-mode workflow and the two `kind/` scripts that switch the kubectl context are removed. Tested with static checks, a stub test, a test of the Secret script, the acceptance test on three real KIND clusters (extended, with the real `ServiceMonitor` CRD instead of a stub) and, after the merge, the real workflow runs from `main`.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: the pins of the four charts (platform and monitoring), a fresh download of each and the digest the repository publishes | `scripts/cd/tests/platform_evidence.sh` (extended) | Ch. 5 §5.7; Appendix C.5 | The monitoring charts are pinned by checksum |
| E2 | Tables: stub test cases (order, refusals, failures, the Secret handling) and the deliberate defects; the test of the Secret script and its defects | `monitoring_stub_test.py`, `scripts/platform/tests/secret_test.sh` | Appendix B | The script's behaviour is proven without a cluster; the password never reaches an argument, a file or the output |
| E3 | Tables: static checks and their deliberate drifts | `scripts/cd/tests/static-checks.sh` (extended) | Appendix B | Pins, values, rules, dashboards, route and workflow cannot drift unnoticed |
| E4 | Tables: per environment the Helm releases, the durations of the steps, the pods and the Secret before and after a second run | the acceptance test (`monitoring.csv`, `sequence.csv`, `idempotence.csv`) | Ch. 5 §5.7; Ch. 6 | The monitoring installs in order on three real clusters and a second run changes nothing |
| E5 | Table: per environment the targets up, the series of the application metrics, the healthy rules, the dashboards Grafana lists, the Grafana answers (HTTPS 200; 200 with the Secret's password, 401 with another), `kubectl top` | the acceptance test (`observe.csv`) | Ch. 5 §5.7; Figure "Grafana through the Gateway" | The applications are observed end to end: ServiceMonitor, Prometheus, rules, Grafana |
| E6 | Table: CPU and memory of every pod of the monitoring stack and its total, per environment | the acceptance test (`footprint.csv`) | Ch. 5 §5.7; Ch. 6 (threats: observer effect) | The cost of the monitoring on the experiment host is known |
| E7 | Table: negative tests (exit codes, message, cluster unchanged) | the acceptance test (`negative.csv`) | Ch. 6 | A wrong chart digest, a missing platform, a dirty tree, an unpublished commit and the wrong kubeconfig leave the cluster as it was |
| E8 | The real runs of `deploy-monitoring` from `main` (dev, dev again, qa, prod with the owner's approval) | evidence PR after the merge (`real/`) | Ch. 5 §5.9; Ch. 6 | The workflow, the runner, the Environments and the script work together |
| E9 | CI runs | `collect-ci-run.sh`, screenshot | Appendix B | Hosted CI green |

## Technical Context
Bash (scripts), Python 3 (tests, tables), Helm 3.22.2, kubectl 1.32.13, kustomize 5.8.3, `curl`, `jq`; the KIND toolkit of spec 002; the runner of spec 004; the platform of spec 006. Loopback clusters only, explicit kubeconfig files, a private Helm directory, `~/.kube/config` untouched. Prometheus is queried through the API server's service proxy (`kubectl get --raw /api/v1/namespaces/monitoring/services/...:http-web/proxy/...`): no port-forward, no host port.

## Constitution Check
I charts pinned by version and checksum, no `latest` (the chart's own hook images are the chart's); II values, rules, dashboards, route and pins identical in both repositories (parity), the Secret script shared; III the script applies a clean published commit; IV every step fails the job (`--atomic --wait`, waits, exit codes, no `|| true`); V the Grafana password is generated in the process, goes to the cluster through standard input and is never an argument, a file, an output or a commit; VI static checks, stub test, Secret test and acceptance are written first with deliberate defects; VII tables from raw data by committed generators; VIII spec before code; IX explicit kubeconfig, loopback only, never `use-context`.

## Design decisions (the owner reviews D1 to D3)
- **D1 Components: Prometheus, Grafana, kube-state-metrics, the operator, metrics-server; NO Alertmanager, NO node-exporter, NO persistence, NO control-plane scrapers.** Alertmanager has nothing to notify on a laptop experiment (the rules still evaluate and show in Prometheus); node-exporter duplicates what the kubelet's cAdvisor gives for pods and costs a privileged DaemonSet per node; persistence and 20 GiB claims are not representable on KIND and not needed for a 12-hour window; the control-plane components of KIND listen on loopback of their node, so their scrape targets would be permanently down. metrics-server is in because the experiment harness and the operator use `kubectl top`.
- **D2 The Grafana password is generated, not configured.** A Secret created once by `scripts/platform/grafana-admin-secret.sh` (shared, so that ArgoCD's bootstrap can use it); Grafana reads it with `admin.existingSecret`. No value file contains a password.
- **D3 Dashboards are JSON files in Git** (a ConfigMap per file, label `grafana_dashboard`, loaded by the chart's sidecar), not `gnetId` downloads; two dashboards: the applications (request rate, errors, p95 latency from the application contract, replicas, restarts, the image of every container) and the cluster resources. The default dashboards of the chart are off: they need the recording rules of the default rule set, which is off too.
- **D4 Scrape interval 15 s, evaluation 30 s, retention 12 h.** The experiments measure events of a few seconds to a few minutes (detection and deployment times); 15 s gives at least two samples inside the shortest of them without making Prometheus the biggest consumer of a 4 CPU host. Documented in `docs/monitoring.md`.
- **D5 The stack is reached through the Gateway** (`grafana-<env>.gitops.local`), the same HTTPS and CA as the applications; Prometheus is reached through the API server proxy by the tests, never exposed.
- **D6 The chart logic of `apply-platform.sh` moves to `lib.sh`** (`helm_private`, `verify_chart`) so that the two scripts share one verified implementation; the platform stub test is the proof that the move changed nothing.

## Files
```
versions.env  docs/versions.md (generated)  scripts/gen-versions-doc.sh                (shared; pins)
infrastructure/monitoring/{values.yaml,metrics-server-values.yaml,manifests/{base,overlays/<env>}}                (shared)
scripts/platform/grafana-admin-secret.sh  scripts/platform/tests/secret_test.sh      (shared)
scripts/cd/{apply-monitoring.sh,lib.sh,apply-platform.sh}                             (push)
scripts/cd/tests/{monitoring_stub_test.py,monitoring_checks.py,static_checks.py,acceptance.sh,evidence_tables.py,platform_evidence.sh}   (push)
.github/workflows/{deploy-monitoring,cd-checks}.yaml  docs/{monitoring.md,decisions/007-monitoring.md,cd.md,runner.md}  Makefile
removed: infrastructure/monitoring/{base,overlays}  kind/{monitoring-stack.sh,simple-monitoring.sh}  the legacy entries of runner/tests/static_checks.py and .quality-gates/known-failures.txt
specs/007-monitoring-stack/{spec,plan,tasks}.md checklists/requirements.md evidence/
```

## Risks
- Docker Hub rate limits for the Grafana image on hosted runners: the hosted acceptance uses one cluster; the stack is about nine images.
- The hosted acceptance gets longer (about 4 minutes more); it stays one cluster.
- Unknown keys of a chart are ignored silently: each decision of D1 is checked on a real cluster by the acceptance test, not only by the static check.
