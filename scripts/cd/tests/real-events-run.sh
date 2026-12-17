#!/usr/bin/env bash
# The timing events of a REAL push run (spec 008, evidence E5): one source change of app1 pushed to `main`, the REAL deploy-apps workflow (build and verification on GitHub-hosted runners, the
# tag commit, the apply on the self-hosted runner) against a throw-away dev-cluster, and the events of that run collected, validated and tabulated; then the change is REVERTED (a second
# real run: the old image exists, nothing is built) so that `main` holds the sources and the dev tags it held before. Changes the public repository for the duration of the run (a source
# change, its revert, and the two tag commits of the pipeline's own bot) and the host (one cluster, its kubeconfig published to the runner); needs the owner's go-ahead.
#
#   scripts/cd/tests/real-events-run.sh --github --evidence DIR [--phase run]    # the whole run, cleanup included (about 25 minutes)
#   scripts/cd/tests/real-events-run.sh --github --evidence DIR --phase abort    # best effort: revert the change if it is still on main, remove the cluster, unpublish the kubeconfig
#
# The Environment dev has no required reviewer (spec 004): the job needs nobody's approval and this script never approves anything.
# Safety (principle IX): explicit kubeconfig files in a temporary directory, ~/.kube/config asserted unchanged, loopback clusters only, main restored by a revert (git revert), never a force push.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo"
URL="https://github.com/${GITHUB_REPO}.git"
PUBLISHED="/srv/gh-runner/kubeconfig"
STATE="${REPO}/.tools/real-events-state.env"
WORKROOT="${REPO}/.tools/real-events"
WF="deploy-apps.yaml"
APPLY_JOB="Apply to dev"
EV="${REPO}/scripts/events/events.py"
PUSHEV="${REPO}/scripts/events/push_events.py"
SCENARIO="incremental-change"

PHASE="run" EVID="" GITHUB=0
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --phase) PHASE="${2:-}"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; EVID="$2"; shift 2 ;;
    *) echo "usage: $0 --github --evidence DIR [--phase run|abort]" >&2; exit 2 ;;
  esac
done
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test commits to ${GITHUB_REPO}, runs its deploy-apps workflow and uses the self-hosted runner (the owner's go-ahead is needed)" >&2; exit 2; }
case "${PHASE}" in run | abort) ;; *) echo "usage: --phase run|abort" >&2; exit 2 ;; esac
[ -n "${EVID}" ] || { echo "usage: --evidence DIR is required" >&2; exit 2; }
mkdir -p "${EVID}"
EVID="$(cd "${EVID}" && pwd)"
DATA="${EVID}"

