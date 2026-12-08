#!/usr/bin/env bash
# teardown-kind.sh - delete the dev, qa and prod KIND clusters and their kubeconfig files (spec 002).
#
# Only these three clusters are ever deleted: any other argument is refused, and other kind clusters on the host (for
# example "girus") are never listed or touched. The default kubeconfig (~/.kube/config) is never modified. The shared Docker
# network "kind" is left in place because it may serve other clusters.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

usage() {
  cat <<EOF
Usage: $0 [dev|qa|prod ...]      (no argument: all three environments)

Exit codes: 0 ok (also when nothing exists) | 1 a cluster could not be deleted | 2 usage or pre-flight failure
Output: one line "RESULT <env>-cluster deleted|absent elapsed=<n>s" per cluster.
EOF
}

ENVS=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help) usage; exit 0 ;;
    dev | qa | prod) ENVS+=("$1"); shift ;;
    *) usage >&2; die 2 "refusing '$1': only dev, qa and prod can be deleted; nothing was deleted" ;;
  esac
done
[ "${#ENVS[@]}" -gt 0 ] || ENVS=("${ALL_ENVS[@]}")

preflight_host

for env in "${ENVS[@]}"; do
  name="$(cluster_name "${env}")"
  started="${SECONDS}"
  if cluster_exists "${env}"; then
    log "${name}: deleting"
    delete_cluster "${env}" || exit 1
    log "RESULT ${name} deleted elapsed=$((SECONDS - started))s"
  else
    rm -f "$(kubeconfig_file "${env}")"
    log "RESULT ${name} absent elapsed=$((SECONDS - started))s"
  fi
  left="$(docker ps -aq --filter "label=io.x-k8s.kind.cluster=${name}")"
  if [ -n "${left}" ]; then
    fail "${name}: node containers are still present after deletion: ${left//$'\n'/ }"
    exit 1
  fi
done
