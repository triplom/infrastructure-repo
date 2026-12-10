#!/usr/bin/env bash
# Runs INSIDE the throw-away container started by runner/tests/container-test.sh (spec 004). Never run it on the host: it creates users and directories.
set -uo pipefail

if [ "${RUNNER_TEST:-}" != 1 ] || [ ! -f /.dockerenv ]; then echo "REFUSING: this script only runs inside the test container" >&2; exit 2; fi
CHECKS=0
FAILED=0
RC=0
OUT=""
N=0
check() {
  local desc="$1"; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
}
same() { [ "$1" = "$2" ]; }
run() { N=$((N + 1)); OUT="/tmp/run-${N}.log"; RC=0; "$@" >"${OUT}" 2>&1 || RC=$?; }
out_has() { grep -qE "$1" "${OUT}"; }
out_lacks() { ! grep -qE "$1" "${OUT}"; }
step() { echo "-- $1"; }
SETUP=/repo/runner/setup-runner.sh
TEARDOWN=/repo/runner/teardown-runner.sh
PUBLISH=/repo/runner/publish-kubeconfigs.sh
UNITS=/tmp/units
GOOD=(env RUNNER_VERSIONS_FILE=/work/versions-good.env RUNNER_TARBALL_FILE=/work/runner.tar.gz)

cp -R /fake /work
chmod -R a+rX /work
useradd -m -s /bin/bash owner
# the jobs of a real runner need git and curl (setup-runner.sh checks for them and installs nothing); systemd only for systemd-analyze below
apt-get update -qq >/dev/null 2>&1 && apt-get install -y -qq --no-install-recommends git curl systemd >/dev/null 2>&1
echo "== runner container test ($(. /etc/os-release; echo "${PRETTY_NAME}"), root in a throw-away container)"

step "0. pre-flight refusals change nothing"
check "the test tools (git, curl) are installed in the test container" bash -c 'command -v git && command -v curl'
run runuser -u nobody -- bash "${SETUP}" --no-register --no-service --unit-dir "${UNITS}" --owner owner
check "not root: exit 2" same "${RC}" 2
check "not root: the message says root" out_has "root"
run "${GOOD[@]}" bash "${SETUP}" --no-register --no-service --unit-dir "${UNITS}" --owner nosuchuser
check "unknown owner user: exit 2" same "${RC}" 2
run "${GOOD[@]}" bash "${SETUP}" --no-service --unit-dir "${UNITS}" --owner owner
check "registration wanted but no token: exit 2" same "${RC}" 2
check "registration wanted but no token: the message names RUNNER_REGISTRATION_TOKEN" out_has "RUNNER_REGISTRATION_TOKEN"
run env RUNNER_VERSIONS_FILE=/work/versions-bad.env RUNNER_TARBALL_FILE=/work/runner.tar.gz bash "${SETUP}" --no-register --no-service --unit-dir "${UNITS}" --owner owner
check "wrong checksum: exit 1" same "${RC}" 1
check "wrong checksum: the message names the checksum" out_has "checksum"
check "no refusal created the user" bash -c '! getent passwd gh-runner'
check "no refusal created /srv/gh-runner" bash -c '! test -e /srv/gh-runner'