if [ -z "${REAL_RUNS_CHILD:-}" ]; then
  if [ "${PHASE}" = run ]; then
    if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
    python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${DATA}/env-manifest.json"
    rm -rf "${DATA}"/{real.log,checks.tsv,events.jsonl,intervals.csv,clock.csv,validate.txt,state.csv,host.csv,pods.csv,settings-before.json,settings-after.json,tables.md,SHA256SUMS,ci}
    rm -f "${DATA}"/screenshots/real-*.png
    mkdir -p "${DATA}/ci"
  fi
  case "${PHASE}" in run) log="${DATA}/real.log" ;; *) log="${DATA}/real-abort.log" ;; esac
  rc=0
  set +e
  REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase "${PHASE}" 2>&1 | sed -u -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" | tee "${log}"
  rc="${PIPESTATUS[0]}"
  set -e
  if [ "${PHASE}" = run ] && [ "${rc}" -eq 0 ]; then
    python3 "${HERE}/events_tables.py" "${DATA}"
    if python3 -c 'import PIL' 2>/dev/null; then
      mkdir -p "${DATA}/screenshots"
      python3 "${REPO}/scripts/evidence/term_shot.py" "${DATA}/real.log" "${DATA}/screenshots/real" --title "scripts/cd/tests/real-events-run.sh (${REPO##*/})"
    fi
    (cd "${DATA}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  fi
  exit "${rc}"
fi

for t in gh git python3 jq kind kubectl kustomize; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found" >&2; exit 2; }; done
GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
export GH_TOKEN
gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work" >&2; exit 2; }
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'
ghr() { local _; for _ in 1 2 3 4; do if gh "$@"; then return 0; fi; sleep 5; done; return 1; }
export -f ghr

CHECKS=0
FAILED=0
STEP=""
step() { STEP="$1"; echo "-- $1"; }
check() {
  local desc="$1" result=ok; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else result=FAIL; echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
  printf '%s\t%s\t%s\n' "${STEP}" "${desc}" "${result}" >>"${DATA}/checks.tsv"
}
same() { [ "$1" = "$2" ]; }
real_sha() { local f; f="$(getent passwd "$(id -un)" | cut -d: -f6)/.kube/config"; if [ -f "${f}" ]; then sha256sum "${f}" | cut -d' ' -f1; else echo absent; fi; }
KUBECONFIG_DEV="${WORKROOT}/kube/dev-cluster.kubeconfig"
kk() { kubectl --kubeconfig "${KUBECONFIG_DEV}" "$@"; }
CLONE="${WORKROOT}/clone"
gitc() { git -C "${CLONE}" -c user.name=real-events-run -c user.email=real-events-run@users.noreply.github.com -c commit.gpgsign=false "$@"; }
overlay_tag() { git -C "${CLONE}" fetch -q origin main && git -C "${CLONE}" show "origin/main:apps/$1/overlays/dev/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1; }
dep_tag() { kk -n "$1-dev" get deployment "$1" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
pod_uids() { kk -n "$1-dev" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' | sort | paste -sd, -; }
clock_agrees() { # the samples of the Date header of GitHub have a common interval: the host's clock has no step and no drift while they are taken
  local f rc=0
  f="$(mktemp)"
  python3 "${EV}" clock-offset --file "${f}" --run-id preflight --scenario "${SCENARIO}" --treatment push >/dev/null 2>&1 || rc=$?
  rm -f "${f}"
  return "${rc}"
}
host_quiet() { [ "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" -ge 4000 ] && [ "$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)" -lt 4 ]; }
host_row() { printf '%s,%s,%s,%s\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" "$(cut -d' ' -f1 /proc/loadavg)" >>"${DATA}/host.csv"; }
settings() { ghr api "repos/${GITHUB_REPO}/environments" --jq '[.environments[] | {name, reviewers: ([.protection_rules[]? | select(.type=="required_reviewers")] | length), branch_policy: (.deployment_branch_policy // null)}] | sort_by(.name)'; }
find_push_run() { # SHA: the run of deploy-apps that the push of the commit started; sets RUN_ID
  RUN_ID=""
  for _ in $(seq 1 60); do
    RUN_ID="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WF}" --event push --commit "$1" --limit 5 --json databaseId --jq '.[0].databaseId // empty')"
    [ -z "${RUN_ID}" ] || break
    sleep 5
  done
  [ -n "${RUN_ID}" ]
}
wait_run() { # RUN_ID: until it completes (at most 45 minutes); sets CONCLUSION
  if ! timeout 2700 gh run watch "$1" --repo "${GITHUB_REPO}" --interval 10 >/dev/null 2>&1; then echo "note: gh run watch ended with an error; the conclusion is read below"; fi
  CONCLUSION="$(ghr run view "$1" --repo "${GITHUB_REPO}" --json conclusion --jq .conclusion)"
}
collect() { # LABEL [--images]: the run RUN_ID as CI evidence with the log of the apply job
  "${REPO}/scripts/evidence/collect-ci-run.sh" "${GITHUB_REPO}" "${RUN_ID}" "$1" "${DATA}/ci" --log "${APPLY_JOB}" "${@:2}" >/dev/null
  sed -i -E "s#(Runner name: ')[^']*(')#\\1<redacted>\\2#" "${DATA}/ci/$1/job.log"
}
on_runner() { [ "$(ghr api "repos/${GITHUB_REPO}/actions/runs/$1/jobs" --jq ".jobs[] | select(.name == \"${APPLY_JOB}\") | .labels | index(\"self-hosted\") != null")" = true ]; }
cleanup_cluster() {
  if [ -d "${PUBLISHED}" ]; then bash "${REPO}/runner/publish-kubeconfigs.sh" --remove dev >/dev/null 2>&1 || echo "WARNING: could not unpublish the kubeconfig of dev (runner/publish-kubeconfigs.sh --remove dev)" >&2; fi
  bash "${REPO}/kind/teardown-kind.sh" dev >/dev/null 2>&1 || echo "WARNING: could not remove dev-cluster" >&2
  rm -rf "${WORKROOT}/kube"
}
revert_change() { # the change commit CHANGE_SHA is reverted on top of origin/main (a revert commit, never a force push); sets REVERT_SHA
  local i
  gitc fetch -q origin main
  gitc checkout -q -B main origin/main
  gitc revert --no-edit "${CHANGE_SHA}" >/dev/null
  for i in 1 2 3; do
    if gitc push -q origin main; then break; fi
    gitc pull -q --rebase origin main
    [ "${i}" -lt 3 ] || { echo "ERROR: the revert could not be pushed" >&2; return 1; }
  done
  REVERT_SHA="$(gitc rev-parse HEAD)"
  printf 'REVERT_SHA=%q\n' "${REVERT_SHA}" >>"${STATE}"
}

if [ "${PHASE}" = abort ]; then
  if [ -f "${STATE}" ]; then
    # shellcheck source=/dev/null
    . "${STATE}"
    if [ -n "${CHANGE_SHA:-}" ] && [ -z "${REVERT_SHA:-}" ] && [ -d "${CLONE}/.git" ]; then
      echo "abort: the change ${CHANGE_SHA} is reverted so that main holds what it held before"
      if revert_change && find_push_run "${REVERT_SHA}"; then wait_run "${RUN_ID}"; echo "abort: the run of the revert ended: ${CONCLUSION}"; fi
    fi
  fi
  cleanup_cluster
  rm -f "${STATE}"
  echo "abort: the cluster and the published kubeconfig are removed"
  exit 0
fi

mkdir -p "${DATA}" "${WORKROOT}/kube"
printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'phase,time_utc,mem_available_mib,load1' >"${DATA}/host.csv"
KUBE_BEFORE="$(real_sha)"
RID="e2e-008-$(date -u +%Y%m%dT%H%M%SZ)"
EVF="${DATA}/events.jsonl"
ARGS=(--file "${EVF}" --run-id "${RID}" --scenario "${SCENARIO}")

step "0. pre-flight: the runner is online and idle, the Environment dev needs no approval, nothing of ours exists yet, the host is quiet, its clock is steady"
RUNNERS="$(ghr api "repos/${GITHUB_REPO}/actions/runners" --jq '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind") != null))] | length')"
check "a self-hosted runner with the label kind is online" same "${RUNNERS}" 1
check "the runner is idle" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/runners --jq '[.runners[] | select(.busy)] | length')\" = 0 ]"
settings >"${DATA}/settings-before.json"
check "the Environment dev exists and has no required reviewer (the job needs nobody's approval)" bash -c "jq -e 'map(select(.name==\"dev\"))[0].reviewers == 0' '${DATA}/settings-before.json'"
check "the workflow deploy-apps is active on main and none of its runs is in progress or queued" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/workflows --jq '[.workflows[] | select((.path | test(\"deploy-apps\")) and .state == \"active\")] | length')\" = 1 ] && [ \"\$(gh run list --repo ${GITHUB_REPO} --workflow ${WF} --limit 10 --json status --jq '[.[] | select(.status != \"completed\")] | length')\" = 0 ]"
check "no kubeconfig is published for the runner yet" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
check "no KIND cluster dev-cluster, qa-cluster or prod-cluster exists" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
check "this checkout is clean: the evidence comes from a committed tree" bash -c "[ -z \"\$(git -C '${REPO}' status --porcelain --untracked-files=no)\" ]"
check "the host is quiet (4 GB available, load below 4): one cluster with the applications needs about 2 GB" host_quiet
check "the host's clock agrees with GitHub's: the samples of the Date header have a common interval (a clock that steps or drifts makes every timing worthless)" clock_agrees
[ "${FAILED}" -eq 0 ] || { echo "pre-flight failed: nothing was changed" >&2; exit 1; }
host_row before

