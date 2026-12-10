#!/usr/bin/env bash
# publish-kubeconfigs.sh - make the kubeconfig of a KIND cluster readable by the runner user, and by nobody else (spec 004). Run by the owner (no root).
#
#   runner/publish-kubeconfigs.sh [--src-dir DIR] [dev|qa|prod ...]     publish (no env: all three)
#   runner/publish-kubeconfigs.sh --remove [dev|qa|prod ...]            remove published files
#
# Copies .kube/<env>-cluster.kubeconfig (written by kind/setup-kind.sh) to /srv/gh-runner/kubeconfig/ with mode 0640; the setgid directory gives the file
# the group gh-runner. Refuses (exit 2) a file that is missing, a file with any API server that is not loopback, and the owner's own ~/.kube.
# Run it again after every cluster re-creation: KIND certificates change, and a stale file makes the job fail loudly (x509), never silently.
# Exit codes: 0 ok | 2 usage, pre-flight or safety refusal (nothing was published for that environment)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

SRC="$(cd "${SCRIPT_DIR}/.." && pwd)/.kube"
REMOVE=0
ENVS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --src-dir) SRC="${2:-}"; shift 2 ;;
    --remove) REMOVE=1; shift ;;
    -h | --help) sed -n '2,11p' "$0"; exit 0 ;;
    dev | qa | prod) ENVS+=("$1"); shift ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done
if [ "${#ENVS[@]}" -eq 0 ]; then ENVS=(dev qa prod); fi
[ "$(id -u)" -ne 0 ] || die 2 "run this as the owner of the clusters, not as root"
[ -d "${KUBECONFIG_PUBLISH_DIR}" ] || die 2 "${KUBECONFIG_PUBLISH_DIR} does not exist: the owner asks for runner/setup-runner.sh first"
[ -w "${KUBECONFIG_PUBLISH_DIR}" ] || die 2 "${KUBECONFIG_PUBLISH_DIR} is not writable for $(id -un): setup-runner.sh --owner must name this user"

rc=0
for e in "${ENVS[@]}"; do
  dest="${KUBECONFIG_PUBLISH_DIR}/${e}-cluster.kubeconfig"
  if [ "${REMOVE}" -eq 1 ]; then
    rm -f -- "${dest}"
    log "RESULT ${e}-cluster kubeconfig removed"
    continue
  fi
  case "${SRC%/}" in "${HOME}/.kube") die 2 "refusing to publish from ${HOME}/.kube: that is the user's own kubeconfig (constitution IX)" ;; esac
  src="${SRC}/${e}-cluster.kubeconfig"
  if [ ! -f "${src}" ]; then fail_msg="no kubeconfig at ${src} (kind/setup-kind.sh ${e})"; printf 'ERROR: %s\n' "${fail_msg}" >&2; rc=2; continue; fi
  servers="$(sed -n 's/^[[:space:]]*server:[[:space:]]*//p' "${src}")"
  if [ -z "${servers}" ]; then printf 'ERROR: %s\n' "${e}-cluster: no API server in ${src}" >&2; rc=2; continue; fi
  bad=""
  while IFS= read -r s; do
    case "${s}" in https://127.0.0.1:* | https://localhost:*) ;; *) bad="${s}" ;; esac
  done <<<"${servers}"
  if [ -n "${bad}" ]; then printf 'ERROR: %s\n' "${e}-cluster: API server '${bad}' is not loopback; refusing to publish it (constitution IX)" >&2; rc=2; continue; fi
  install -m 0640 "${src}" "${dest}"
  log "RESULT ${e}-cluster kubeconfig published to ${dest} (mode $(stat -c '%a' "${dest}"), group $(stat -c '%G' "${dest}"))"
done
exit "${rc}"
