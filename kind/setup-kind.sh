#!/usr/bin/env bash
# setup-kind.sh - create the dev, qa and prod KIND clusters (spec 002).
#
# One control-plane and two workers per cluster, node image and versions from versions.env, one kubeconfig per cluster
# in KIND_KUBECONFIG_DIR (default .kube/). Idempotent: a healthy cluster is left alone, a broken one is reported (use
# --force to re-create it). The default kubeconfig (~/.kube/config) and the current kubectl context are never touched.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

usage() {
  cat <<EOF
Usage: $0 [--force] [--verify] [--timeout SECONDS] [dev|qa|prod ...]

  --force      delete and re-create the named clusters even if they are healthy
  --verify     only check that the named clusters are healthy; change nothing (waits only if --timeout is given)
  --timeout N  seconds to wait for the nodes of one cluster to become Ready (default ${TIMEOUT})
  (no env)     all three environments

Environment: KIND_KUBECONFIG_DIR (default .kube), KIND_KEEP_ON_FAILURE=1 (keep a cluster that failed verification)
Exit codes: 0 ok | 1 a cluster is broken or could not be created | 2 usage or pre-flight failure (nothing was changed)
Output: one line "RESULT <env>-cluster created|unchanged|recreated|kubeconfig-restored elapsed=<n>s" per cluster.
EOF
}

FORCE=false
VERIFY=false
VERIFY_WAIT=0
ENVS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    -f | --force) FORCE=true; shift ;;
    --verify) VERIFY=true; shift ;;
    --timeout)
      [[ "${2:-}" =~ ^[0-9]+$ ]] || die 2 "--timeout needs a number of seconds"
      TIMEOUT="$2"; VERIFY_WAIT="$2"; shift 2 ;;
    dev | qa | prod) ENVS+=("$1"); shift ;;
    *) usage >&2; die 2 "unknown argument '$1'" ;;
  esac
done
[ "${#ENVS[@]}" -gt 0 ] || ENVS=("${ALL_ENVS[@]}")
if "${FORCE}" && "${VERIFY}"; then die 2 "--force and --verify exclude each other"; fi

preflight_host
for env in "${ENVS[@]}"; do
  [ -f "$(config_file "${env}")" ] || die 2 "cluster config not found: $(config_file "${env}")"
done
if ! "${VERIFY}"; then
  ensure_kubeconfig_dir
  to_create=()
  for env in "${ENVS[@]}"; do
    if ! cluster_exists "${env}"; then to_create+=("${env}"); fi
  done
  if [ "${#to_create[@]}" -gt 0 ]; then preflight_ports "${to_create[@]}"; fi
fi

create_cluster() {
  local env="$1" name config kc
  name="$(cluster_name "${env}")"
  config="$(config_file "${env}")"
  kc="$(kubeconfig_file "${env}")"
  log "${name}: creating (node image ${KIND_NODE_IMAGE%%@*}, Kubernetes ${KUBERNETES_VERSION})"
  (umask 077 && kind create cluster --name "${name}" --config "${config}" --image "${KIND_NODE_IMAGE}" \
    --kubeconfig "${kc}" --wait "${TIMEOUT}s") || {
    fail "${name}: kind create cluster failed"
    return 1
  }
  chmod 600 "${kc}"
  if ! verify_cluster "${env}" "${TIMEOUT}"; then
    if [ "${KIND_KEEP_ON_FAILURE:-0}" = 1 ]; then
      warn "${name}: kept for inspection (KIND_KEEP_ON_FAILURE=1); remove it with kind/teardown-kind.sh ${env}"
    else
      warn "${name}: deleting the half-created cluster"
      delete_cluster "${env}" || warn "${name}: could not delete the half-created cluster; run kind/teardown-kind.sh ${env}"
    fi
    return 1
  fi
}

status=0
for env in "${ENVS[@]}"; do
  name="$(cluster_name "${env}")"
  kc="$(kubeconfig_file "${env}")"
  started="${SECONDS}"

  if "${VERIFY}"; then
    if ! cluster_exists "${env}"; then fail "${name}: does not exist"; status=1; continue; fi
    if [ ! -f "${kc}" ]; then fail "${name}: kubeconfig ${kc} is missing (run setup without --verify to re-export it)"; status=1; continue; fi
    if verify_cluster "${env}" "${VERIFY_WAIT}"; then
      log "RESULT ${name} unchanged elapsed=$((SECONDS - started))s"
    else
      status=1
    fi
    continue
  fi

  if cluster_exists "${env}"; then
    if "${FORCE}"; then
      log "${name}: --force, deleting the existing cluster"
      delete_cluster "${env}" || exit 1
      create_cluster "${env}" || exit 1
      log "RESULT ${name} recreated elapsed=$((SECONDS - started))s"
    else
      restored=false
      if [ ! -f "${kc}" ]; then
        export_kubeconfig "${env}" || { fail "${name}: could not export the kubeconfig"; exit 1; }
        restored=true
      fi
      verify_cluster "${env}" "${TIMEOUT}" || exit 1
      if "${restored}"; then
        log "RESULT ${name} kubeconfig-restored elapsed=$((SECONDS - started))s"
      else
        log "RESULT ${name} unchanged elapsed=$((SECONDS - started))s"
      fi
    fi
  else
    create_cluster "${env}" || exit 1
    log "RESULT ${name} created elapsed=$((SECONDS - started))s"
  fi
done

exit "${status}"
