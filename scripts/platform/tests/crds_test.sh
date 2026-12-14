#!/usr/bin/env bash
# Tests of scripts/platform/gateway-api-crds.sh (spec 006a): the bundle is downloaded, verified (SHA-256 and bundle-version), cached and printed; every other
# case is refused. A local file:// bundle and a fake kubectl: no network, no cluster (the real bundle on real clusters is the acceptance test of spec 005).
#
#   scripts/platform/tests/crds_test.sh [--tsv FILE]    run the cases; with --tsv write one row per case (case, expected exit, actual exit, result)
#   scripts/platform/tests/crds_test.sh --self-test     prove that every case can fail: seven deliberate defects of the script must each make the run fail
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
SCRIPT="${CRDS_SCRIPT:-${REPO}/scripts/platform/gateway-api-crds.sh}"
TSV=""
SELF=0
while [ $# -gt 0 ]; do
  case "$1" in
    --tsv) TSV="${2:-}"; shift 2 ;;
    --self-test) SELF=1; shift ;;
    *) echo "usage: $0 [--tsv FILE] | --self-test" >&2; exit 2 ;;
  esac
done

if [ "${SELF}" = 1 ]; then
  M="$(mktemp -d)"
  trap 'rm -rf "${M}"' EXIT
  ORIG="${REPO}/scripts/platform/gateway-api-crds.sh"
  # each line: description <TAB> sed expression applied to a copy of the script
  MUTANTS=$'the checksum is not compared\ts/if \[ "${actual}" != "${GATEWAY_CRDS_SHA256}" \]; then/if false; then/
the bundle-version is not compared\ts/if \[ "${versions}" != "${GATEWAY_CRDS_VERSION}" \]; then/if false; then/
a cached file is trusted without verification\ts/if \[ -f "${BUNDLE}" \] \&\& verify "${BUNDLE}" 2>\/dev\/null; then/if [ -f "${BUNDLE}" ]; then/
a non-loopback API server is accepted\ts/\*) die 2 "the API server .*$/*) ;;/
the apply is client-side\ts/apply --server-side --field-manager gateway-api-crds/apply --field-manager gateway-api-crds/
the apply does not name the kubeconfig\ts/kubectl --kubeconfig "${APPLY}" apply/kubectl apply/
the wait for Established is skipped\ts/^  kubectl --kubeconfig "${APPLY}" wait.*$/  true/'
  n=0
  bad=0
  while IFS=$'\t' read -r desc expr; do
    [ -n "${desc}" ] || continue
    n=$((n + 1))
    sed "${expr}" "${ORIG}" >"${M}/mut.sh"
    chmod +x "${M}/mut.sh"
    if cmp -s "${ORIG}" "${M}/mut.sh"; then echo "FAIL self-test: the defect '${desc}' did not change the script (stale expression)"; bad=$((bad + 1)); continue; fi
    if CRDS_SCRIPT="${M}/mut.sh" bash "${BASH_SOURCE[0]}" >"${M}/out.txt" 2>&1; then
      echo "FAIL self-test: the defect '${desc}' was NOT caught"
      bad=$((bad + 1))
    else
      echo "ok   self-test: caught: ${desc}"
    fi
  done <<<"${MUTANTS}"
  echo "== self-test: ${n} defects, ${bad} not caught"
  [ "${bad}" -eq 0 ]
  exit
fi

W="$(mktemp -d)"
trap 'rm -rf "${W}"' EXIT
FAILED=0
CASES=0
[ -z "${TSV}" ] || printf 'case\texpected_exit\tactual_exit\tresult\n' >"${TSV}"

[ -x "${SCRIPT}" ] || { echo "FAIL ${SCRIPT#"${REPO}/"} does not exist or is not executable"; exit 1; }

VERSION="v9.9.9"
mkdir -p "${W}/srv" "${W}/bin"
cat >"${W}/srv/bundle.yaml" <<YAML
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata:
  annotations:
    gateway.networking.k8s.io/bundle-version: ${VERSION}
    gateway.networking.k8s.io/channel: standard
  name: gateways.gateway.networking.k8s.io
