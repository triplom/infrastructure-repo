#!/usr/bin/env bash
# apply-monitoring.sh - install the monitoring of ONE environment from a checked-out, published commit and wait until it works (spec 007).
#
#   scripts/cd/apply-monitoring.sh --env dev|qa|prod [--kubeconfig FILE] [--timeout SECONDS] [--branch main]
#
# The monitoring: kube-prometheus-stack (Prometheus, Grafana, kube-state-metrics, the operator), metrics-server (`kubectl top`), the application rules, the dashboards (JSON files in Git, loaded
# from ConfigMaps) and the Grafana route of the environment. Versions and chart digests are in versions.env, values and manifests in infrastructure/monitoring (shared with the pull scenario).
# Needs the platform of spec 006 first (the Gateway API CRDs and the Gateway the route attaches to).
# Sequence: pre-flight (tools, the cluster named by the kubeconfig is kind-<env>-cluster on loopback, a clean checkout whose HEAD is on origin/<branch>) -> every chart is downloaded and REFUSED unless
# its SHA-256 equals the pin (before any change) -> the cluster must answer and have the platform -> 1 the Grafana admin Secret (generated once, never shown: scripts/platform/grafana-admin-secret.sh)
# -> 2 kube-prometheus-stack (Helm --atomic --wait) -> 3 metrics-server (Helm --atomic --wait) -> 4 rules, dashboards and route (server-side apply; the route Accepted) -> 5 readiness: the operator,
# Grafana and kube-state-metrics rolled out, Prometheus Available and answering with data, the metrics API Available, `kubectl top` working. Every step fails the job and stops the steps after
# it. A second run repeats the steps and changes nothing (the Secret is kept, Helm upgrades to the same manifests, server-side apply of the same objects).
# Helm keeps its cache, config and data in a private temporary directory. Never `use-context`, never the user's kubeconfig, never `|| true`.
# Environment: CD_KUBECONFIG_DIR (default /srv/gh-runner/kubeconfig), CD_SECRET_SCRIPT (for tests).
# Exit codes: 0 installed and verified | 1 a step failed | 2 usage or refusal before any call that changes a cluster.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "${HERE}/lib.sh"

ENV_NAME="" KUBECONFIG_FILE="" TIMEOUT=600 BRANCH=main
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_NAME="${2:-}"; shift 2 ;;
    --kubeconfig) KUBECONFIG_FILE="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,21p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done
