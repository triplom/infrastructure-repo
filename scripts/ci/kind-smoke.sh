#!/usr/bin/env bash
# KIND smoke test: validate every rendered application manifest against a REAL API server (server-side dry run).
#
#   scripts/ci/install-tools.sh smoke      # kubectl, kind, kustomize (pinned, verified)
#   scripts/ci/kind-smoke.sh               # needs Docker
#
# Safety (constitution IX): isolated kubeconfig (never ~/.kube/config), loopback-only API server, the cluster is
# always deleted. Results go through the same ratchet as the static gates (gate name "kind-smoke").
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=/dev/null
. "${REPO}/versions.env"
export PATH="${REPO}/.tools/bin:${PATH}"

for t in kind kubectl kustomize docker; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (run scripts/ci/install-tools.sh smoke)" >&2; exit 2; }
done

CLUSTER="qg-smoke-$$"
mkdir -p "${REPO}/.tools/report"
WORK="$(mktemp -d "${REPO}/.tools/smoke.XXXXXX")"
export KUBECONFIG="${WORK}/kubeconfig"   # isolated: kind and kubectl never touch ~/.kube/config
RESULTS="${REPO}/.tools/report/kind-smoke.tsv"
: > "${RESULTS}"

cleanup() {
  local rc=$?
  if grep -qx "${CLUSTER}" < <(kind get clusters 2>/dev/null); then
    if ! kind delete cluster --name "${CLUSTER}" --kubeconfig "${KUBECONFIG}" >/dev/null 2>&1; then
      echo "WARNING: could not delete KIND cluster ${CLUSTER}; remove it with: kind delete cluster --name ${CLUSTER}" >&2
      rc=1
    fi
  fi
  rm -rf "${WORK}"
  exit "${rc}"
}
trap cleanup EXIT

echo "creating KIND cluster ${CLUSTER} (${KIND_NODE_IMAGE})"
kind create cluster --name "${CLUSTER}" --kubeconfig "${KUBECONFIG}" --image "${KIND_NODE_IMAGE}" --wait 180s >/dev/null

server="$(kubectl config view --minify -o jsonpath='{.clusters[0].cluster.server}')"
case "${server}" in
  https://127.0.0.1:*|https://localhost:*) echo "API server: ${server} (loopback)" ;;
  *) echo "REFUSING: API server '${server}' is not loopback" >&2; exit 1 ;;
esac

mapfile -t targets < <(cd "${REPO}" && git ls-files --cached --others --exclude-standard -- 'apps/**/kustomization.yaml' 'templates/**/kustomization.yaml' | xargs -r -n1 dirname | sort -u)
echo "${#targets[@]} manifest directories"

for dir in "${targets[@]}"; do
  slug="$(echo "${dir}" | tr '/' '_')"
  rendered="${WORK}/${slug}.yaml"
  if ! out="$(cd "${REPO}" && kustomize build "${dir}" 2>&1 >"${rendered}")"; then
    printf '%s\t0\t%s\n' "${dir}" "render failed: $(echo "${out}" | grep -v '^# Warning' | head -1 | cut -c1-200)" >> "${RESULTS}"
    echo "FAIL ${dir} (render)"; continue
  fi
  for ns in $(grep -E '^  namespace: ' "${rendered}" | awk '{print $2}' | sort -u); do
    kubectl get namespace "${ns}" >/dev/null 2>&1 || kubectl create namespace "${ns}" >/dev/null
  done
  rc=0
  out="$(kubectl apply --server-side --dry-run=server -f "${rendered}" 2>&1)" || rc=$?
  crd_missing=0
  grep -qiE 'no matches for kind|resource mapping not found' <<<"${out}" && crd_missing=1
  # A bare cluster has no CRDs (ServiceMonitor, Certificate, ...): those objects are covered by the kubeconform gate.
  # Every other rejection is a real failure; objects of core kinds in the same file are still validated.
  errors="$(awk '{l=tolower($0)} l ~ /error|invalid|forbidden|unknown field/ && l !~ /no matches for kind|resource mapping not found/ {print; exit}' <<<"${out}" | cut -c1-220)"
  if [ -n "${errors}" ]; then
    printf '%s\t0\t%s\n' "${dir}" "apply rejected: ${errors}" >> "${RESULTS}"
    echo "FAIL ${dir} (server-side dry run)"
  elif [ "${rc}" -ne 0 ] && [ "${crd_missing}" -eq 0 ]; then
    printf '%s\t0\t%s\n' "${dir}" "apply rejected: $(echo "${out}" | tail -1 | cut -c1-200)" >> "${RESULTS}"
    echo "FAIL ${dir} (server-side dry run)"
  else
    printf '%s\t1\t%s\n' "${dir}" "$([ "${crd_missing}" -eq 1 ] && echo 'CRD-backed objects skipped (kubeconform covers them)')" >> "${RESULTS}"
    echo "ok   ${dir}$([ "${crd_missing}" -eq 1 ] && echo ' (CRD-backed objects skipped)')"
  fi
done

python3 "${HERE}/quality_gates.py" --ratchet-file "${RESULTS}" --ratchet-gate kind-smoke "$@"
