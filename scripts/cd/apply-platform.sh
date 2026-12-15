#!/usr/bin/env bash
# apply-platform.sh - install the platform of ONE environment from a checked-out, published commit and wait until it works (spec 006).
#
#   scripts/cd/apply-platform.sh --env dev|qa|prod [--kubeconfig FILE] [--timeout SECONDS] [--branch main]
#
# The platform: the Gateway API CRDs (pinned bundle, spec 006a), cert-manager, a local certificate authority, Traefik as the Gateway API controller, and the Gateway of the
# environment with its wildcard certificate. Versions and chart digests are in versions.env, the values and manifests in infrastructure/ (shared with the pull scenario).
# Sequence: pre-flight (tools, the cluster named by the kubeconfig is kind-<env>-cluster on loopback, a clean checkout whose HEAD is on origin/<branch>) -> every chart is
# downloaded and REFUSED unless its SHA-256 equals the pin (before any call to the cluster that changes it) -> the cluster must answer -> 1 CRDs -> 2 cert-manager (Helm
# --atomic --wait, then rollout of its three Deployments) -> 3 issuers (ClusterIssuer and CA Certificate Ready) -> 4 Traefik (Helm --atomic --wait, GatewayClass Accepted) ->
# 5 Gateway (Programmed, the redirect route Accepted) -> 6 the wildcard certificate (Ready). Every step fails the job and stops the steps after it. A second run
# repeats the steps and changes nothing (Helm upgrades to the same manifests, server-side apply of the same objects).
# Helm keeps its cache, config and data in a private temporary directory (no `helm repo add`, nothing in the home directory). Never `use-context`, never the user's
# kubeconfig, never `|| true`. Environment: CD_KUBECONFIG_DIR (default /srv/gh-runner/kubeconfig), CD_CRDS_SCRIPT (for tests).
# Exit codes: 0 installed and verified | 1 a step failed | 2 usage or refusal before any call that changes a cluster.
set -Eeuo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "${HERE}/lib.sh"

ENV_NAME="" KUBECONFIG_FILE="" TIMEOUT=300 BRANCH=main
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_NAME="${2:-}"; shift 2 ;;
    --kubeconfig) KUBECONFIG_FILE="${2:-}"; shift 2 ;;
    --timeout) TIMEOUT="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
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
for v in CERT_MANAGER_CHART_VERSION CERT_MANAGER_CHART_REPO CERT_MANAGER_CHART_SHA256 TRAEFIK_CHART_VERSION TRAEFIK_CHART_REPO TRAEFIK_CHART_SHA256 GATEWAY_CRDS_VERSION; do
  [ -n "${!v:-}" ] || die 2 "${v} is not set in versions.env: the platform must be pinned"
done
CRDS_SCRIPT="${CD_CRDS_SCRIPT:-${HERE}/../platform/gateway-api-crds.sh}"
log "COMMIT ${COMMIT}"
log "TARGET ${ENV_NAME} ${CLUSTER_NAME} kubeconfig=$(basename "${KUBECONFIG_FILE}")"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
export HELM_CACHE_HOME="${WORK}/helm/cache"
export HELM_CONFIG_HOME="${WORK}/helm/config"
export HELM_DATA_HOME="${WORK}/helm/data"
mkdir -p "${WORK}/charts" "${HELM_CACHE_HOME}" "${HELM_CONFIG_HOME}" "${HELM_DATA_HOME}"

STEP="pre-flight"
# What a person needs to see after a failed step: the pods of the cluster (a failed install is otherwise only "context deadline exceeded"). Diagnostics never change the exit code.
diagnose() {
  echo "--- pods of ${CLUSTER_NAME} after the failure ---" >&2
  if ! kc get pods -A -o wide >&2; then echo "(the cluster could not be asked)" >&2; fi
}
trap 'echo "ERROR: step ${STEP} failed" >&2; diagnose; exit 1' ERR

