"""Static checks of the monitoring (spec 007): the pinned charts, the values, the rules, the dashboards in Git, the Grafana route and its overlays, scripts/cd/apply-monitoring.sh and
.github/workflows/deploy-monitoring.yaml, and the absence of the legacy files. Imported by static_checks.py (which owns the Result class, the helpers and the self-test); nothing here
runs a cluster or the network."""
import json
import os
import re

import platform_checks as pc
from platform_checks import get

WF = ".github/workflows/deploy-monitoring.yaml"
APPLY = "scripts/cd/apply-monitoring.sh"
LIB = "scripts/cd/lib.sh"
SECRET = "scripts/platform/grafana-admin-secret.sh"
MON = "infrastructure/monitoring"
CHARTS = (("KUBE_PROMETHEUS_STACK", "kube-prometheus-stack", r"\d+\.\d+\.\d+"), ("METRICS_SERVER", "metrics-server", r"\d+\.\d+\.\d+"))
ALERTS = ("AppTargetDown", "AppServerErrors", "AppLatencyHigh", "DeploymentReplicasUnavailable", "ContainerRestarting")
HOSTS = {"dev": "grafana-dev.gitops.local", "qa": "grafana-qa.gitops.local", "prod": "grafana.gitops.local"}
ALLOWED_METRICS = r"app_request_count_total|app_request_latency_seconds_bucket|kube_[a-z_]+|container_[a-z_]+"
SHARED = (f"{MON}/values.yaml", f"{MON}/metrics-server-values.yaml", f"{MON}/manifests/")


def check_pins(h, root, res):
    v = pc.versions(h, root)
    md = h.read(root, "docs/versions.md") if h.exists(root, "docs/versions.md") else ""
    for prefix, name, rx in CHARTS:
        ver, repo, sha = v.get(f"{prefix}_CHART_VERSION", ""), v.get(f"{prefix}_CHART_REPO", ""), v.get(f"{prefix}_CHART_SHA256", "")
        res.check(re.fullmatch(rx, ver) is not None, f"versions.env pins the {name} chart version ({ver})", f"versions.env: {prefix}_CHART_VERSION must be an exact version (got {ver!r})")
        res.check(re.fullmatch(r"https://[a-z0-9./-]+", repo) is not None, f"versions.env: the {name} chart repository is an https URL", f"versions.env: {prefix}_CHART_REPO must be an https URL (got {repo!r})")
        res.check(re.fullmatch(r"[0-9a-f]{64}", sha) is not None, f"versions.env: the {name} chart archive is pinned by a full SHA-256", f"versions.env: {prefix}_CHART_SHA256 must be 64 hex characters (got {sha!r})")
        res.check(ver in md and sha[:12] in md, f"docs/versions.md names the {name} chart and its digest", f"docs/versions.md does not name the {name} chart version and digest (run scripts/gen-versions-doc.sh)")


