#!/usr/bin/env bash
# The REAL push workflows on the REAL self-hosted runner (spec 005, evidence E6): deploy-apps and promote-apps dispatched from `main`, three throw-away KIND clusters,
# the owner approving the production job in the GitHub UI. Changes the public repository for the duration of the run (a baseline commit on main that the promotions
# restore, two promotion commits by the workflow token) and the host (clusters, kubeconfigs published to the runner); needs the owner's go-ahead.
#
#   scripts/cd/tests/real-runs.sh --github --evidence DIR --phase prepare   # clusters, CRD stub, baseline commit, baseline apply, kubeconfigs published
#   scripts/cd/tests/real-runs.sh --github --evidence DIR --phase run       # deploy-apps, promote dev->qa, promote qa->prod (waits for the owner's approval)
#   scripts/cd/tests/real-runs.sh --github --evidence DIR --phase finish    # after the approval: the production run, checks, cleanup, tables
#   scripts/cd/tests/real-runs.sh --github --evidence DIR --phase abort     # best effort: restore main, unpublish kubeconfigs, delete the clusters
#
# Flow: baseline = qa and prod run an older real release of app2 (sha-9422a87), committed to main and applied locally by the experimenter (apply-env.sh); then
# 1. deploy-apps (build, tag commit, apply dev on the runner), 2. promote-apps dev->qa (Environment qa, from main), 3. promote-apps qa->prod (Environment prod:
# waits for the owner). The promotions commit the tag of dev to the qa and prod overlays: main ends with the overlays it had before the baseline.
# Safety (principle IX): explicit kubeconfig files in a temporary directory, ~/.kube/config asserted unchanged; this script never approves anything.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo"
URL="https://github.com/${GITHUB_REPO}.git"
OLD_TAG="sha-9422a87"
PUBLISHED="/srv/gh-runner/kubeconfig"
STATE="${REPO}/.tools/real-runs-state.env"
WORKROOT="${REPO}/.tools/real-runs"

PHASE="" EVID="" GITHUB=0
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --phase) PHASE="${2:-}"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; EVID="$2"; shift 2 ;;
    *) echo "usage: $0 --github --evidence DIR --phase prepare|run|finish|abort" >&2; exit 2 ;;
  esac
done
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test commits to ${GITHUB_REPO}, dispatches its workflows and uses the self-hosted runner (the owner's go-ahead is needed)" >&2; exit 2; }
case "${PHASE}" in prepare | run | finish | abort) ;; *) echo "usage: --phase prepare|run|finish|abort" >&2; exit 2 ;; esac
[ -n "${EVID}" ] || { echo "usage: --evidence DIR is required" >&2; exit 2; }
mkdir -p "${EVID}"
EVID="$(cd "${EVID}" && pwd)"
DATA="${EVID}"

