#!/usr/bin/env bash
# Tests of scripts/platform/grafana-admin-secret.sh (spec 007): the Grafana admin Secret is created once, its password is generated in the process and reaches the cluster
# through standard input only (never an argument, a file or the output), has no trailing newline, an existing Secret is left as it is. A fake kubectl: no cluster.
#
#   scripts/platform/tests/secret_test.sh [--tsv FILE]    run the cases; with --tsv write one row per case (case, expected exit, actual exit, result)
#   scripts/platform/tests/secret_test.sh --self-test     prove that every case can fail: deliberate defects of the script must each make the run fail
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
SCRIPT="${SECRET_SCRIPT:-${REPO}/scripts/platform/grafana-admin-secret.sh}"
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
  ORIG="${REPO}/scripts/platform/grafana-admin-secret.sh"
  DESCS=("the password is an argument" "the password keeps a trailing newline" "an existing Secret is replaced" "a non-loopback API server is accepted" "the password is printed" "the password is too short")
  EXPRS=('s/--from-file=admin-password=\/dev\/stdin/--from-literal=admin-password=x/'
         's/printf .%s. "${PW}"/printf "%s\\n" "${PW}"/'
         's/^if kubectl --kubeconfig "${KUBECONFIG_FILE}" -n "${NAMESPACE}" get secret "${NAME}" >\/dev\/null 2>&1; then/if false; then/'
         's/\*) die 2 "the API server .*$/*) ;;/'
         's/^PW="\$(.*$/&; echo "password ${PW}"/'
         's/cut -c1-24/cut -c1-6/')
  n=0
  bad=0
  for idx in "${!DESCS[@]}"; do
    desc="${DESCS[idx]}"
    expr="${EXPRS[idx]}"
    n=$((n + 1))
    sed "${expr}" "${ORIG}" >"${M}/mut.sh"
    chmod +x "${M}/mut.sh"
    if cmp -s "${ORIG}" "${M}/mut.sh"; then echo "FAIL self-test: the defect '${desc}' did not change the script (stale expression)"; bad=$((bad + 1)); continue; fi
    if SECRET_SCRIPT="${M}/mut.sh" bash "${BASH_SOURCE[0]}" >"${M}/out.txt" 2>&1; then
      echo "FAIL self-test: the defect '${desc}' was NOT caught"
      bad=$((bad + 1))
    else
      echo "ok   self-test: caught: ${desc}"
    fi
  done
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

mkdir -p "${W}/bin"
cat >"${W}/bin/kubectl" <<'STUB'
#!/usr/bin/env bash
echo "kubectl $*" >>"${STUB_DIR}/calls.log"
args=" $* "
case "${args}" in
  *" config view "*) if [[ "${args}" == *server* ]]; then printf '%s' "${STUB_SERVER}"; else printf 'kind-dev-cluster'; fi ;;
  *" get secret "*) [ "${STUB_SECRET:-absent}" = exists ] || { echo 'Error from server (NotFound): secrets "grafana-admin" not found' >&2; exit 1; } ;;
  *" get namespace "*) [ "${STUB_NAMESPACE:-absent}" = exists ] || { echo 'Error from server (NotFound): namespaces "monitoring" not found' >&2; exit 1; } ;;
  *" create namespace "*) echo "namespace/monitoring created" ;;
  *" create secret "*)
    [ -z "${STUB_FAIL_CREATE:-}" ] || { echo "Error from server: forced failure" >&2; exit 1; }
    cat >"${STUB_DIR}/stdin-secret"; echo "secret/grafana-admin created" ;;
  *) echo "stub kubectl: unexpected call: $*" >&2; exit 99 ;;
esac
STUB
chmod +x "${W}/bin/kubectl"
: >"${W}/kubeconfig"

# case_run NAME EXPECTED_RC AFTER_CHECK -- command...
case_run() {
  local name="$1" expected="$2" after="$3" rc=0 result=ok
  shift 3
  CASES=$((CASES + 1))
  OUT="${W}/out.${CASES}"
  ERR="${W}/err.${CASES}"
  rm -rf "${W}/state"
  mkdir -p "${W}/state"
  : >"${W}/state/calls.log"
  "$@" >"${OUT}" 2>"${ERR}" || rc=$?
  if [ "${rc}" -ne "${expected}" ]; then result=FAIL; fi
  if [ "${result}" = ok ] && [ -n "${after}" ] && ! eval "${after}"; then result=FAIL; fi
  if [ "${result}" = ok ]; then echo "ok   ${name} (exit ${rc})"; else echo "FAIL ${name} (exit ${rc}, expected ${expected}; stderr: $(head -c 200 "${ERR}" | tr '\n' ' '))"; FAILED=$((FAILED + 1)); fi
  [ -z "${TSV}" ] || printf '%s\t%s\t%s\t%s\n' "${name}" "${expected}" "${rc}" "${result}" >>"${TSV}"
}
RUN() { env PATH="${W}/bin:${PATH}" STUB_DIR="${W}/state" STUB_SERVER="${STUB_SERVER_VALUE:-https://127.0.0.1:6443}" "$@"; }
SECRET_FILE="${W}/state/stdin-secret"
CALLS="${W}/state/calls.log"

