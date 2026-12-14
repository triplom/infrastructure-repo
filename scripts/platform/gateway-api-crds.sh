#!/usr/bin/env bash
# The Gateway API CRD bundle of this experiment (spec 006a): pinned by version, URL and SHA-256 in versions.env, downloaded once, verified, cached, printed.
# The bundle is not vendored (1.2 MB of generated CRDs, twice): the pin makes a replaced or corrupted download impossible to install.
#
#   scripts/platform/gateway-api-crds.sh [--versions FILE] [--cache DIR]                 print the path of the verified bundle
#   scripts/platform/gateway-api-crds.sh ... --apply KUBECONFIG                          also apply it server-side to a loopback cluster and wait for Established
#
# Exit codes: 0 ok; 1 a step failed (download, checksum, version, apply, wait); 2 refused or misused (usage, missing pins, unreadable or non-loopback kubeconfig).
# Safety (constitution V and IX): --apply uses the kubeconfig FILE it is given (never ~/.kube/config, KUBECONFIG or the current context), only for a loopback API
# server. Logs go to stderr; stdout is the path only, so callers can use $(...).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
VERSIONS="${REPO}/versions.env"
CACHE="${REPO}/.tools/cache"
APPLY=""

log() { printf '%s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --versions) [ -n "${2:-}" ] || die 2 "--versions needs a file"; VERSIONS="$2"; shift 2 ;;
    --cache) [ -n "${2:-}" ] || die 2 "--cache needs a directory"; CACHE="$2"; shift 2 ;;
    --apply) [ -n "${2:-}" ] || die 2 "--apply needs a kubeconfig file"; APPLY="$2"; shift 2 ;;
    *) die 2 "usage: $0 [--versions FILE] [--cache DIR] [--apply KUBECONFIG]" ;;
  esac
done

[ -r "${VERSIONS}" ] || die 2 "cannot read ${VERSIONS}"
# shellcheck source=/dev/null
. "${VERSIONS}"
for v in GATEWAY_CRDS_VERSION GATEWAY_CRDS_URL GATEWAY_CRDS_SHA256; do
  [ -n "${!v:-}" ] || die 2 "${v} is not set in ${VERSIONS}: the Gateway API bundle must be pinned (version, URL and SHA-256)"
done

BUNDLE="${CACHE}/gateway-api-${GATEWAY_CRDS_VERSION}-standard-install.yaml"

# verify FILE: SHA-256 equals the pin and every CRD of the bundle carries the pinned bundle-version
verify() {
  local file="$1" actual versions
  actual="$(sha256sum "${file}" | cut -d' ' -f1)"
  if [ "${actual}" != "${GATEWAY_CRDS_SHA256}" ]; then
    log "SHA-256 of the bundle is ${actual}, the pin is ${GATEWAY_CRDS_SHA256}"
    return 1
  fi
  versions="$(grep -h 'gateway.networking.k8s.io/bundle-version:' "${file}" | awk '{print $2}' | sort -u | paste -sd, -)"
  if [ "${versions}" != "${GATEWAY_CRDS_VERSION}" ]; then
    log "bundle-version annotation(s) of the bundle: '${versions}', the pin is ${GATEWAY_CRDS_VERSION}"
    return 1
  fi
}

mkdir -p "${CACHE}"
if [ -f "${BUNDLE}" ] && verify "${BUNDLE}" 2>/dev/null; then
  log "gateway api ${GATEWAY_CRDS_VERSION}: cached and verified"
else
  rm -f "${BUNDLE}"
  tmp="$(mktemp "${CACHE}/.download.XXXXXX")"
  trap 'rm -f "${tmp}"' EXIT
  log "gateway api ${GATEWAY_CRDS_VERSION}: downloading ${GATEWAY_CRDS_URL}"
  curl -fsSL --retry 3 --retry-delay 2 --max-time 180 -o "${tmp}" "${GATEWAY_CRDS_URL}" || die 1 "download of ${GATEWAY_CRDS_URL} failed"
  verify "${tmp}" || die 1 "the downloaded bundle does not match the pin (SHA-256 / bundle-version) in ${VERSIONS}: refusing it"
  mv "${tmp}" "${BUNDLE}"
  trap - EXIT
  log "gateway api ${GATEWAY_CRDS_VERSION}: verified (SHA-256 ${GATEWAY_CRDS_SHA256})"
fi

if [ -n "${APPLY}" ]; then
  [ -r "${APPLY}" ] || die 2 "the kubeconfig ${APPLY} is not readable"
  server="$(kubectl --kubeconfig "${APPLY}" config view --minify -o jsonpath='{.clusters[0].cluster.server}')" || die 2 "the kubeconfig ${APPLY} cannot be read by kubectl"
  case "${server}" in
    https://127.0.0.1:* | https://localhost:* | https://\[::1\]:*) ;;
    *) die 2 "the API server '${server}' is not loopback (the experiment clusters listen on loopback only): not applying" ;;
  esac
  applied="$(kubectl --kubeconfig "${APPLY}" apply --server-side --field-manager gateway-api-crds --request-timeout=120s -f "${BUNDLE}" -o name)" || die 1 "applying the bundle failed"
  crds="$(printf '%s\n' "${applied}" | grep '^customresourcedefinition')" || die 1 "the apply reported no CustomResourceDefinition"
  # shellcheck disable=SC2086 # one argument per object name
  kubectl --kubeconfig "${APPLY}" wait --for=condition=Established --timeout=120s ${crds} >&2 || die 1 "the Gateway API CRDs did not become Established"
  log "gateway api ${GATEWAY_CRDS_VERSION}: $(printf '%s\n' "${crds}" | wc -l) CRDs applied and Established"
fi

printf '%s\n' "${BUNDLE}"