# verify_chart NAME: download the chart and refuse it unless its SHA-256 equals the pin of versions.env
verify_chart() {
  local NAME="$1" PREFIX VERSION REPO EXPECTED ACTUAL
  PREFIX="$(printf '%s' "${NAME}" | tr 'a-z-' 'A-Z_')"
  VERSION="${PREFIX}_CHART_VERSION"; VERSION="${!VERSION}"
  REPO="${PREFIX}_CHART_REPO"; REPO="${!REPO}"
  EXPECTED="${PREFIX}_CHART_SHA256"; EXPECTED="${!EXPECTED}"
  helm pull "${NAME}" --repo "${REPO}" --version "${VERSION}" --destination "${WORK}/charts" >/dev/null || die 1 "the chart ${NAME} ${VERSION} cannot be downloaded from ${REPO}"
  ACTUAL="$(sha256sum "${WORK}/charts/${NAME}-${VERSION}.tgz" | cut -d' ' -f1)"
  if [ "${ACTUAL}" != "${EXPECTED}" ]; then
    die 1 "the chart ${NAME} ${VERSION} downloaded from ${REPO} has SHA-256 ${ACTUAL}, the pin in versions.env is ${EXPECTED}: refusing it (nothing was installed)"
  fi
  log "CHART ${NAME} ${VERSION} sha256=${ACTUAL} (matches the pin)"
}
for NAME in cert-manager traefik; do verify_chart "${NAME}"; done

kc get --raw /readyz >/dev/null 2>&1 || die 1 "the cluster ${CLUSTER_NAME} does not answer (is it running? does the kubeconfig still match it? runner/publish-kubeconfigs.sh)"

step() { STEP="$1"; log "STEP $1"; }

step_crds() {
  step "1/6 the Gateway API CRDs ${GATEWAY_CRDS_VERSION} (pinned bundle)"
  bash "${CRDS_SCRIPT}" --apply "${KUBECONFIG_FILE}" >/dev/null
}

step_cert_manager() {
  step "2/6 cert-manager ${CERT_MANAGER_CHART_VERSION}"
  helm --kubeconfig "${KUBECONFIG_FILE}" upgrade --install cert-manager "${WORK}/charts/cert-manager-${CERT_MANAGER_CHART_VERSION}.tgz" --namespace cert-manager --create-namespace \
    -f infrastructure/cert-manager/values.yaml --atomic --wait --timeout "${TIMEOUT}s" >/dev/null
  local d
  for d in cert-manager cert-manager-cainjector cert-manager-webhook; do
    kc -n cert-manager rollout status "deployment/${d}" --timeout="${TIMEOUT}s"
  done
}

step_issuers() {
  step "3/6 the local certificate authority"
  kustomize build infrastructure/cert-manager/issuers | kc apply --server-side --field-manager push-cd-platform -f - >/dev/null
  kc wait --for=condition=Ready clusterissuer/selfsigned-bootstrap --timeout="${TIMEOUT}s"
  kc -n cert-manager wait --for=condition=Ready certificate/gitops-local-ca --timeout="${TIMEOUT}s"
  kc wait --for=condition=Ready clusterissuer/gitops-local-ca --timeout="${TIMEOUT}s"
}

step_traefik() {
  step "4/6 Traefik chart ${TRAEFIK_CHART_VERSION} (the Gateway API controller)"
  helm --kubeconfig "${KUBECONFIG_FILE}" upgrade --install traefik "${WORK}/charts/traefik-${TRAEFIK_CHART_VERSION}.tgz" --namespace traefik --create-namespace \
    -f infrastructure/traefik/values.yaml --atomic --wait --timeout "${TIMEOUT}s" >/dev/null
  kc -n traefik rollout status deployment/traefik --timeout="${TIMEOUT}s"
  kc wait --for=condition=Accepted gatewayclass/traefik --timeout="${TIMEOUT}s"
}

step_gateway() {
  step "5/6 the Gateway of ${ENV_NAME}"
  kustomize build "infrastructure/gateway/overlays/${ENV_NAME}" | kc apply --server-side --field-manager push-cd-platform -f - >/dev/null
  kc -n traefik wait --for=condition=Programmed gateway/gitops-gateway --timeout="${TIMEOUT}s"
  kc -n traefik wait --for=jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status}'=True httproute/https-redirect --timeout="${TIMEOUT}s"
}

step_certificate() {
  step "6/6 the wildcard certificate of the Gateway"
  local deadline=$((SECONDS + TIMEOUT))
  until kc -n traefik get certificate gitops-gateway-tls -o name >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || die 1 "the certificate gitops-gateway-tls did not appear within ${TIMEOUT}s (cert-manager creates it from the Gateway annotation: is the issuer gitops-local-ca Ready?)"
    sleep 1
  done
  kc -n traefik wait --for=condition=Ready certificate/gitops-gateway-tls --timeout="${TIMEOUT}s"
}

step_crds
step_cert_manager
step_issuers
step_traefik
step_gateway
step_certificate

log "RESULT ok env=${ENV_NAME} commit=${COMMIT} cert-manager=${CERT_MANAGER_CHART_VERSION} traefik-chart=${TRAEFIK_CHART_VERSION} gateway-api=${GATEWAY_CRDS_VERSION}"