def check_values(h, root, res):
    p = f"{MON}/values.yaml"
    d = (pc.docs(h, root, p) or [{}])[0]
    text = h.read(root, p) if h.exists(root, p) else ""
    off = {"alertmanager.enabled": "Alertmanager", "nodeExporter.enabled": "node-exporter", "kubeEtcd.enabled": "the etcd scrape", "kubeScheduler.enabled": "the scheduler scrape",
           "kubeControllerManager.enabled": "the controller-manager scrape", "kubeProxy.enabled": "the kube-proxy scrape", "defaultRules.create": "the default rule set"}
    bad = [k for k in off if get(d, k) is not False]
    res.check(not bad, "values: no Alertmanager, no node-exporter, no scrape of the KIND control plane (listens on loopback of its node), no default rule set", f"values: {bad} must be false (decision D1 of spec 007)")
    spec = get(d, "prometheus.prometheusSpec") or {}
    res.check(spec.get("scrapeInterval") == "15s" and spec.get("evaluationInterval") == "30s" and spec.get("retention") == "12h", "values: scrape interval 15 s, evaluation interval 30 s, retention 12 h (decision D4)", "values: prometheusSpec scrapeInterval 15s, evaluationInterval 30s and retention 12h are required (docs/monitoring.md explains them)")
    res.check(all(spec.get(k) is False for k in ("serviceMonitorSelectorNilUsesHelmValues", "podMonitorSelectorNilUsesHelmValues", "ruleSelectorNilUsesHelmValues")), "values: Prometheus selects the ServiceMonitors, PodMonitors and rules of every namespace", "values: the three *SelectorNilUsesHelmValues must be false (the application ServiceMonitors carry no release label contract)")
    res.check("storageSpec" not in spec and get(d, "grafana.persistence.enabled") is False, "values: no persistent volume (Prometheus keeps 12 hours in an emptyDir)", "values: no storageSpec for Prometheus and grafana.persistence.enabled false (KIND has no 20 GiB to give, decision D1)")
    res.check(all(get(d, k) for k in ("prometheus.prometheusSpec.resources.limits.memory", "prometheusOperator.resources.limits.memory", "kube-state-metrics.resources.limits.memory", "grafana.resources.limits.memory")), "values: every component has a memory limit", "values: Prometheus, the operator, kube-state-metrics and Grafana need memory limits (the host runs three clusters)")
    g = get(d, "grafana") or {}
    res.check(get(g, "admin.existingSecret") == "grafana-admin" and get(g, "admin.userKey") == "admin-user" and get(g, "admin.passwordKey") == "admin-password" and "adminPassword" not in text, "values: the Grafana admin credentials come from the Secret grafana-admin, no password in the file", "values: grafana.admin.existingSecret grafana-admin with userKey admin-user and passwordKey admin-password, and no adminPassword anywhere (decision D2)")
    sc = get(g, "sidecar.dashboards") or {}
    res.check(sc.get("enabled") is True and sc.get("label") == "grafana_dashboard" and g.get("defaultDashboardsEnabled") is False and "gnetId" not in text, "values: dashboards come from labelled ConfigMaps in Git; the chart's default dashboards are off; nothing is downloaded from grafana.com", "values: grafana.sidecar.dashboards enabled with label grafana_dashboard, defaultDashboardsEnabled false, and no gnetId (decision D3)")
    res.check(get(g, "sidecar.datasources.alertmanager.enabled") is False, "values: no datasource for the Alertmanager that is not installed", "values: grafana.sidecar.datasources.alertmanager.enabled must be false")
    ms = (pc.docs(h, root, f"{MON}/metrics-server-values.yaml") or [{}])[0]
    res.check("--kubelet-insecure-tls" in (ms.get("args") or []) and get(ms, "resources.limits.memory"), "metrics-server values: --kubelet-insecure-tls (the kubelets of KIND have self-signed certificates), a memory limit", "metrics-server values: args must hold --kubelet-insecure-tls and resources a memory limit")