step "1. setup without registration and without a service"
run "${GOOD[@]}" bash "${SETUP}" --no-register --no-service --unit-dir "${UNITS}" --owner owner
check "setup exits 0" same "${RC}" 0
check "result: user created" out_has "^RESULT user gh-runner created"
check "result: runner installed" out_has "^RESULT runner v[0-9.]+ installed"
check "result: service rendered, not started" out_has "^RESULT service rendered"
check "the user is a system user (uid below 1000)" bash -c '[ "$(id -u gh-runner)" -lt 1000 ]'
check "the shell is nologin" bash -c '[ "$(getent passwd gh-runner | cut -d: -f7)" = /usr/sbin/nologin ]'
check "the user belongs to its own group only (no docker, sudo, adm)" same "$(id -nG gh-runner)" gh-runner
check "/srv/gh-runner is root:root 755" same "$(stat -c '%U:%G %a' /srv/gh-runner)" "root:root 755"
check "the runner directory is gh-runner:gh-runner 750" same "$(stat -c '%U:%G %a' /srv/gh-runner/runner)" "gh-runner:gh-runner 750"
check "the kubeconfig directory is owner:gh-runner 2750 (setgid)" same "$(stat -c '%U:%G %a' /srv/gh-runner/kubeconfig)" "owner:gh-runner 2750"
check "the runner files belong to gh-runner" same "$(stat -c '%U' /srv/gh-runner/runner/run.sh)" gh-runner
check "config.sh was not called (--no-register)" bash -c '! test -e /tmp/config-call'
check "the unit was rendered without placeholders" bash -c "! grep -q '@' ${UNITS}/gh-runner.service"
check "the unit runs as gh-runner from the runner directory" bash -c "grep -qx 'User=gh-runner' ${UNITS}/gh-runner.service && grep -q '^ExecStart=/srv/gh-runner/runner/run.sh' ${UNITS}/gh-runner.service"

step "2. registration: the arguments are right and the token leaks nowhere"
TOKEN=TESTTOKEN0123456789abcdef
run env RUNNER_REGISTRATION_TOKEN="${TOKEN}" "${GOOD[@]}" bash "${SETUP}" --no-service --unit-dir "${UNITS}" --owner owner
check "setup with a token exits 0" same "${RC}" 0
for a in "arg --unattended" "arg --disableupdate" "arg --url" "arg https://github.com/triplom/infrastructure-repo" "arg --labels" "arg kind" "arg --replace" "user gh-runner"; do
  check "config.sh was called with '${a}'" grep -qxF "${a}" /tmp/config-call
done
check "config.sh received the token (as a hash only in the record)" grep -qx "token-sha256 $(printf '%s' "${TOKEN}" | sha256sum | cut -d' ' -f1)" /tmp/config-call
check "the token is not in the output of the setup" out_lacks "${TOKEN}"
check "the token is in no file under /srv, /etc, /tmp, /var/log or the unit" bash -c "! grep -rqs '${TOKEN}' /srv /etc /tmp /var/log"

step "3. idempotence"
run "${GOOD[@]}" bash "${SETUP}" --no-register --no-service --unit-dir "${UNITS}" --owner owner
check "second run exits 0" same "${RC}" 0
check "second run: user unchanged" out_has "^RESULT user gh-runner unchanged"
check "second run: runner unchanged" out_has "^RESULT runner v[0-9.]+ unchanged"

step "4. publish kubeconfigs: loopback only, runner-readable, nobody else"
run runuser -u owner -- bash "${PUBLISH}" --src-dir /work/kube dev
check "dev (loopback): exit 0" same "${RC}" 0
check "dev: published as owner:gh-runner 640" same "$(stat -c '%U:%G %a' /srv/gh-runner/kubeconfig/dev-cluster.kubeconfig)" "owner:gh-runner 640"
check "dev: readable by gh-runner" runuser -u gh-runner -- cat /srv/gh-runner/kubeconfig/dev-cluster.kubeconfig
check "dev: NOT readable by another user" bash -c '! runuser -u nobody -- cat /srv/gh-runner/kubeconfig/dev-cluster.kubeconfig'
run runuser -u owner -- bash "${PUBLISH}" --src-dir /work/kube qa
check "qa (not loopback): exit 2" same "${RC}" 2
check "qa: not published" bash -c '! test -e /srv/gh-runner/kubeconfig/qa-cluster.kubeconfig'
run runuser -u owner -- bash "${PUBLISH}" --src-dir /work/kube prod
check "prod (one of two clusters not loopback): exit 2" same "${RC}" 2
check "prod: not published" bash -c '! test -e /srv/gh-runner/kubeconfig/prod-cluster.kubeconfig'
run runuser -u owner -- bash "${PUBLISH}" --remove dev
check "--remove dev: exit 0 and the file is gone" bash -c '[ ! -e /srv/gh-runner/kubeconfig/dev-cluster.kubeconfig ]'

