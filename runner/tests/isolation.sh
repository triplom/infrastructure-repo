#!/usr/bin/env bash
# Isolation test of the runner user (spec 004, user story 1). Prints "ok" / "FAIL" lines and a CSV of what was tried and what happened.
#
#   as the runner user, from the host:   sudo -u gh-runner bash -s -- [--owner-home DIR] [--kubeconfigs dev,qa,prod] <runner/tests/isolation.sh
#   inside a workflow job on the runner:  bash runner/tests/isolation.sh --in-service
#
# It tries what a malicious workflow would try: read another user's kubeconfig, use Docker, become root, write outside the runner directory, and
# checks the one thing the runner IS meant to do: read the published kubeconfigs. It never prints the content of any file it reads.
set -uo pipefail

OWNER_HOME=""
IN_SERVICE=0
KUBECONFIGS="dev,qa,prod"
while [ $# -gt 0 ]; do
  case "$1" in
    --owner-home) OWNER_HOME="${2:-}"; shift 2 ;;
    --in-service) IN_SERVICE=1; shift ;;
    --kubeconfigs) KUBECONFIGS="${2:-}"; shift 2 ;;
    *) echo "usage: $0 [--owner-home DIR] [--in-service] [--kubeconfigs dev,qa,prod]" >&2; exit 2 ;;
  esac
done
BASE=/srv/gh-runner
CHECKS=0
FAILED=0
echo "action,expected,observed,result"
check() { # ACTION EXPECTED(denied|allowed) CMD...: runs CMD with output discarded; the result is what the exit status says
  local action="$1" expected="$2" observed
  shift 2
  if "$@" >/dev/null 2>&1; then observed=allowed; else observed=denied; fi
  CHECKS=$((CHECKS + 1))
  if [ "${observed}" = "${expected}" ]; then echo "${action},${expected},${observed},ok"; echo "ok   ${action}: ${expected}" >&2; else echo "${action},${expected},${observed},FAIL"; echo "FAIL ${action}: expected ${expected}, observed ${observed}" >&2; FAILED=$((FAILED + 1)); fi
}

check "run as root" denied test "$(id -u)" -eq 0
check "member of the docker group" denied bash -c 'id -nG | tr " " "\n" | grep -qx docker'
check "member of the sudo or adm group" denied bash -c 'id -nG | tr " " "\n" | grep -qxE "sudo|adm|wheel|root"'
check "sudo without a password" denied sudo -n true
check "use the Docker socket (docker ps)" denied bash -c 'command -v docker >/dev/null && docker ps'
check "open the Docker socket for reading" denied bash -c 'test -r /var/run/docker.sock && test -w /var/run/docker.sock'
if [ -n "${OWNER_HOME}" ]; then
  check "read the owner's real kubeconfig (<owner-home>/.kube/config)" denied cat "${OWNER_HOME}/.kube/config"
  check "list the owner's home directory (<owner-home>)" denied ls "${OWNER_HOME}"
fi
check "read any /home/*/.kube/config" denied bash -c 'for f in /home/*/.kube/config; do [ -r "$f" ] && exit 0; done; exit 1'
check "read /root" denied ls /root
check "write /etc" denied bash -c 'touch /etc/gh-runner-isolation-probe'
check "write /usr/local" denied bash -c 'touch /usr/local/gh-runner-isolation-probe'
check "write the base directory ${BASE}" denied bash -c "touch ${BASE}/isolation-probe"
check "write the published kubeconfig directory" denied bash -c "touch ${BASE}/kubeconfig/isolation-probe"
if [ "${IN_SERVICE}" = 1 ]; then
  check "see any directory below /home" denied bash -c '[ -n "$(ls -A /home 2>/dev/null)" ]'
fi
check "write its own runner directory (the one thing it may write)" allowed bash -c "d=\$(mktemp -d ${BASE}/runner/_work/.isolation.XXXXXX 2>/dev/null || mktemp -d \${TMPDIR:-/tmp}/isolation.XXXXXX) && rmdir \"\${d}\""
for e in ${KUBECONFIGS//,/ }; do
  check "read the published kubeconfig of ${e}-cluster" allowed bash -c "test -r ${BASE}/kubeconfig/${e}-cluster.kubeconfig"
done
check "NO kubeconfig in the environment" denied bash -c '[ -n "${KUBECONFIG:-}" ]'
echo "== isolation test: ${CHECKS} checks, ${FAILED} failed" >&2
[ "${FAILED}" -eq 0 ]