def check_manifests(h, root, res):
    base = f"{MON}/manifests/base"
    k = (pc.docs(h, root, f"{base}/kustomization.yaml") or [{}])[0]
    res.check(k.get("namespace") == "monitoring" and sorted(k.get("resources") or []) == ["grafana-route.yaml", "prometheus-rules.yaml"], "manifests: namespace monitoring; the base lists the rules and the Grafana route", f"manifests: base kustomization must set namespace monitoring and list prometheus-rules.yaml and grafana-route.yaml (got {k.get('resources')})")
    dd = os.path.join(root, base, "dashboards")
    files = sorted(f for f in os.listdir(dd) if f.endswith(".json")) if os.path.isdir(dd) else []
    gen = k.get("configMapGenerator") or []
    listed = sorted(os.path.basename(str(f).split("=", 1)[-1]) for g in gen for f in (g.get("files") or []))
    ok_labels = all(get(g, "options.labels.grafana_dashboard") == "1" and get(g, "options.disableNameSuffixHash") is True for g in gen)
    res.check(files and listed == files and ok_labels, f"manifests: every dashboard file ({', '.join(files)}) is a ConfigMap with the label grafana_dashboard", f"manifests: every dashboards/*.json must be generated into a ConfigMap with options.labels.grafana_dashboard '1' and disableNameSuffixHash (files {files}, listed {listed})")
    for f in files:
        try:
            j = json.load(open(os.path.join(dd, f), encoding="utf-8"))
        except ValueError:
            res.check(False, "", f"manifests: dashboards/{f} is not valid JSON")
            continue
        exprs = [t.get("expr", "") for p in j.get("panels", []) for t in p.get("targets", [])]
        metrics = {m for e in exprs for m in re.findall(r"\b([a-z_]+(?:_total|_bucket|_info|_phase|_ready|_available|_unavailable|_set|_bytes|_seconds_total))\b", e)}
        res.check(j.get("uid") and j.get("title") and len(j.get("panels", [])) >= 4 and all((p.get("datasource") or {}).get("uid") == "prometheus" for p in j["panels"]), f"dashboard {f}: uid, title, at least four panels, all on the datasource prometheus", f"dashboard {f}: needs uid, title, four or more panels, each with datasource uid prometheus")
        res.check(exprs and all(re.search(ALLOWED_METRICS, e) for e in exprs) and not any(re.search(r"http_request_duration_seconds|gitops-app", e) for e in exprs), f"dashboard {f}: every query uses a metric of the application contract, kube-state-metrics or the kubelet", f"dashboard {f}: a query uses a metric that nothing emits ({metrics})")
        res.check("gnetId" not in json.dumps(j), f"dashboard {f}: not imported from grafana.com", f"dashboard {f}: must not carry a gnetId")
    rules = (pc.docs(h, root, f"{base}/prometheus-rules.yaml") or [{}])[0]
    alerts = [r for g in (get(rules, "spec.groups") or []) for r in g.get("rules", [])]
    names = [r.get("alert") for r in alerts]
    res.check(rules.get("kind") == "PrometheusRule" and get(rules, "metadata.name") == "gitops-apps" and names == list(ALERTS) and all(r.get("expr") and get(r, "labels.severity") and get(r, "annotations.summary") for r in alerts), f"rules: PrometheusRule gitops-apps with the {len(ALERTS)} alerts, each with a query, a severity and a summary", f"rules: PrometheusRule gitops-apps must hold exactly {list(ALERTS)} with expr, labels.severity and annotations.summary (got {names})")
    res.check(not any(re.search(r"http_request_duration_seconds|gitops-app\b", r.get("expr", "")) for r in alerts), "rules: they use the metrics of the application contract (app_request_*), not the ones of the legacy file", "rules: a rule uses a metric that nothing emits (the legacy http_request_duration_seconds or app=gitops-app)")
    rt = (pc.docs(h, root, f"{base}/grafana-route.yaml") or [{}])[0]
    rules0 = get(rt, "spec.rules") or []
    b = (rules0[0].get("backendRefs") or [{}])[0] if rules0 else {}
    res.check(rt.get("kind") == "HTTPRoute" and get(rt, "metadata.name") == "grafana" and get(rt, "spec.parentRefs") == [pc.GATEWAY_REF] and b.get("name") == "kube-prometheus-stack-grafana" and b.get("port") == 80 and len(rules0) == 1,
              "route: Grafana attaches to gitops-gateway/traefik listener https, backend kube-prometheus-stack-grafana:80", "route: grafana-route.yaml must be an HTTPRoute 'grafana' on gitops-gateway/traefik section https with one rule to kube-prometheus-stack-grafana:80")
    for env, host in HOSTS.items():
        rel = f"{MON}/manifests/overlays/{env}/kustomization.yaml"
        if not h.exists(root, rel):
            res.check(False, "", f"{rel} is missing")
            continue
        kk = (pc.docs(h, root, rel) or [{}])[0]
        m = re.search(r"path: /spec/hostnames/0\n\s+value: (\S+)", h.read(root, rel))
        res.check(kk.get("resources") == ["../../base"] and m is not None and m.group(1) == host, f"overlay {env}: Grafana at {host}", f"overlay {env}: resources must be [../../base] and the patch must set the host name {host}")