if [ -z "${REAL_RUNS_CHILD:-}" ]; then
  if [ "${PHASE}" = prepare ]; then
    if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
    python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${DATA}/env-manifest.json"
    rm -rf "${DATA}"/{real-1.log,real-2.log,real-3.log,real.log,checks.tsv,runs.json,running.csv,commits.csv,settings-before.json,settings-after.json,tables.md,SHA256SUMS,raw,ci}
    rm -f "${DATA}"/screenshots/real-*.png
    mkdir -p "${DATA}/raw" "${DATA}/ci"
  fi
  mkdir -p "${DATA}/raw"
  case "${PHASE}" in prepare) log="${DATA}/real-1.log" ;; run) log="${DATA}/real-2.log" ;; finish) log="${DATA}/real-3.log" ;; *) log="${DATA}/real-abort.log" ;; esac
  rc=0
  set +e
  REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase "${PHASE}" 2>&1 | sed -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" | tee "${log}"
  rc="${PIPESTATUS[0]}"
  set -e
  if [ "${PHASE}" = finish ] && [ "${rc}" -eq 0 ]; then
    cat "${DATA}/real-1.log" "${DATA}/real-2.log" "${DATA}/real-3.log" >"${DATA}/real.log"
    python3 "${HERE}/evidence_tables.py" "${DATA}"
    if python3 -c 'import PIL' 2>/dev/null; then
      mkdir -p "${DATA}/screenshots"
      python3 "${REPO}/scripts/evidence/term_shot.py" "${DATA}/real.log" "${DATA}/screenshots/real" --title "scripts/cd/tests/real-runs.sh (${REPO##*/})"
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
kcfg() { printf '%s/kube/%s-cluster.kubeconfig' "${WORKROOT}" "$1"; }
kk() { local e="$1"; shift; kubectl --kubeconfig "$(kcfg "${e}")" "$@"; }
clone_overlay_tag() { git -C "${CLONE}" fetch -q origin main && git -C "${CLONE}" show "origin/main:apps/$2/overlays/$1/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1; }
dep_tag() { kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
run_digest() { kk "$1" -n "$2-$1" get pods -l "app=$2" -o jsonpath='{range .items[?(@.status.phase=="Running")]}{.status.containerStatuses[0].imageID}{"\n"}{end}' | sed 's/.*@//' | sort -u | paste -sd, -; }
ready_of() { echo "$(kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.status.readyReplicas}')/$(kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.spec.replicas}')"; }
registry_digest() { bash "${REPO}/scripts/images/registry-exists.sh" "$1" "$2" 2>/dev/null; }
record() { # PHASE: running.csv rows
  local e a
  for e in dev qa prod; do
    for a in app1 app2; do
      printf '%s,%s,%s,%s,%s,%s,%s,%s\n' "$1" "${e}" "${a}" "$(clone_overlay_tag "${e}" "${a}")" "$(dep_tag "${e}" "${a}")" "$(run_digest "${e}" "${a}" | cut -c1-19)" "$(registry_digest "${a}" "$(dep_tag "${e}" "${a}")" | cut -c1-19)" "$(ready_of "${e}" "${a}")" >>"${DATA}/running.csv"
    done
  done
}
settings() { # the Environments as the evidence sees them (no names of persons)
  ghr api "repos/${GITHUB_REPO}/environments" --jq '[.environments[] | {name, reviewers: ([.protection_rules[]? | select(.type=="required_reviewers")] | length), branch_policy: (.deployment_branch_policy // null)}] | sort_by(.name)'
}
find_run() { # WORKFLOW BEFORE_ID: the run created by the dispatch just made
  RUN_ID=""
  for _ in $(seq 1 30); do
    RUN_ID="$(ghr run list --repo "${GITHUB_REPO}" --workflow "$1" --event workflow_dispatch --limit 20 --json databaseId --jq "[.[].databaseId | select(. > $2)] | min // empty")"
    [ -z "${RUN_ID}" ] || break
    sleep 4
  done
  [ -n "${RUN_ID}" ]
}
last_run() { ghr run list --repo "${GITHUB_REPO}" --workflow "$1" --event workflow_dispatch --limit 20 --json databaseId --jq '[.[].databaseId] | max // 0'; }
wait_run() { # RUN_ID: until it completes (at most 25 minutes); sets CONCLUSION
  if ! timeout 1500 gh run watch "$1" --repo "${GITHUB_REPO}" --interval 10 >/dev/null 2>&1; then echo "note: gh run watch ended with an error; the conclusion is read below"; fi
  CONCLUSION="$(ghr run view "$1" --repo "${GITHUB_REPO}" --json conclusion --jq .conclusion)"
}
collect() { # LABEL JOBNAME: the run RUN_ID as CI evidence with the job log
  "${REPO}/scripts/evidence/collect-ci-run.sh" "${GITHUB_REPO}" "${RUN_ID}" "$1" "${DATA}/ci" --log "$2" >/dev/null
  sed -i -E "s#(Runner name: ')[^']*(')#\\1<redacted>\\2#" "${DATA}/ci/$1/job.log"
}
job_row() { # LABEL WORKFLOW ENV JOBNAME: one row of runs.json
  python3 - "${DATA}" "$1" "$2" "$3" "$4" <<'PYEOF'
import datetime, json, os, sys
d, label, wf, env, job = sys.argv[1:6]
run = json.load(open(f"{d}/ci/{label}/run.json"))
j = next(j for j in run["jobs"] if j["name"] == job)
f = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
p = f"{d}/runs.json"
rows = json.load(open(p)) if os.path.exists(p) else []
rows.append({"workflow": wf, "run": run["run_id"], "environment": env, "conclusion": run["conclusion"], "job": job, "seconds": int((f(j["completed_utc"]) - f(j["started_utc"])).total_seconds())})
json.dump(rows, open(p, "w"), indent=1)
PYEOF
}
on_runner() { # RUN_ID JOBNAME: did the job run on a self-hosted runner?
  local answer
  answer="$(ghr api "repos/${GITHUB_REPO}/actions/runs/$1/jobs" --jq ".jobs[] | select(.name == \"$2\") | .labels | index(\"self-hosted\") != null")"
  [ "${answer}" = true ]
}
commit_row() { # SHA: commits.csv
  local sha="$1" files
  files="$(ghr api "repos/${GITHUB_REPO}/commits/${sha}" --jq '[.files[].filename] | join(" ")')"
  printf '%s,%s,%s,%s,%s\n' "${sha:0:7}" "$(ghr api "repos/${GITHUB_REPO}/commits/${sha}" --jq '.commit.author.name')" "${files}" "$(ghr api "repos/${GITHUB_REPO}/commits/${sha}" --jq '.files | map(.additions + .deletions) | add')" "$(ghr api "repos/${GITHUB_REPO}/commits/${sha}" --jq '.commit.message | split("\n")[0]' | tr ',' ';')" >>"${DATA}/commits.csv"
}
cleanup_all() { # unpublish the kubeconfigs, delete the clusters, restore main when a baseline commit is not undone yet
  local e
  if [ -d "${PUBLISHED}" ]; then bash "${REPO}/runner/publish-kubeconfigs.sh" --remove >/dev/null 2>&1 || echo "WARNING: could not unpublish the kubeconfigs (runner/publish-kubeconfigs.sh --remove)" >&2; fi
  for e in dev qa prod; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  rm -rf "${WORKROOT}/kube"
}

if [ "${PHASE}" = abort ]; then
  if [ -f "${STATE}" ]; then
    # shellcheck source=/dev/null
    . "${STATE}"
    if [ -d "${CLONE:-/nonexistent}/.git" ] && [ -n "${PRE_SHA:-}" ]; then
      git -C "${CLONE}" fetch -q origin main
      git -C "${CLONE}" checkout -q -B main origin/main
      if ! git -C "${CLONE}" diff --quiet "${PRE_SHA}" origin/main -- apps; then
        git -C "${CLONE}" checkout -q "${PRE_SHA}" -- apps
        git -C "${CLONE}" -c user.name=real-runs -c user.email=real-runs@users.noreply.github.com -c commit.gpgsign=false commit -q -m "test(005): restore the overlays after an aborted real-runner run"
        git -C "${CLONE}" push -q origin main
        echo "main restored to the overlays of ${PRE_SHA:0:7}"
      fi
    fi
  fi
  if [ -n "${PROD_RUN:-}" ] && [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" != completed ]; then
    gh run cancel "${PROD_RUN}" --repo "${GITHUB_REPO}" >/dev/null || echo "WARNING: could not cancel the production run ${PROD_RUN}: cancel it in the Actions UI" >&2
  fi
  cleanup_all
  rm -f "${STATE}"
  echo "abort: the waiting production run cancelled, clusters and published kubeconfigs removed, main restored if needed"
  exit 0
fi

CLONE="${WORKROOT}/main"
if [ "${PHASE}" = prepare ]; then
  printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
  echo 'phase,environment,app,overlay_tag,deployment_tag,running_digest,registry_digest,ready' >"${DATA}/running.csv"
  echo 'commit,author,files,lines_changed,message' >"${DATA}/commits.csv"
  KUBE_BEFORE="$(real_sha)"
  step "0. pre-flight: the runner is online and idle, the Environments are as spec 004 made them, nothing of ours exists yet"
  RUNNERS="$(ghr api "repos/${GITHUB_REPO}/actions/runners" --jq '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind") != null))] | length')"
  check "a self-hosted runner with the label kind is online" same "${RUNNERS}" 1
  check "the runner is idle" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/runners --jq '[.runners[] | select(.busy)] | length')\" = 0 ]"
  settings >"${DATA}/settings-before.json"
  check "the Environments dev, qa and prod exist; prod has a required reviewer; qa and prod accept custom branches only" bash -c "jq -e 'map(.name) == [\"dev\",\"prod\",\"qa\"] and (map(select(.name==\"prod\"))[0].reviewers >= 1) and (map(select(.name!=\"dev\")) | all(.branch_policy.custom_branch_policies == true))' '${DATA}/settings-before.json'"
  check "no kubeconfig is published for the runner yet" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
  check "no KIND cluster dev-cluster, qa-cluster or prod-cluster exists" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
  check "both workflows are active on main" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/workflows --jq '[.workflows[] | select((.path | test(\"deploy-apps|promote-apps\")) and .state == \"active\")] | length')\" = 2 ]"
  [ "${FAILED}" -eq 0 ] || { echo "pre-flight failed: nothing was changed" >&2; exit 1; }
  mkdir -p "${WORKROOT}/kube"
  rm -rf "${CLONE}"
  git clone -q "${URL}" "${CLONE}"
  PRE_SHA="$(git -C "${CLONE}" rev-parse HEAD)"
  printf 'CLONE=%q\nPRE_SHA=%q\nKUBE_BEFORE=%q\n' "${CLONE}" "${PRE_SHA}" "${KUBE_BEFORE}" >"${STATE}"
  trap 'rc=$?; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: restoring main, unpublishing the kubeconfigs, removing the clusters" >&2; REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; fi; exit "${rc}"' EXIT
  trap 'exit 1' INT TERM HUP PIPE

  step "1. three throw-away clusters (spec 002) with the pinned Gateway API CRDs (spec 006a) and the stub of the ServiceMonitor CRD"
  for e in dev qa prod; do
    rc=0
    (cd "${REPO}" && KIND_KUBECONFIG_DIR="${WORKROOT}/kube" kind/setup-kind.sh --timeout 420 "${e}") >"${WORKROOT}/setup-${e}.log" 2>&1 || rc=$?
    check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${rc}" 0
    kk "${e}" apply -f "${HERE}/fixtures/servicemonitor-crd.yaml" >/dev/null
    bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "$(kcfg "${e}")" >"${WORKROOT}/gateway-api-crds-${e}.log" 2>&1
  done

  step "2. the baseline: main gets a commit that puts qa and prod on an older real release of app2 (${OLD_TAG}); the experimenter applies the three environments from main"
  for e in qa prod; do sed -i "s/^\( *newTag: *\)\"\{0,1\}[^\" #]*\"\{0,1\}/\1${OLD_TAG}/" "${CLONE}/apps/app2/overlays/${e}/kustomization.yaml"; done
  git -C "${CLONE}" -c user.name=real-runs -c user.email=real-runs@users.noreply.github.com -c commit.gpgsign=false commit -q -am "test(005): baseline for the real-runner evidence: qa and prod run an older release of app2 (the promotions of the evidence restore it)"
  git -C "${CLONE}" push -q origin main
  BASELINE_SHA="$(git -C "${CLONE}" rev-parse HEAD)"
  printf 'BASELINE_SHA=%q\n' "${BASELINE_SHA}" >>"${STATE}"
  for e in dev qa prod; do
    rc=0
    (cd "${CLONE}" && bash "${REPO}/scripts/cd/apply-env.sh" --env "${e}" --all --kubeconfig "$(kcfg "${e}")" --rollout-timeout 240 --verify-registry) >"${WORKROOT}/apply-${e}.log" 2>&1 || rc=$?
    check "${e}: apply-env.sh of the baseline commit exits 0" same "${rc}" 0
  done
  record baseline
  NEW_TAG="$(clone_overlay_tag dev app2)"
  printf 'NEW_TAG=%q\n' "${NEW_TAG}" >>"${STATE}"
  check "the baseline differs from the current release: dev ${NEW_TAG}, qa and prod ${OLD_TAG} (overlays on main and running)" bash -c "[ '$(clone_overlay_tag qa app2)' = '${OLD_TAG}' ] && [ '$(dep_tag qa app2)' = '${OLD_TAG}' ] && [ '$(dep_tag prod app2)' = '${OLD_TAG}' ] && [ '$(dep_tag dev app2)' = '${NEW_TAG}' ]"

  step "3. the kubeconfigs are published to the runner (runner/publish-kubeconfigs.sh: loopback only, 0640, group of the runner)"
  rc=0
  bash "${REPO}/runner/publish-kubeconfigs.sh" --src-dir "${WORKROOT}/kube" >"${WORKROOT}/publish.log" 2>&1 || rc=$?
  check "runner/publish-kubeconfigs.sh exits 0" same "${rc}" 0
  check "three files, mode 640" bash -c "[ \"\$(ls ${PUBLISHED} | wc -l)\" = 3 ] && [ \"\$(stat -c %a ${PUBLISHED}/*.kubeconfig | sort -u)\" = 640 ]"
  trap - EXIT
  echo "== prepare: ${CHECKS} checks, ${FAILED} failed"
  [ "${FAILED}" -eq 0 ] || { REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; exit 1; }
  exit 0
