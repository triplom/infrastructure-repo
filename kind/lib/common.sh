#!/usr/bin/env bash
# Shared helpers for kind/setup-kind.sh and kind/teardown-kind.sh (spec 002). Sourced, never executed.
#
# Safety (constitution principle IX): every kind and kubectl call names its kubeconfig file explicitly. The default
# kubeconfig (~/.kube/config) is never read, written or switched: KUBECONFIG is pointed at /dev/null so that a call that
# forgets --kubeconfig fails loudly instead of falling back to it. Nothing is installed and sudo is never used.

if [ -n "${KIND_COMMON_LOADED:-}" ]; then
  return 0
fi
KIND_COMMON_LOADED=1

KIND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_DIR="$(cd "${KIND_DIR}/.." && pwd)"
# KIND_VERSIONS_FILE exists for the lifecycle test (it simulates a different pin); normal use never sets it.
VERSIONS_FILE="${KIND_VERSIONS_FILE:-${REPO_DIR}/versions.env}"
# shellcheck source=/dev/null
. "${VERSIONS_FILE}"

export PATH="${REPO_DIR}/.tools/bin:${PATH}"
export KUBECONFIG=/dev/null

# shellcheck disable=SC2034  # ALL_ENVS and TIMEOUT are used by the scripts that source this file
ALL_ENVS=(dev qa prod)
KUBECONFIG_DIR="${KIND_KUBECONFIG_DIR:-${REPO_DIR}/.kube}"
# shellcheck disable=SC2034
TIMEOUT="${KIND_TIMEOUT:-300}"

log() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
fail() { printf 'FAIL %s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

valid_env() {
  case "$1" in dev | qa | prod) return 0 ;; *) return 1 ;; esac
}

cluster_name() { printf '%s-cluster' "$1"; }
config_file() { printf '%s/clusters/%s-cluster-config.yaml' "${KIND_DIR}" "$1"; }
kubeconfig_file() { printf '%s/%s-cluster.kubeconfig' "${KUBECONFIG_DIR}" "$1"; }
api_port() { sed -n 's/^[[:space:]]*apiServerPort:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$(config_file "$1")"; }
host_ports() { sed -n 's/^[[:space:]]*hostPort:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$(config_file "$1")"; }

cluster_exists() {
  local list
  list="$(kind get clusters 2>/dev/null)" || die 1 "kind get clusters failed (is Docker running?)"
  grep -qx "$(cluster_name "$1")" <<<"${list}"
}

# Pre-flight checks that do not depend on the environments: exit 2 on any problem, change nothing.
preflight_host() {
  [ "$(id -u)" -ne 0 ] || die 2 "do not run this script as root"
  command -v docker >/dev/null || die 2 "docker not found"
  if [ -n "${DOCKER_HOST:-}" ]; then
    case "${DOCKER_HOST}" in
      unix://*) ;;
      *) die 2 "DOCKER_HOST=${DOCKER_HOST} is not a local socket; refusing to create clusters on a remote Docker daemon" ;;
    esac
  fi
  local endpoint
  if endpoint="$(docker context inspect --format '{{.Endpoints.docker.Host}}' 2>/dev/null)"; then
    case "${endpoint}" in
      "" | unix://*) ;;
      *) die 2 "the active Docker context points to ${endpoint}, which is not a local socket" ;;
    esac
  fi
  docker info >/dev/null 2>&1 || die 2 "Docker is not reachable (is the daemon running and is your user allowed to use it?)"

  local tool path
  for tool in kind kubectl; do
    path="$(command -v "${tool}")" || die 2 "${tool} not found; run: scripts/ci/install-tools.sh smoke"
    [ "${path}" = "${REPO_DIR}/.tools/bin/${tool}" ] || die 2 "pinned ${tool} not found in .tools/bin; run: scripts/ci/install-tools.sh smoke"
  done
  local version
  version="$(kind version 2>/dev/null)" || die 2 "kind does not run; run: scripts/ci/install-tools.sh smoke"
  [[ "${version}" == *"v${KIND_VERSION} "* ]] || die 2 "kind is not v${KIND_VERSION}; run: scripts/ci/install-tools.sh smoke"
  version="$(kubectl version --client 2>/dev/null)" || die 2 "kubectl does not run; run: scripts/ci/install-tools.sh smoke"
  [[ "${version}" == *"v${KUBECTL_VERSION}"* ]] || die 2 "kubectl is not v${KUBECTL_VERSION}; run: scripts/ci/install-tools.sh smoke"
}

ensure_kubeconfig_dir() {
  mkdir -p "${KUBECONFIG_DIR}" 2>/dev/null || die 2 "cannot create ${KUBECONFIG_DIR}"
  chmod 700 "${KUBECONFIG_DIR}" 2>/dev/null || die 2 "cannot restrict ${KUBECONFIG_DIR}"
  [ -w "${KUBECONFIG_DIR}" ] || die 2 "${KUBECONFIG_DIR} is not writable"
}