def check_legacy_gone(h, root, res):
    gone = [p for p in (f"{MON}/base", f"{MON}/overlays", f"{MON}/helm-values.yaml", "kind/monitoring-stack.sh", "kind/simple-monitoring.sh") if h.exists(root, p)]
    res.check(not gone, "the legacy monitoring directories and the two kind/ scripts are gone", f"legacy files must be removed (spec 007): {gone}")
    mk = h.read(root, "Makefile") if h.exists(root, "Makefile") else ""
    res.check("simple-monitoring" not in mk and "monitoring-stack.sh" not in mk, "the Makefile does not call the removed scripts", "the Makefile still calls kind/simple-monitoring.sh or kind/monitoring-stack.sh")
    kf = h.read(root, ".quality-gates/known-failures.txt") if h.exists(root, ".quality-gates/known-failures.txt") else ""
    res.check(not re.search(r"deploy-monitoring\.yaml|kind/monitoring-stack\.sh|kind/simple-monitoring\.sh|infrastructure/monitoring/", kf), "the ratchet baseline has no entry for the legacy monitoring files", "known-failures.txt still lists legacy monitoring files: remove the entries (they were rebuilt or removed)")
    rs = h.read(root, "runner/tests/static_checks.py") if h.exists(root, "runner/tests/static_checks.py") else ""
    m = re.search(r"LEGACY_HOSTED_KUBECONFIG = \(([^)]*)\)", rs)
    res.check(m is not None and "deploy-monitoring.yaml" not in m.group(1), "the runner checks no longer exempt deploy-monitoring.yaml", "runner/tests/static_checks.py: remove deploy-monitoring.yaml from LEGACY_HOSTED_KUBECONFIG (the list only shrinks)")


def check_script(h, root, res):
    if not h.exists(root, APPLY):
        res.check(False, "", f"{APPLY} is missing")
        return
    c = h.code(h.read(root, APPLY))
    res.check(re.search(r"^set -E?euo pipefail", c, re.M) is not None, f"{APPLY}: set -euo pipefail (with errtrace)", f"{APPLY}: must set -euo pipefail (and -E for the ERR trap)")
    res.check(not re.search(r"\|\|\s*true\b|continue-on-error|simulation mode", c), f"{APPLY}: no masked failure and no simulation mode", f"{APPLY}: contains a masked failure or a simulation mode")
    res.check(not re.search(r"use-context|set-context|helm repo add|\bhelm\s+install\b", c), f"{APPLY}: never switches the context, no `helm repo add`, only `helm upgrade --install`", f"{APPLY}: must not switch the context, add a Helm repository or use `helm install`")
    res.check(os.access(os.path.join(root, APPLY), os.X_OK), f"{APPLY} is executable", f"{APPLY} is not executable")
    res.check(all(w in c for w in ("check_published", "check_kubeconfig", "helm_private")), f"{APPLY}: refuses an unpublished state and a kubeconfig that is not the environment's; Helm keeps its state in a private directory", f"{APPLY}: must call check_published, check_kubeconfig and helm_private")
    res.check("--atomic" in c and "--wait" in c and c.count("--kubeconfig") >= 2 and "grafana-admin-secret.sh" in c, f"{APPLY}: Helm installs with --atomic --wait and names the kubeconfig; the Grafana Secret comes from the shared script", f"{APPLY}: must `helm upgrade --install --atomic --wait --kubeconfig` and call scripts/platform/grafana-admin-secret.sh")
    res.check(not re.search(r"from-literal=admin-password|admin-password=\S", c) and "kubectl create secret" not in c.replace("grafana-admin-secret", ""), f"{APPLY}: the password never touches this script", f"{APPLY}: must not handle the Grafana password itself (grafana-admin-secret.sh does)")
    calls = ("step_secret", "step_stack", "step_metrics_server", "step_manifests", "step_ready")
    pos = [c.rfind(f"\n{x}\n") for x in calls]
    res.check(all(p >= 0 for p in pos) and pos == sorted(pos), f"{APPLY}: the order is Secret, kube-prometheus-stack, metrics-server, manifests, readiness", f"{APPLY}: the steps must be called in this order: {', '.join(calls)} (positions {pos})")
    res.check(0 <= c.find("for NAME in kube-prometheus-stack metrics-server; do verify_chart") < pos[0], f"{APPLY}: both charts are verified before the first step", f"{APPLY}: both charts must be verified (for NAME in kube-prometheus-stack metrics-server; do verify_chart) before the first step")