spec:
  group: gateway.networking.k8s.io
---
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata:
  annotations:
    gateway.networking.k8s.io/bundle-version: ${VERSION}
  name: httproutes.gateway.networking.k8s.io
spec:
  group: gateway.networking.k8s.io
YAML
SHA="$(sha256sum "${W}/srv/bundle.yaml" | cut -d' ' -f1)"
sed "s/${VERSION}/v1.0.0/" "${W}/srv/bundle.yaml" >"${W}/srv/other-version.yaml"
OTHER_SHA="$(sha256sum "${W}/srv/other-version.yaml" | cut -d' ' -f1)"

versions() { # FILE URL SHA VERSION
  printf 'GATEWAY_CRDS_VERSION=%s\nGATEWAY_CRDS_URL=%s\nGATEWAY_CRDS_SHA256=%s\n' "$4" "$2" "$3" >"$1"
}
versions "${W}/good.env" "file://${W}/srv/bundle.yaml" "${SHA}" "${VERSION}"
versions "${W}/badsha.env" "file://${W}/srv/bundle.yaml" "$(printf '0%.0s' $(seq 64))" "${VERSION}"
versions "${W}/badversion.env" "file://${W}/srv/other-version.yaml" "${OTHER_SHA}" "${VERSION}"
versions "${W}/missing-file.env" "file://${W}/srv/does-not-exist.yaml" "${SHA}" "${VERSION}"
printf 'GATEWAY_CRDS_VERSION=%s\n' "${VERSION}" >"${W}/novars.env"

cat >"${W}/bin/kubectl" <<'STUB'
#!/usr/bin/env bash
echo "kubectl $*" >>"${STUB_LOG}"
case " $* " in
  *" config view "*) if [[ "$*" == *server* ]]; then printf '%s' "${STUB_SERVER}"; else printf 'kind-dev-cluster'; fi ;;
  *" apply "*) printf 'customresourcedefinition.apiextensions.k8s.io/gateways.gateway.networking.k8s.io\ncustomresourcedefinition.apiextensions.k8s.io/httproutes.gateway.networking.k8s.io\n' ;;
  *" wait "*) exit "${STUB_WAIT_RC:-0}" ;;
esac
STUB
chmod +x "${W}/bin/kubectl"
: >"${W}/kubeconfig"

# case NAME EXPECTED_RC CONDITION_DESCRIPTION -- command...: runs the command; the case passes when the exit code is EXPECTED_RC and the extra check (run after) holds
case_run() {
  local name="$1" expected="$2" after="$3" rc=0 result=ok
  shift 3
  CASES=$((CASES + 1))
  OUT="${W}/out.$CASES"
  ERR="${W}/err.$CASES"
  "$@" >"${OUT}" 2>"${ERR}" || rc=$?
  if [ "${rc}" -ne "${expected}" ]; then result=FAIL; fi
  if [ "${result}" = ok ] && [ -n "${after}" ] && ! eval "${after}"; then result=FAIL; fi
  if [ "${result}" = ok ]; then echo "ok   ${name} (exit ${rc})"; else echo "FAIL ${name} (exit ${rc}, expected ${expected}; stderr: $(head -c 200 "${ERR}" | tr '\n' ' '))"; FAILED=$((FAILED + 1)); fi
  [ -z "${TSV}" ] || printf '%s\t%s\t%s\t%s\n' "${name}" "${expected}" "${rc}" "${result}" >>"${TSV}"
}

CACHE="${W}/cache"
export STUB_LOG="${W}/stub.log"
: >"${STUB_LOG}"

case_run "a bundle with the pinned checksum and version is cached and its path printed" 0 \
  "[ \"\$(cat \"\${OUT}\")\" = \"${CACHE}/gateway-api-${VERSION}-standard-install.yaml\" ] && [ \"\$(sha256sum \"\$(cat \"\${OUT}\")\" | cut -d' ' -f1)\" = '${SHA}' ]" \
  "${SCRIPT}" --versions "${W}/good.env" --cache "${CACHE}"