case_run "the Secret is created once: from standard input, 24 alphanumeric characters, no trailing newline" 0 \
  "grep -q 'create secret generic grafana-admin' '${CALLS}' && grep -q -- '--from-file=admin-password=/dev/stdin' '${CALLS}' && grep -q -- '--from-literal=admin-user=admin' '${CALLS}' && [ \"\$(wc -c <'${SECRET_FILE}')\" = 24 ] && grep -qE '^[A-Za-z0-9]{24}\$' '${SECRET_FILE}'" \
  RUN "${SCRIPT}" --kubeconfig "${W}/kubeconfig"
case_run "the password is in no argument of any call, not in the output, not in a file of the working directory" 0 \
  "PW=\"\$(cat '${SECRET_FILE}')\"; ! grep -qF -- \"\${PW}\" '${CALLS}' && ! grep -qF -- \"\${PW}\" \"\${OUT}\" \"\${ERR}\" && ! grep -rqF --exclude=stdin-secret -- \"\${PW}\" '${W}/state'" \
  RUN "${SCRIPT}" --kubeconfig "${W}/kubeconfig"
case_run "the namespace is created when it does not exist, and only then" 0 "grep -q 'create namespace monitoring' '${CALLS}'" RUN "${SCRIPT}" --kubeconfig "${W}/kubeconfig"
case_run "an existing namespace is not created again" 0 "! grep -q 'create namespace' '${CALLS}'" env STUB_NAMESPACE=exists bash -c "PATH='${W}/bin:${PATH}' STUB_DIR='${W}/state' STUB_SERVER=https://127.0.0.1:6443 '${SCRIPT}' --kubeconfig '${W}/kubeconfig'"
case_run "an existing Secret is left as it is: no create, no password" 0 "! grep -q 'create secret' '${CALLS}' && [ ! -e '${SECRET_FILE}' ] && grep -q 'exists' \"\${ERR}\"" env STUB_SECRET=exists bash -c "PATH='${W}/bin:${PATH}' STUB_DIR='${W}/state' STUB_SERVER=https://127.0.0.1:6443 '${SCRIPT}' --kubeconfig '${W}/kubeconfig'"
case_run "two creations give two different passwords" 0 "" bash -c "PATH='${W}/bin:${PATH}' STUB_DIR='${W}/state' STUB_SERVER=https://127.0.0.1:6443 '${SCRIPT}' --kubeconfig '${W}/kubeconfig' && cp '${SECRET_FILE}' '${W}/first' && rm '${SECRET_FILE}' && PATH='${W}/bin:${PATH}' STUB_DIR='${W}/state' STUB_SERVER=https://127.0.0.1:6443 '${SCRIPT}' --kubeconfig '${W}/kubeconfig' && ! cmp -s '${W}/first' '${SECRET_FILE}'"
case_run "an API server that is not loopback is refused before any call that changes anything (principle IX)" 2 "grep -q 'not loopback' \"\${ERR}\" && ! grep -q 'create' '${CALLS}'" \
  env PATH="${W}/bin:${PATH}" STUB_DIR="${W}/state" STUB_SERVER=https://10.1.2.3:6443 "${SCRIPT}" --kubeconfig "${W}/kubeconfig"
case_run "a kubeconfig that does not exist is refused" 2 "! grep -q 'create' '${CALLS}'" RUN "${SCRIPT}" --kubeconfig "${W}/missing.kubeconfig"
case_run "a missing --kubeconfig is a usage error" 2 "" RUN "${SCRIPT}"
case_run "an unknown option is a usage error" 2 "" RUN "${SCRIPT}" --nonsense
case_run "a namespace or name that is not a DNS label is refused" 2 "! grep -q 'create' '${CALLS}'" RUN "${SCRIPT}" --kubeconfig "${W}/kubeconfig" --namespace "a;b"
case_run "a failing creation is an error (exit 1), not a silent success" 1 "" env STUB_FAIL_CREATE=1 bash -c "PATH='${W}/bin:${PATH}' STUB_DIR='${W}/state' STUB_SERVER=https://127.0.0.1:6443 '${SCRIPT}' --kubeconfig '${W}/kubeconfig'"

echo "== ${CASES} cases, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