port_in_use() {
  local out
  out="$(ss -H -ltn "sport = :$1" 2>/dev/null)" || die 2 "ss failed while checking port $1"
  [ -n "${out}" ]
}

# preflight_ports ENV...: every host port of the clusters about to be created must be free.
preflight_ports() {
  command -v ss >/dev/null || die 2 "ss not found (package iproute2); cannot check host ports"
  local env port ports
  for env in "$@"; do
    mapfile -t ports < <(api_port "${env}"; host_ports "${env}")
    for port in "${ports[@]}"; do
      if port_in_use "${port}"; then
        die 2 "host port ${port} (needed by $(cluster_name "${env}")) is already in use; nothing was created"
      fi
    done
  done
}

# retry SECONDS CMD...: run CMD until it succeeds or the budget is spent (one attempt when the budget is 0).
retry() {
  local budget="$1"
  shift
  local end=$((SECONDS + budget))
  while :; do
    if "$@" >/dev/null 2>&1; then return 0; fi
    [ "${SECONDS}" -lt "${end}" ] || return 1
    sleep 3
  done
}

ready_nodes() {
  kubectl --kubeconfig "$1" get nodes --no-headers 2>/dev/null | awk '$2 == "Ready" {n++} END {print n + 0}'
}
three_ready() { [ "$(ready_nodes "$1")" = 3 ]; }
coredns_available() {
  local n
  n="$(kubectl --kubeconfig "$1" -n kube-system get deployment coredns -o jsonpath='{.status.availableReplicas}' 2>/dev/null)" || return 1
  [ "${n:-0}" -ge 1 ]
}

# verify_cluster ENV WAIT_SECONDS: 0 when the cluster is healthy, 1 (with one FAIL line) otherwise.
# Healthy = 3 nodes (1 control-plane + 2 workers), all running the pinned image, loopback API server,
# all nodes Ready within WAIT_SECONDS, kubelets at the pinned Kubernetes version, CoreDNS available.
verify_cluster() {
  local env="$1" wait_s="${2:-0}" name kc node img state server versions
  name="$(cluster_name "${env}")"
  kc="$(kubeconfig_file "${env}")"
  local nodes=()
  mapfile -t nodes < <(kind get nodes --name "${name}" 2>/dev/null | sort)
  if [ "${#nodes[@]}" -ne 3 ]; then
    fail "${name}: expected 3 nodes (1 control-plane, 2 workers), found ${#nodes[@]}; use --force to re-create"
    return 1
  fi
  for node in "${nodes[@]}"; do
    state="$(docker inspect --format '{{.State.Running}}' "${node}" 2>/dev/null || echo missing)"
    if [ "${state}" != true ]; then
      fail "${name}: node ${node} is not running (docker start ${node}, or use --force to re-create)"
      return 1
    fi
    img="$(docker inspect --format '{{.Config.Image}}' "${node}" 2>/dev/null)" || img=""
    if [ "${img}" != "${KIND_NODE_IMAGE}" ]; then
      fail "${name}: node image of ${node} is ${img}, pinned ${KIND_NODE_IMAGE}; use --force to re-create"
      return 1
    fi
  done
  server="$(kubectl --kubeconfig "${kc}" config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null)" || server=""
  case "${server}" in
    https://127.0.0.1:* | https://localhost:*) ;;
    *) fail "${name}: API server '${server}' is not loopback (https://127.0.0.1:<port>)"; return 1 ;;
  esac
  if ! retry "${wait_s}" three_ready "${kc}"; then
    fail "${name}: $(ready_nodes "${kc}") of 3 nodes Ready after ${wait_s}s"
    return 1
  fi
  versions="$(kubectl --kubeconfig "${kc}" get nodes -o jsonpath='{range .items[*]}{.status.nodeInfo.kubeletVersion}{"\n"}{end}' 2>/dev/null | sort -u | tr '\n' ' ')"
  if [ "${versions}" != "v${KUBERNETES_VERSION} " ]; then
    fail "${name}: kubelet version(s) '${versions% }' differ from the pinned v${KUBERNETES_VERSION}; use --force to re-create"
    return 1
  fi
  if ! retry "${wait_s}" coredns_available "${kc}"; then
    fail "${name}: CoreDNS is not available after ${wait_s}s"
    return 1
  fi
  return 0
}

export_kubeconfig() {
  local env="$1" kc
  kc="$(kubeconfig_file "${env}")"
  (umask 077 && kind get kubeconfig --name "$(cluster_name "${env}")" >"${kc}") || return 1
  chmod 600 "${kc}"
}

delete_cluster() {
  local env="$1" kc out
  kc="$(kubeconfig_file "${env}")"
  [ -f "${kc}" ] || (umask 077 && : >"${kc}")
  if ! out="$(kind delete cluster --name "$(cluster_name "${env}")" --kubeconfig "${kc}" 2>&1)"; then
    fail "$(cluster_name "${env}"): kind delete failed: ${out}"
    return 1
  fi
  rm -f "${kc}"
}
