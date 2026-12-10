#!/usr/bin/env bash
# Container test of the runner setup logic (spec 004, user story 4): setup, publish, environments/settings (dry run) and teardown run as root in a throw-away
# Ubuntu container with a FAKE runner tarball. Nothing touches the host: no user, no service, no registration. The part that needs GitHub (registration)
# is proven by a fake config.sh that records how it was called.
#
#   runner/tests/container-test.sh [--evidence DIR]
# With --evidence DIR the transcript (container-test.log) and the systemd-analyze output (unit-security.txt, unit-verify.txt) are kept there.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
IMAGE="ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391"
EVID=""
while [ $# -gt 0 ]; do
  case "$1" in
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--evidence DIR]" >&2; exit 2 ;;
  esac
done
command -v docker >/dev/null || { echo "ERROR: docker not found" >&2; exit 2; }
if ! bash "${HERE}/static-checks.sh" >/dev/null 2>&1; then echo "REFUSING to run: runner/tests/static-checks.sh does not pass" >&2; exit 2; fi

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT
mkdir -p "${TMP}/fake/tar/bin" "${TMP}/fake/kube"
# a fake runner: run.sh and config.sh only; config.sh records its arguments (the token only as a hash) so the test can check the call
printf '#!/bin/sh\necho fake runner\n' >"${TMP}/fake/tar/run.sh"
cat >"${TMP}/fake/tar/config.sh" <<'CFGEOF'
#!/bin/sh
rec=/tmp/config-call
: >"${rec}"
while [ $# -gt 0 ]; do
  case "$1" in
    --token) shift; printf 'token-sha256 %s\n' "$(printf '%s' "$1" | sha256sum | cut -d' ' -f1)" >>"${rec}" ;;
    *) printf 'arg %s\n' "$1" >>"${rec}" ;;
  esac
  shift
done
printf 'user %s\n' "$(id -un)" >>"${rec}"
CFGEOF
chmod +x "${TMP}/fake/tar/run.sh" "${TMP}/fake/tar/config.sh"
printf 'fake\n' >"${TMP}/fake/tar/bin/Runner.Listener"
(cd "${TMP}/fake/tar" && tar czf "${TMP}/fake/runner.tar.gz" .)
SHA="$(sha256sum "${TMP}/fake/runner.tar.gz" | cut -d' ' -f1)"
sed -e "s/^RUNNER_SHA256=.*/RUNNER_SHA256=${SHA}/" "${REPO}/runner/versions.env" >"${TMP}/fake/versions-good.env"
sed -e "s/^RUNNER_SHA256=.*/RUNNER_SHA256=0000000000000000000000000000000000000000000000000000000000000000/" "${REPO}/runner/versions.env" >"${TMP}/fake/versions-bad.env"
printf 'apiVersion: v1\nkind: Config\nclusters:\n- name: kind-dev-cluster\n  cluster:\n    server: https://127.0.0.1:6443\n' >"${TMP}/fake/kube/dev-cluster.kubeconfig"
printf 'apiVersion: v1\nkind: Config\nclusters:\n- name: aks\n  cluster:\n    server: https://aks-prod.example.azmk8s.io:443\n' >"${TMP}/fake/kube/qa-cluster.kubeconfig"
printf 'apiVersion: v1\nkind: Config\nclusters:\n- name: kind-prod-cluster\n  cluster:\n    server: https://127.0.0.1:6445\n- name: aks\n  cluster:\n    server: https://aks-prod.example.azmk8s.io:443\n' >"${TMP}/fake/kube/prod-cluster.kubeconfig"

OUT="${TMP}/out.log"
rc=0
docker run --rm -v "${REPO}/runner:/repo/runner:ro" -v "${TMP}/fake:/fake:ro" -e RUNNER_TEST=1 "${IMAGE}" bash /repo/runner/tests/container-inner.sh >"${OUT}" 2>&1 || rc=$?
cat "${OUT}"
if [ -n "${EVID}" ]; then
  cp "${OUT}" "${EVID}/container-test.log"
  for f in unit-security.txt unit-verify.txt; do if grep -q "^=== ${f}$" "${OUT}"; then sed -n "/^=== ${f}$/,/^=== end$/p" "${OUT}" | sed '1d;$d' >"${EVID}/${f}"; fi; done
fi
exit "${rc}"