case_run "a second run uses the cache (the source is gone: no download)" 0 "grep -q cached \"\${ERR}\"" \
  bash -c "mv '${W}/srv/bundle.yaml' '${W}/srv/bundle.moved' && '${SCRIPT}' --versions '${W}/good.env' --cache '${CACHE}'; rc=\$?; mv '${W}/srv/bundle.moved' '${W}/srv/bundle.yaml'; exit \$rc"
case_run "a cached file that no longer matches the checksum is replaced by a fresh download" 0 "[ \"\$(sha256sum \"\$(cat \"\${OUT}\")\" | cut -d' ' -f1)\" = '${SHA}' ]" \
  bash -c "echo tampered >> '${CACHE}/gateway-api-${VERSION}-standard-install.yaml' && '${SCRIPT}' --versions '${W}/good.env' --cache '${CACHE}'"
case_run "a download whose SHA-256 differs from the pin is refused and removed" 1 \
  "grep -q 'SHA-256' \"\${ERR}\" && [ -z \"\$(ls -A '${W}/cache2' 2>/dev/null)\" ]" \
  "${SCRIPT}" --versions "${W}/badsha.env" --cache "${W}/cache2"
case_run "a bundle of another version than the pin is refused and removed (checksum right, annotation wrong)" 1 \
  "grep -q 'bundle-version' \"\${ERR}\" && [ -z \"\$(ls -A '${W}/cache3' 2>/dev/null)\" ]" \
  "${SCRIPT}" --versions "${W}/badversion.env" --cache "${W}/cache3"
case_run "a download that fails is an error, not a silent skip" 1 "[ -z \"\$(ls -A '${W}/cache4' 2>/dev/null)\" ]" \
  "${SCRIPT}" --versions "${W}/missing-file.env" --cache "${W}/cache4"
case_run "a versions file without the pins is a usage error" 2 "grep -q GATEWAY_CRDS \"\${ERR}\"" "${SCRIPT}" --versions "${W}/novars.env" --cache "${W}/cache5"
case_run "an unknown option is a usage error" 2 "" "${SCRIPT}" --nonsense
case_run "--apply with a kubeconfig that does not exist is refused before any cluster call" 2 "! grep -q ' apply ' '${STUB_LOG}'" \
  env PATH="${W}/bin:${PATH}" STUB_SERVER=https://127.0.0.1:6443 "${SCRIPT}" --versions "${W}/good.env" --cache "${CACHE}" --apply "${W}/missing.kubeconfig"
case_run "--apply to an API server that is not loopback is refused before the apply (principle IX)" 2 "grep -q 'not loopback' \"\${ERR}\" && ! grep -q ' apply ' '${STUB_LOG}'" \
  env PATH="${W}/bin:${PATH}" STUB_SERVER=https://10.1.2.3:6443 "${SCRIPT}" --versions "${W}/good.env" --cache "${CACHE}" --apply "${W}/kubeconfig"
: >"${STUB_LOG}"
case_run "--apply to a loopback cluster applies server-side with an explicit kubeconfig and waits for Established" 0 \
  "grep -q -- '--kubeconfig ${W}/kubeconfig apply --server-side' '${STUB_LOG}' && grep -q 'wait --for=condition=Established' '${STUB_LOG}' && grep -q 'gateways.gateway.networking.k8s.io' '${STUB_LOG}' && ! grep -q 'use-context' '${STUB_LOG}'" \
  env PATH="${W}/bin:${PATH}" STUB_SERVER=https://127.0.0.1:6443 "${SCRIPT}" --versions "${W}/good.env" --cache "${CACHE}" --apply "${W}/kubeconfig"
case_run "--apply fails (exit 1) when the CRDs do not become Established" 1 "" \
  env PATH="${W}/bin:${PATH}" STUB_SERVER=https://127.0.0.1:6443 STUB_WAIT_RC=1 "${SCRIPT}" --versions "${W}/good.env" --cache "${CACHE}" --apply "${W}/kubeconfig"

echo "== ${CASES} cases, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