case "${ENV_NAME}" in dev | qa | prod) ;; *) die 2 "--env must be dev, qa or prod (got '${ENV_NAME}')" ;; esac
[[ "${TIMEOUT}" =~ ^[0-9]+$ ]] && [ "${TIMEOUT}" -ge 1 ] && [ "${TIMEOUT}" -le 3600 ] || die 2 "--timeout must be a number of seconds between 1 and 3600 (got '${TIMEOUT}')"
[[ "${BRANCH}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die 2 "--branch '${BRANCH}' is not a plain branch name"
for t in kubectl helm kustomize git sha256sum; do command -v "${t}" >/dev/null || die 2 "${t} not found (scripts/ci/install-tools.sh smoke helm)"; done

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die 2 "run inside a git checkout of the repository"
cd "${REPO_ROOT}"
check_published "${BRANCH}"
COMMIT="$(git rev-parse HEAD)"
check_kubeconfig "${ENV_NAME}" "${KUBECONFIG_FILE}"
[ -r versions.env ] || die 2 "versions.env is missing"
# shellcheck source=/dev/null
. ./versions.env
for v in KUBE_PROMETHEUS_STACK_CHART_VERSION KUBE_PROMETHEUS_STACK_CHART_REPO KUBE_PROMETHEUS_STACK_CHART_SHA256 METRICS_SERVER_CHART_VERSION METRICS_SERVER_CHART_REPO METRICS_SERVER_CHART_SHA256; do
  [ -n "${!v:-}" ] || die 2 "${v} is not set in versions.env: the monitoring must be pinned"
done
SECRET_SCRIPT="${CD_SECRET_SCRIPT:-${HERE}/../platform/grafana-admin-secret.sh}"
PROM="/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy"
log "COMMIT ${COMMIT}"
log "TARGET ${ENV_NAME} ${CLUSTER_NAME} kubeconfig=$(basename "${KUBECONFIG_FILE}")"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
helm_private "${WORK}"

STEP="pre-flight"
# What a person needs to see after a failed step: the pods of the cluster. Diagnostics never change the exit code.
diagnose() {
  echo "--- pods of ${CLUSTER_NAME} after the failure ---" >&2
  if ! kc get pods -A -o wide >&2; then echo "(the cluster could not be asked)" >&2; fi
  echo "--- warning events in monitoring and kube-system ---" >&2
  if ! kc get events -n monitoring --field-selector type=Warning --sort-by=.lastTimestamp >&2; then echo "(the events of monitoring could not be read)" >&2; fi
  if ! kc get events -n kube-system --field-selector type=Warning --sort-by=.lastTimestamp >&2; then echo "(the events of kube-system could not be read)" >&2; fi
  echo "--- why the pods of monitoring that are not ready or restarted ---" >&2
  if ! kc -n monitoring get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{range .status.containerStatuses[*]}{.name}{"="}{.ready}{"/restarts="}{.restartCount}{"/last="}{.lastState.terminated.reason}{" "}{end}{"\n"}{end}' >&2; then echo "(the container states could not be read)" >&2; fi
}
trap 'echo "ERROR: step ${STEP} failed" >&2; diagnose; exit 1' ERR

for NAME in kube-prometheus-stack metrics-server; do verify_chart "${WORK}" "${NAME}"; done

kc get --raw /readyz >/dev/null 2>&1 || die 1 "the cluster ${CLUSTER_NAME} does not answer (is it running? does the kubeconfig still match it? runner/publish-kubeconfigs.sh)"
kc get crd httproutes.gateway.networking.k8s.io >/dev/null 2>&1 || die 1 "the platform is missing in ${CLUSTER_NAME} (no Gateway API CRDs): run scripts/cd/apply-platform.sh --env ${ENV_NAME} first"
kc -n traefik get gateway gitops-gateway >/dev/null 2>&1 || die 1 "the Gateway gitops-gateway is missing in ${CLUSTER_NAME}: run scripts/cd/apply-platform.sh --env ${ENV_NAME} first"

step() { STEP="$1"; log "STEP $1"; }

step_secret() {
  step "1/5 the Grafana admin Secret (generated once, never shown)"
  bash "${SECRET_SCRIPT}" --kubeconfig "${KUBECONFIG_FILE}"
}

step_stack() {
  step "2/5 kube-prometheus-stack ${KUBE_PROMETHEUS_STACK_CHART_VERSION}"
  helm --kubeconfig "${KUBECONFIG_FILE}" upgrade --install kube-prometheus-stack "${WORK}/charts/kube-prometheus-stack-${KUBE_PROMETHEUS_STACK_CHART_VERSION}.tgz" --namespace monitoring --create-namespace \
    -f infrastructure/monitoring/values.yaml --atomic --wait --timeout "${TIMEOUT}s" >/dev/null
}

step_metrics_server() {
  step "3/5 metrics-server ${METRICS_SERVER_CHART_VERSION}"
  helm --kubeconfig "${KUBECONFIG_FILE}" upgrade --install metrics-server "${WORK}/charts/metrics-server-${METRICS_SERVER_CHART_VERSION}.tgz" --namespace kube-system \
    -f infrastructure/monitoring/metrics-server-values.yaml --atomic --wait --timeout "${TIMEOUT}s" >/dev/null
}

step_manifests() {
  step "4/5 the rules, the dashboards and the Grafana route of ${ENV_NAME}"
  kustomize build "infrastructure/monitoring/manifests/overlays/${ENV_NAME}" | kc apply --server-side --field-manager push-cd-monitoring -f - >/dev/null
  kc -n monitoring wait --for=jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status}'=True httproute/grafana --timeout="${TIMEOUT}s"
}

step_ready() {
  step "5/5 readiness: the stack answers, the metrics API works"
  local d deadline out
  for d in kube-prometheus-stack-operator kube-prometheus-stack-grafana kube-prometheus-stack-kube-state-metrics; do
    kc -n monitoring rollout status "deployment/${d}" --timeout="${TIMEOUT}s"
  done
  kc -n monitoring wait --for=condition=Available prometheus/kube-prometheus-stack-prometheus --timeout="${TIMEOUT}s"
  kc wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io --timeout="${TIMEOUT}s"
  deadline=$((SECONDS + TIMEOUT))
  until out="$(kc get --raw "${PROM}/api/v1/query?query=up" 2>/dev/null)" && [[ "${out}" == *'"status":"success"'* && "${out}" == *'"result":[{'* ]]; do
    [ "${SECONDS}" -lt "${deadline}" ] || die 1 "Prometheus did not answer a query with data within ${TIMEOUT}s (is the first scrape done?)"
    sleep 3
  done
  until kc top nodes >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || die 1 "kubectl top nodes did not work within ${TIMEOUT}s (metrics-server has not scraped the kubelets yet?)"
    sleep 3
  done
}

step_secret
step_stack
step_metrics_server
step_manifests
step_ready

log "RESULT ok env=${ENV_NAME} commit=${COMMIT} kube-prometheus-stack=${KUBE_PROMETHEUS_STACK_CHART_VERSION} metrics-server=${METRICS_SERVER_CHART_VERSION}"