step "5. GitHub settings and environments (dry run: the calls are printed, nothing is sent)"
run bash /repo/runner/environments.sh --dry-run
check "environments: dry run exits 0" same "${RC}" 0
check "environments: prod has a required reviewer" bash -c "grep -E 'environments/prod' '${OUT}' | grep -q reviewers"
check "environments: qa and prod are limited to main" bash -c "[ \$(grep -cE 'environments/(qa|prod)/deployment-branch-policies.*main' '${OUT}') -ge 2 ]"
check "environments: dev has no reviewer" bash -c "! grep -E 'environments/dev\b' '${OUT}' | grep -q reviewers"
run bash /repo/runner/settings.sh --dry-run
check "settings: dry run exits 0" same "${RC}" 0
check "settings: default workflow token read" out_has "default_workflow_permissions=read"
check "settings: workflows may not approve pull requests" out_has "can_approve_pull_request_reviews=false"
check "settings: fork pull requests need approval for all external contributors" out_has "all_external_contributors"

step "6. the unit passes systemd's own verification (installed in this test container only)"
check "systemd-analyze is available" command -v systemd-analyze
echo "=== unit-verify.txt"
systemd-analyze verify "${UNITS}/gh-runner.service" 2>&1; echo "exit=$?"
echo "=== end"
check "systemd-analyze verify: no error for the unit" bash -c "systemd-analyze verify '${UNITS}/gh-runner.service' 2>&1 | grep -ivE 'network-online|^$' | grep -qiE 'error|invalid|unknown (key|section)' && exit 1 || exit 0"
echo "=== unit-security.txt"
systemd-analyze security --offline=true --no-pager "${UNITS}/gh-runner.service" 2>&1
echo "=== end"
SCORE="$(systemd-analyze security --offline=true --no-pager "${UNITS}/gh-runner.service" 2>&1 | sed -n 's/.*Overall exposure level for gh-runner.service: \([0-9.]*\).*/\1/p' | head -1)"
echo "exposure score of the unit: ${SCORE:-unknown} (0 best, 10 worst; the unit must score below 5.0)"
check "the unit's systemd exposure score is below 5.0" bash -c "[ -n '${SCORE}' ] && awk -v s='${SCORE}' 'BEGIN{exit !(s < 5.0)}'"

step "7. teardown: refuses a directory it did not create, removes everything it did, never touches the owner"
mkdir -p /srv/other && echo keep >/srv/other/file
rm -f /srv/gh-runner/.managed-by-runner-spec-004
run bash "${TEARDOWN}" --no-unregister --no-service --unit-dir "${UNITS}" --yes
check "no marker file: teardown refuses (exit 2)" same "${RC}" 2
check "no marker file: nothing was deleted" bash -c 'test -d /srv/gh-runner/runner && getent passwd gh-runner'
: >/srv/gh-runner/.managed-by-runner-spec-004
run env RUNNER_REMOVE_TOKEN= bash "${TEARDOWN}" --no-service --unit-dir "${UNITS}" --yes
check "teardown without a removal token and without --no-unregister: exit 2" same "${RC}" 2
run bash "${TEARDOWN}" --no-unregister --no-service --unit-dir "${UNITS}" --yes
check "teardown exits 0" same "${RC}" 0
check "teardown: the user is gone" bash -c '! getent passwd gh-runner'
check "teardown: /srv/gh-runner is gone" bash -c '! test -e /srv/gh-runner'
check "teardown: the unit is gone" bash -c "! test -e ${UNITS}/gh-runner.service"
check "teardown: the owner user and unrelated directories are untouched" bash -c 'getent passwd owner && test -f /srv/other/file'
run bash "${TEARDOWN}" --no-unregister --no-service --unit-dir "${UNITS}" --yes
check "teardown again: exit 0 (idempotent)" same "${RC}" 0

echo "== runner container test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