fi

# shellcheck source=/dev/null
. "${STATE}"
[ -d "${CLONE}/.git" ] || { echo "ERROR: ${CLONE} is gone: run --phase abort" >&2; exit 2; }

if [ "${PHASE}" = run ]; then
  step "4. deploy-apps from main: build (hosted), the dev tag commit (hosted; nothing to commit), apply dev on the runner in the Environment dev"
  MAIN_BEFORE="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
  before="$(last_run deploy-apps.yaml)"
  gh workflow run deploy-apps.yaml --repo "${GITHUB_REPO}" --ref main >/dev/null
  find_run deploy-apps.yaml "${before}"
  wait_run "${RUN_ID}"
  collect run-deploy-apps "Apply to dev"
  job_row run-deploy-apps "Deploy Apps" dev "Apply to dev"
  check "the run ended with the conclusion success" same "${CONCLUSION}" success
  check "the job Apply to dev ran on the self-hosted runner" on_runner "${RUN_ID}" "Apply to dev"
  check "the log of the apply job shows the commit it applied, a finished rollout of every workload and the digest check" bash -c "grep -q 'COMMIT ${MAIN_BEFORE}' '${DATA}/ci/run-deploy-apps/job.log' && grep -q 'RESULT ok env=dev' '${DATA}/ci/run-deploy-apps/job.log' && grep -q 'DIGEST ok app2' '${DATA}/ci/run-deploy-apps/job.log'"
  check "main did not move (the tags were already committed: nothing to commit)" same "$(git ls-remote "${URL}" refs/heads/main | cut -f1)" "${MAIN_BEFORE}"
  record after-deploy-apps

  step "5. promote-apps dev to qa: Environment qa (from main), commit by the workflow token, apply qa on the runner"
  before="$(last_run promote-apps.yaml)"
  gh workflow run promote-apps.yaml --repo "${GITHUB_REPO}" --ref main -f source=dev -f target=qa -f applications=all >/dev/null
  find_run promote-apps.yaml "${before}"
  wait_run "${RUN_ID}"
  collect run-promote-qa "Promote all dev to qa"
  job_row run-promote-qa "Promote Apps" qa "Promote all dev to qa"
  check "the run ended with the conclusion success" same "${CONCLUSION}" success
  check "the promotion job ran on the self-hosted runner" on_runner "${RUN_ID}" "Promote all dev to qa"
  QA_COMMIT="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
  printf 'QA_COMMIT=%q\n' "${QA_COMMIT}" >>"${STATE}"
  commit_row "${QA_COMMIT}"
  check "main gained one commit by the workflow token that changes exactly the qa overlay of app2 (two lines) and carries no skip-ci marker" bash -c "[ \"\$(git -C '${CLONE}' fetch -q origin main && git -C '${CLONE}' rev-list --count ${MAIN_BEFORE}..origin/main)\" = 1 ] && [ \"\$(gh api repos/${GITHUB_REPO}/commits/${QA_COMMIT} --jq '[.files[].filename] | join(\",\")')\" = 'apps/app2/overlays/qa/kustomization.yaml' ] && [ \"\$(gh api repos/${GITHUB_REPO}/commits/${QA_COMMIT} --jq '.commit.author.name')\" = 'github-actions[bot]' ] && ! gh api repos/${GITHUB_REPO}/commits/${QA_COMMIT} --jq .commit.message | grep -q 'skip ci'"
  check "the log shows PUSHED before the COMMIT the apply used, and the rollouts finished" bash -c "L='${DATA}/ci/run-promote-qa/job.log'; p=\$(grep -n 'PUSHED ${QA_COMMIT}' \"\$L\" | sed -n 1p | cut -d: -f1); c=\$(grep -n 'COMMIT ${QA_COMMIT}' \"\$L\" | sed -n 1p | cut -d: -f1); [ -n \"\$p\" ] && [ -n \"\$c\" ] && [ \"\$p\" -lt \"\$c\" ] && grep -q 'RESULT ok env=qa' \"\$L\""
  record after-promote-qa
  check "qa runs the registry digest of app2:${NEW_TAG}; dev and prod did not move" bash -c "[ '$(run_digest qa app2)' = '$(registry_digest app2 "${NEW_TAG}")' ] && [ '$(dep_tag prod app2)' = '${OLD_TAG}' ]"

  step "6. promote-apps qa to prod: Environment prod waits for the owner's approval in the Actions UI"
  before="$(last_run promote-apps.yaml)"
  gh workflow run promote-apps.yaml --repo "${GITHUB_REPO}" --ref main -f source=qa -f target=prod -f applications=all >/dev/null
  find_run promote-apps.yaml "${before}"
  PROD_RUN="${RUN_ID}"
  printf 'PROD_RUN=%q\n' "${PROD_RUN}" >>"${STATE}"
  waiting=no
  for _ in $(seq 1 30); do
    if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then waiting=yes; break; fi
    sleep 6
  done
  check "the production run is waiting (for the review of the Environment prod): nothing was committed or applied yet" bash -c "[ '${waiting}' = yes ] && [ \"\$(git ls-remote '${URL}' refs/heads/main | cut -f1)\" = '${QA_COMMIT}' ] && [ '$(dep_tag prod app2)' = '${OLD_TAG}' ]"
  echo "== run phase: ${CHECKS} checks, ${FAILED} failed"
  if [ "${FAILED}" -eq 0 ]; then
    echo "AWAITING THE OWNER: approve the production deployment in the GitHub UI: https://github.com/${GITHUB_REPO}/actions/runs/${PROD_RUN}"
    echo "then run: scripts/cd/tests/real-runs.sh --github --evidence ${EVID#"${REPO}"/} --phase finish"
  fi
  [ "${FAILED}" -eq 0 ] || { REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; exit 1; }
  exit 0