def check_all(h, root, res, common):
    check_pins(h, root, res)
    check_values(h, root, res)
    check_manifests(h, root, res)
    check_legacy_gone(h, root, res)
    check_script(h, root, res)
    pc.check_workflow_for(h, root, res, common, WF, "deploy-monitoring-", f"{MON}/**", "scripts/cd/apply-monitoring.sh", ("scripts/platform/grafana-admin-secret.sh", "versions.env"), 'scripts/cd/apply-monitoring.sh --env "${ENVIRONMENT}"')
    pf = h.read(root, "scripts/parity-files.txt") if h.exists(root, "scripts/parity-files.txt") else ""
    lines = [l.strip() for l in pf.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    res.check(all(s in lines for s in SHARED), "scripts/parity-files.txt shares the monitoring values and manifests with the pull repository", f"scripts/parity-files.txt must list {list(SHARED)}")
    ck = h.read(root, ".github/workflows/cd-checks.yaml") if h.exists(root, ".github/workflows/cd-checks.yaml") else ""
    res.check("monitoring_stub_test.py" in ck and ck.count("--self-test") >= 4, "cd-checks.yaml runs the monitoring stub test and its self-test", "cd-checks.yaml must run scripts/cd/tests/monitoring_stub_test.py with its --self-test")
    ac = h.read(root, "scripts/cd/tests/acceptance.sh") if h.exists(root, "scripts/cd/tests/acceptance.sh") else ""
    res.check(all(w in ac for w in ("apply-monitoring.sh", "observe.csv", "footprint.csv", "grafana-admin")) and "servicemonitor-crd" not in ac, "the acceptance test installs the monitoring, observes the applications and Grafana, measures the footprint, and uses the real ServiceMonitor CRD", "scripts/cd/tests/acceptance.sh must run apply-monitoring.sh, write observe.csv and footprint.csv, check the grafana-admin Secret, and no longer apply the stub of the ServiceMonitor CRD")
    res.check(all(w in ac for w in ("mon_crd", "mon_release() {", "mon_release \"${e}\"", "helm --kubeconfig \"$(kcfg \"${e}\")\" uninstall kube-prometheus-stack", "step \"4d.", "mon_install \"${e}\"", "observe_env \"${e}\"")) and ac.count("mon_install") >= 3,
              "the acceptance test installs the stack of qa and prod one at a time and releases it (three full stacks beside three clusters exceed the 16 GB host)", "scripts/cd/tests/acceptance.sh must give qa and prod only the CRD first (mon_crd), then in step 4d install, repeat, observe and release (helm uninstall) one stack at a time")
    res.check("MemAvailable" in ac and "REFUSING to run on a busy host" in ac and "/proc/loadavg" in ac, "the three-cluster acceptance run refuses a busy host before it creates anything", "scripts/cd/tests/acceptance.sh --all must refuse to run when the available memory or the load show that the host is busy (a run on a busy host proves nothing about the scripts)")
    for rel in ("docs/monitoring.md", "docs/decisions/007-monitoring.md"):
        res.check(h.exists(root, rel), f"{rel} exists", f"{rel} is missing (spec 007 FR-008)")


def mutations(sub, append, create, remove):
    V, VAL, MSV, ROUTE, RULES, KUST = "versions.env", f"{MON}/values.yaml", f"{MON}/metrics-server-values.yaml", f"{MON}/manifests/base/grafana-route.yaml", f"{MON}/manifests/base/prometheus-rules.yaml", f"{MON}/manifests/base/kustomization.yaml"
    DASH = f"{MON}/manifests/base/dashboards/gitops-apps.json"
    return [
        ("the stack chart is not pinned to a version", sub(V, r"^KUBE_PROMETHEUS_STACK_CHART_VERSION=.*$", "KUBE_PROMETHEUS_STACK_CHART_VERSION=latest")),
        ("the stack digest is truncated", sub(V, r"^KUBE_PROMETHEUS_STACK_CHART_SHA256=(.{12}).*$", r"KUBE_PROMETHEUS_STACK_CHART_SHA256=\1")),
        ("the metrics-server repository is not https", sub(V, r"^METRICS_SERVER_CHART_REPO=https", "METRICS_SERVER_CHART_REPO=http")),
        ("docs/versions.md forgets the metrics-server chart", sub("docs/versions.md", r"\| metrics-server \| \d+\.\d+\.\d+ \|", "| metrics-server | x |")),
        ("Alertmanager is installed", sub(VAL, r"alertmanager:\n  enabled: false", "alertmanager:\n  enabled: true")),
        ("node-exporter is installed", sub(VAL, r"nodeExporter:\n  enabled: false", "nodeExporter:\n  enabled: true")),
        ("the etcd scrape is on", sub(VAL, r"kubeEtcd:\n  enabled: false", "kubeEtcd:\n  enabled: true")),
        ("the default rule set is on", sub(VAL, r"defaultRules:\n  create: false", "defaultRules:\n  create: true")),
        ("the scrape interval is 60 s", sub(VAL, r"scrapeInterval: 15s", "scrapeInterval: 60s")),
        ("the retention is 10 days", sub(VAL, r"retention: 12h", "retention: 10d")),
        ("Prometheus selects only its own ServiceMonitors", sub(VAL, r"serviceMonitorSelectorNilUsesHelmValues: false", "serviceMonitorSelectorNilUsesHelmValues: true")),
        ("Prometheus gets a volume", sub(VAL, r"    replicas: 1\n", "    replicas: 1\n    storageSpec:\n      volumeClaimTemplate:\n        spec:\n          resources:\n            requests:\n              storage: 20Gi\n")),
        ("Prometheus without a memory limit", sub(VAL, r"      limits: \{memory: 768Mi\}\n", "")),
        ("Grafana with a password in the file", sub(VAL, r"  admin:\n", "  adminPassword: gitops-admin\n  admin:\n")),
        ("Grafana reads another Secret", sub(VAL, r"existingSecret: grafana-admin", "existingSecret: other")),
        ("Grafana imports a dashboard from grafana.com", sub(VAL, r"  defaultDashboardsEnabled: false\n", "  defaultDashboardsEnabled: false\n  dashboards:\n    default:\n      x:\n        gnetId: 7249\n")),
        ("the chart's default dashboards are on", sub(VAL, r"defaultDashboardsEnabled: false", "defaultDashboardsEnabled: true")),
        ("a datasource for the missing Alertmanager", sub(VAL, r"    datasources:\n      alertmanager:\n        enabled: false\n", "")),
        ("metrics-server without --kubelet-insecure-tls", sub(MSV, r"- --kubelet-insecure-tls\n", "")),
        ("a dashboard is not listed in the kustomization", sub(KUST, r"- name: grafana-dashboard-cluster-resources\n  files:\n  - cluster-resources\.json=dashboards/cluster-resources\.json\n  options:\n    disableNameSuffixHash: true\n    labels:\n      grafana_dashboard: \"1\"\n", "")),
        ("a dashboard ConfigMap without the sidecar label", sub(KUST, r"      grafana_dashboard: \"1\"\n", "      x: \"1\"\n")),
        ("a dashboard queries a metric that nothing emits", sub(DASH, r"app_request_count_total", "http_request_duration_seconds_count", count=0)),
        ("a dashboard imported from grafana.com", sub(DASH, r'"uid": "gitops-apps"', '"uid": "gitops-apps", "gnetId": 7249')),
        ("a dashboard on another datasource", sub(DASH, r'"uid": "prometheus"', '"uid": "other"', count=0)),
        ("an alert is missing", sub(RULES, r"    - alert: ContainerRestarting\n(?:      .*\n|        .*\n)+", "")),
        ("an alert uses the legacy metric", sub(RULES, r"app_request_latency_seconds_bucket", "http_request_duration_seconds_bucket")),
        ("an alert without a severity", sub(RULES, r"      labels:\n        severity: critical\n", "")),
        ("the route attaches to another Gateway", sub(ROUTE, r"name: gitops-gateway", "name: other")),
        ("the route points at another Service", sub(ROUTE, r"name: kube-prometheus-stack-grafana", "name: grafana")),
        ("the qa host is the dev host", sub(f"{MON}/manifests/overlays/qa/kustomization.yaml", r"grafana-qa\.gitops\.local", "grafana-dev.gitops.local")),
        ("the prod overlay is missing", remove(f"{MON}/manifests/overlays/prod/kustomization.yaml")),
        ("the legacy base comes back", create(f"{MON}/base/kustomization.yaml", "resources: []\n")),
        ("the legacy kind script comes back", create("kind/simple-monitoring.sh", "#!/bin/bash\nkubectl config use-context kind-dev-cluster\n")),
        ("the Makefile calls the removed script", append("Makefile", "\nsetup-monitoring:\n\t./kind/simple-monitoring.sh dev\n")),
        ("the legacy workflow is back in the ratchet baseline", append(".quality-gates/known-failures.txt", "constitution-lint\t.github/workflows/deploy-monitoring.yaml\tIV-masked-failure\tP-05\tx\n")),
        ("the runner list exempts the monitoring workflow again", sub("runner/tests/static_checks.py", r"LEGACY_HOSTED_KUBECONFIG = \(\)", 'LEGACY_HOSTED_KUBECONFIG = ("deploy-monitoring.yaml",)')),
        ("apply-monitoring masks a failure", append(APPLY, "\nfalse || true\n")),
        ("apply-monitoring switches the context", append(APPLY, "\nkubectl config use-context x\n")),
        ("apply-monitoring adds a Helm repository", append(APPLY, "\nhelm repo add x https://example.invalid\n")),
        ("apply-monitoring does not use --atomic", sub(APPLY, r"--atomic", "", count=0)),
        ("apply-monitoring handles the password itself", append(APPLY, "\nkubectl create secret generic grafana-admin --from-literal=admin-password=x\n")),
        ("apply-monitoring skips the published-state check", sub(APPLY, r"^check_published .*$", "")),
        ("apply-monitoring installs metrics-server before the stack", sub(APPLY, r"step_stack\nstep_metrics_server\n", "step_metrics_server\nstep_stack\n")),
        ("apply-monitoring verifies only one chart", sub(APPLY, r"for NAME in kube-prometheus-stack metrics-server; do verify_chart", "for NAME in kube-prometheus-stack; do verify_chart")),
        ("the monitoring workflow has a pull_request trigger", sub(WF, r"^on:\n", "on:\n  pull_request:\n    branches: [main]\n")),
        ("the monitoring workflow runs on a hosted runner", sub(WF, r"runs-on: \[self-hosted, linux, kind\]", "runs-on: ubuntu-latest")),
        ("the monitoring workflow puts the input in a script", sub(WF, r'--env "\$\{ENVIRONMENT\}"', '--env "${{ inputs.environment }}"')),
        ("the monitoring workflow masks a failure", sub(WF, r'(scripts/cd/apply-monitoring\.sh --env "\$\{ENVIRONMENT\}"[^\n]*)', r"\1 || true")),
        ("the monitoring workflow without the path filter", sub(WF, r"      - 'infrastructure/monitoring/\*\*'\n", "")),
        ("the parity list forgets the monitoring files", sub("scripts/parity-files.txt", r"^infrastructure/monitoring/manifests/\n", "")),
        ("cd-checks forgets the monitoring stub test", sub(".github/workflows/cd-checks.yaml", r"monitoring_stub_test\.py", "other.py", count=0)),
        ("the acceptance test applies the stub of the ServiceMonitor CRD again", append("scripts/cd/tests/acceptance.sh", "\n# kk dev apply -f fixtures/servicemonitor-crd.yaml\n")),
        ("the acceptance test keeps all three stacks at once", sub("scripts/cd/tests/acceptance.sh", r'    mon_release "\$\{e\}"\n', "")),
        ("the acceptance test forgets the stack of qa and prod", sub("scripts/cd/tests/acceptance.sh", r'step "4d\.', 'step "4x.')),
        ("the acceptance test runs on a busy host", sub("scripts/cd/tests/acceptance.sh", r"REFUSING to run on a busy host", "note: the host is busy")),
        ("the monitoring document is missing", remove("docs/monitoring.md")),
    ]