rm -rf "${CLONE}"
git clone -q "${URL}" "${CLONE}"
BASE_SHA="$(git -C "${CLONE}" rev-parse HEAD)"
printf 'BASE_SHA=%q\nKUBE_BEFORE=%q\nRID=%q\n' "${BASE_SHA}" "${KUBE_BEFORE}" "${RID}" >"${STATE}"
trap 'rc=$?; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: reverting the change, removing the cluster, unpublishing the kubeconfig" >&2; REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; fi; exit "${rc}"' EXIT
trap 'exit 1' INT TERM HUP PIPE

step "1. a throw-away dev-cluster (spec 002) with the Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD; the current release of main runs in it; its kubeconfig is published to the runner"
rc=0
(cd "${REPO}" && KIND_KUBECONFIG_DIR="${WORKROOT}/kube" kind/setup-kind.sh --timeout 420 dev) >"${WORKROOT}/setup-dev.log" 2>&1 || rc=$?
check "kind/setup-kind.sh creates the cluster (exit 0)" same "${rc}" 0
kk apply -f "${HERE}/fixtures/servicemonitor-crd.yaml" >/dev/null
bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "${KUBECONFIG_DEV}" >"${WORKROOT}/gateway-api-crds.log" 2>&1
rc=0
(cd "${CLONE}" && bash "${REPO}/scripts/cd/apply-env.sh" --env dev --all --kubeconfig "${KUBECONFIG_DEV}" --rollout-timeout 240 --verify-registry) >"${WORKROOT}/apply-baseline.log" 2>&1 || rc=$?
check "apply-env.sh applies the baseline (main as it is) to dev: exit 0" same "${rc}" 0
BASE_TAG="$(overlay_tag app1)"
check "dev runs the tag the overlay of main names: app1 ${BASE_TAG}" same "$(dep_tag app1)" "${BASE_TAG}"
rc=0
bash "${REPO}/runner/publish-kubeconfigs.sh" --src-dir "${WORKROOT}/kube" dev >"${WORKROOT}/publish.log" 2>&1 || rc=$?
check "runner/publish-kubeconfigs.sh publishes the kubeconfig (loopback only, mode 640)" bash -c "[ '${rc}' = 0 ] && [ \"\$(stat -c %a ${PUBLISHED}/dev-cluster.kubeconfig)\" = 640 ]"
UIDS_APP2="$(pod_uids app2)"
UIDS_PHP="$(pod_uids php-web-app)"
printf 'what,value\nbase_commit,%s\nbase_tag_app1,%s\nbase_tree_app1,%s\n' "${BASE_SHA}" "${BASE_TAG}" "$(git -C "${CLONE}" rev-parse HEAD:src/app1)" >"${DATA}/state.csv"
[ "${FAILED}" -eq 0 ] || exit 1