fi

# phase finish
if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then
  echo "NOT APPROVED YET: the production run is still waiting. Approve it in the GitHub UI, then run this phase again (nothing was changed)." >&2
  exit 3
fi
step "7. the owner approved: the production job commits, pushes and applies"
wait_run "${PROD_RUN}"
RUN_ID="${PROD_RUN}"
collect run-promote-prod "Promote all qa to prod"
job_row run-promote-prod "Promote Apps" prod "Promote all qa to prod"
check "the run ended with the conclusion success" same "${CONCLUSION}" success
check "the production job ran on the self-hosted runner after an approval of the Environment prod (the approval record names no person here)" bash -c "gh api repos/${GITHUB_REPO}/actions/runs/${PROD_RUN}/approvals --jq '[.[] | select(.state == \"approved\" and ([.environments[].name] | index(\"prod\") != null))] | length' | grep -qx 1"
PROD_COMMIT="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
commit_row "${PROD_COMMIT}"
check "main gained one more commit by the workflow token that changes exactly the prod overlay of app2" bash -c "[ \"\$(git -C '${CLONE}' fetch -q origin main && git -C '${CLONE}' rev-list --count ${QA_COMMIT}..origin/main)\" = 1 ] && [ \"\$(gh api repos/${GITHUB_REPO}/commits/${PROD_COMMIT} --jq '[.files[].filename] | join(\",\")')\" = 'apps/app2/overlays/prod/kustomization.yaml' ] && [ \"\$(gh api repos/${GITHUB_REPO}/commits/${PROD_COMMIT} --jq '.commit.author.name')\" = 'github-actions[bot]' ]"
check "the log shows PUSHED before the COMMIT the apply used, and the rollouts finished" bash -c "L='${DATA}/ci/run-promote-prod/job.log'; p=\$(grep -n 'PUSHED ${PROD_COMMIT}' \"\$L\" | sed -n 1p | cut -d: -f1); c=\$(grep -n 'COMMIT ${PROD_COMMIT}' \"\$L\" | sed -n 1p | cut -d: -f1); [ -n \"\$p\" ] && [ -n \"\$c\" ] && [ \"\$p\" -lt \"\$c\" ] && grep -q 'RESULT ok env=prod' \"\$L\""
record after-promote-prod
check "prod runs the registry digest of app2:${NEW_TAG}; after both promotions the three overlays and the three running digests of app2 agree" bash -c "[ '$(run_digest prod app2)' = '$(registry_digest app2 "${NEW_TAG}")' ] && [ '$(run_digest dev app2)' = '$(run_digest qa app2)' ] && [ '$(run_digest qa app2)' = '$(run_digest prod app2)' ] && [ '$(clone_overlay_tag dev app2)' = '$(clone_overlay_tag qa app2)' ] && [ '$(clone_overlay_tag qa app2)' = '$(clone_overlay_tag prod app2)' ]"
check "the overlays of main are the ones it had before the baseline (the promotions restored them: three commits, no net change)" bash -c "git -C '${CLONE}' fetch -q origin main && git -C '${CLONE}' diff --quiet ${PRE_SHA} origin/main -- apps"

step "8. everything the run created on the host is removed; the settings are unchanged"
cleanup_all
check "the kubeconfigs are no longer published" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
check "no KIND cluster dev-cluster, qa-cluster or prod-cluster is left" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
settings >"${DATA}/settings-after.json"
check "the Environments are exactly as before the run" bash -c "diff -q '${DATA}/settings-before.json' '${DATA}/settings-after.json'"
check "the user's real ~/.kube/config is byte-identical (the clusters used their own kubeconfig files)" same "$(real_sha)" "${KUBE_BEFORE}"
rm -rf "${WORKROOT}" "${STATE}"
echo "== finish: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
