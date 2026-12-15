#!/usr/bin/env bash
# The Grafana admin Secret of a cluster (spec 007): created once, with a generated password that Git never sees.
#
#   scripts/platform/grafana-admin-secret.sh --kubeconfig FILE [--namespace monitoring] [--name grafana-admin]
#
# The password (24 alphanumeric characters, no trailing newline) is generated in this process and reaches the cluster through STANDARD INPUT only: never an argument (it would be
# visible in the process list), a file, the output or a commit (constitution V). An existing Secret is left exactly as it is, so a second run never changes the password of a running
# Grafana. Used by scripts/cd/apply-monitoring.sh; the pull scenario (ArgoCD creates no Secret) runs it as a bootstrap step.
# Exit codes: 0 created or already there | 1 the creation failed | 2 refused or misused (usage, unreadable or non-loopback kubeconfig).
# Safety (constitution IX): only the kubeconfig FILE it is given, only a loopback API server, never the current context.
set -euo pipefail

NAMESPACE="monitoring" NAME="grafana-admin" KUBECONFIG_FILE=""
log() { printf '%s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --kubeconfig) [ -n "${2:-}" ] || die 2 "--kubeconfig needs a file"; KUBECONFIG_FILE="$2"; shift 2 ;;
    --namespace) NAMESPACE="${2:-}"; shift 2 ;;
    --name) NAME="${2:-}"; shift 2 ;;
    *) die 2 "usage: $0 --kubeconfig FILE [--namespace NS] [--name NAME]" ;;
  esac
done
[ -n "${KUBECONFIG_FILE}" ] || die 2 "usage: $0 --kubeconfig FILE [--namespace NS] [--name NAME]"
for v in "${NAMESPACE}" "${NAME}"; do
  [[ "${v}" =~ ^[a-z0-9]([-a-z0-9]*[a-z0-9])?$ ]] || die 2 "'${v}' is not a DNS label"
done
[ -r "${KUBECONFIG_FILE}" ] || die 2 "the kubeconfig ${KUBECONFIG_FILE} is not readable"
server="$(kubectl --kubeconfig "${KUBECONFIG_FILE}" config view --minify -o jsonpath='{.clusters[0].cluster.server}')" || die 2 "the kubeconfig ${KUBECONFIG_FILE} cannot be read by kubectl"
case "${server}" in
  https://127.0.0.1:* | https://localhost:* | https://\[::1\]:*) ;;
  *) die 2 "the API server '${server}' is not loopback (the experiment clusters listen on loopback only): not touching it" ;;
esac

if kubectl --kubeconfig "${KUBECONFIG_FILE}" -n "${NAMESPACE}" get secret "${NAME}" >/dev/null 2>&1; then
  log "secret ${NAMESPACE}/${NAME} exists: left as it is"
  exit 0
fi
if ! kubectl --kubeconfig "${KUBECONFIG_FILE}" get namespace "${NAMESPACE}" >/dev/null 2>&1; then
  kubectl --kubeconfig "${KUBECONFIG_FILE}" create namespace "${NAMESPACE}" >/dev/null || die 1 "cannot create namespace ${NAMESPACE}"
fi
PW="$(dd if=/dev/urandom bs=48 count=1 2>/dev/null | base64 -w0 | tr -d '/+=' | cut -c1-24)"
[ "${#PW}" -ge 20 ] || die 1 "the generated password is too short"
printf '%s' "${PW}" | kubectl --kubeconfig "${KUBECONFIG_FILE}" -n "${NAMESPACE}" create secret generic "${NAME}" --from-literal=admin-user=admin --from-file=admin-password=/dev/stdin >/dev/null || die 1 "cannot create secret ${NAMESPACE}/${NAME}"
PW=""
log "secret ${NAMESPACE}/${NAME} created (the password was generated here and is not shown)"