step "2. the clocks: GitHub's minus the host's, measured before the change"
rc=0
python3 "${EV}" clock-offset "${ARGS[@]}" --treatment push --raw "${DATA}/clock.csv" || rc=$?
check "events.py clock-offset: a non-empty interval from the samples of the Date header" same "${rc}" 0
[ "${FAILED}" -eq 0 ] || { echo "the clock cannot be compared with GitHub's: nothing is pushed" >&2; exit 1; }

step "3. the change: a source change of app1 is pushed to main; the harness records the time git push returns"
printf '\n# spec 008: the source change of the timing run %s (reverted by the same run)\n' "${RID}" >>"${CLONE}/src/app1/app.py"
gitc commit -q -am "test(008): a source change of app1 for the timing events of the push pipeline (the same run reverts it)"
gitc push -q origin main
TS_PUSH="$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)"
CHANGE_SHA="$(gitc rev-parse HEAD)"
printf 'CHANGE_SHA=%q\n' "${CHANGE_SHA}" >>"${STATE}"
python3 "${EV}" emit "${ARGS[@]}" --treatment push --event change_pushed --source harness --env dev --ts "${TS_PUSH}" --detail "{\"commit\":\"${CHANGE_SHA}\"}"
echo "pushed ${CHANGE_SHA}"

step "4. the real deploy-apps run: build and verification (hosted), the tag commit (hosted), the apply (self-hosted runner, Environment dev)"
check "the push started a run of deploy-apps" find_push_run "${CHANGE_SHA}"
CHANGE_RUN="${RUN_ID}"
wait_run "${CHANGE_RUN}"
collect run-change --images
host_row after-run
check "the run ended with the conclusion success" same "${CONCLUSION}" success
check "the apply job ran on the self-hosted runner" on_runner "${CHANGE_RUN}"
check "the build made a new image of app1 (state built, not an existing tag)" bash -c "jq -e 'map(select(.name==\"app1\"))[0].state == \"built\"' '${DATA}/ci/run-change/images.json'"

step "5. the events of the run: GitHub's records, the cluster, the clocks again; the sequence must be complete and ordered"
NEW_TAG="$(overlay_tag app1)"
check "main holds a new dev tag for app1 (${BASE_TAG} -> ${NEW_TAG}) written by the pipeline" bash -c "[ '${NEW_TAG}' != '${BASE_TAG}' ] && [ '${NEW_TAG}' = \"\$(jq -r 'map(select(.name==\"app1\"))[0].tag' '${DATA}/ci/run-change/images.json')\" ]"
rc=0
python3 "${PUSHEV}" github --repo "${GITHUB_REPO}" --commit "${CHANGE_SHA}" "${ARGS[@]}" --app app1 --workflow-run "${CHANGE_RUN}" || rc=$?
check "push_events.py reads build_started, image_pushed, manifest_committed, change_detected, apply_started and apply_finished from the run" same "${rc}" 0
rc=0
python3 "${EV}" cluster "${ARGS[@]}" --treatment push --kubeconfig "${KUBECONFIG_DEV}" --env dev --app app1 --expect-image "ghcr.io/triplom/app1:${NEW_TAG}" || rc=$?
check "events.py cluster: the rollout of app1 is complete, its pods run the new image (--expect-image), ready and all_ready are written" same "${rc}" 0
rc=0
python3 "${EV}" clock-offset "${ARGS[@]}" --treatment push --raw "${DATA}/clock.csv" || rc=$?
check "events.py clock-offset after the run: a non-empty interval" same "${rc}" 0
rc=0
(cd "${DATA}" && python3 "${EV}" validate events.jsonl --complete) >"${DATA}/validate.txt" 2>&1 || rc=$?
cat "${DATA}/validate.txt"
check "events.py validate --complete: every event of the chain, ordered (no event provably before its cause)" same "${rc}" 0
python3 "${EV}" intervals "${EVF}" >"${DATA}/intervals.csv"
check "the intervals are tabulated with their uncertainty (nine rows)" bash -c "[ \"\$(wc -l < '${DATA}/intervals.csv')\" = 10 ]"
check "the applications that did not change were not restarted (the pods of app2 and php-web-app are the same)" bash -c "[ '$(pod_uids app2)' = '${UIDS_APP2}' ] && [ '$(pod_uids php-web-app)' = '${UIDS_PHP}' ]"
printf 'changed_commit,%s\nnew_tag_app1,%s\n' "${CHANGE_SHA}" "${NEW_TAG}" >>"${DATA}/state.csv"
[ "${FAILED}" -eq 0 ] || exit 1

step "6. the change is reverted (git revert): the second real run goes back to the old image, which exists, so nothing is built"
revert_change
printf 'revert_commit,%s\n' "${REVERT_SHA}" >>"${DATA}/state.csv"
check "the revert started a run of deploy-apps" find_push_run "${REVERT_SHA}"
REVERT_RUN="${RUN_ID}"
wait_run "${REVERT_RUN}"
collect run-revert --images
check "the run of the revert ended with the conclusion success" same "${CONCLUSION}" success
check "the run of the revert built nothing: the image of app1 is reused (state reused)" bash -c "jq -e 'map(select(.name==\"app1\"))[0].state == \"reused\"' '${DATA}/ci/run-revert/images.json'"
check "main holds the sources of the baseline again (git diff of src/ is empty)" bash -c "git -C '${CLONE}' fetch -q origin main && git -C '${CLONE}' diff --quiet '${BASE_SHA}' origin/main -- src"
check "main names the baseline dev tag of app1 again (${BASE_TAG})" same "$(overlay_tag app1)" "${BASE_TAG}"
check "dev runs the baseline image of app1 again" same "$(dep_tag app1)" "${BASE_TAG}"
check "main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit" same "$(git -C "${CLONE}" rev-list --count "${BASE_SHA}..origin/main")" 4
printf 'final_tag_app1,%s\n' "$(overlay_tag app1)" >>"${DATA}/state.csv"
host_row after-revert

step "7. everything the run created on the host is removed; the settings are unchanged"
cleanup_cluster
settings >"${DATA}/settings-after.json"
check "the kubeconfig is no longer published" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
check "no KIND cluster dev-cluster is left" bash -c "! kind get clusters 2>/dev/null | grep -q '^dev-cluster\$'"
check "the Environments are exactly as before the run" cmp -s "${DATA}/settings-before.json" "${DATA}/settings-after.json"
check "the user's real ~/.kube/config is byte-identical (the cluster used its own kubeconfig file)" same "$(real_sha)" "${KUBE_BEFORE}"
trap - EXIT
rm -f "${STATE}"
echo "== real events run: ${CHECKS} checks, ${FAILED} failed"
exit "$([ "${FAILED}" -eq 0 ] && echo 0 || echo 1)"
