#!/usr/bin/env bash
# The REAL deploy-infrastructure workflow on the REAL self-hosted runner (spec 006, evidence E7): dispatched from `main` for dev, qa and prod on three throw-away KIND
# clusters, the owner approving the production job in the GitHub UI. It changes nothing in the public repository (no commit); it uses the host (clusters, kubeconfigs
# published to the runner) and the runner for the duration of the run; needs the owner's go-ahead.
#
#   scripts/cd/tests/real-platform-runs.sh --github --evidence DIR --phase prepare   # pre-flight, three clusters, kubeconfigs published
#   scripts/cd/tests/real-platform-runs.sh --github --evidence DIR --phase run       # dev, dev again, qa, then prod (waits for the owner's approval)
#   scripts/cd/tests/real-platform-runs.sh --github --evidence DIR --phase finish    # after the approval: the production run, checks, cleanup, tables
#   scripts/cd/tests/real-platform-runs.sh --github --evidence DIR --phase abort     # best effort: cancel the waiting run, unpublish kubeconfigs, delete the clusters
#
# Flow: the run that the MERGE started by itself (a push to main) is recorded first (it ran before any cluster existed: it must fail loudly, never simulate); then
# 1. deploy-infrastructure for dev (Environment dev), 2. the same again (nothing changes: the same pods, the same CA), 3. qa (Environment qa), 4. prod (Environment prod:
# waits for the owner). After each run the cluster is asked what the platform is (Helm releases, Gateway, certificate) and the Gateway is probed over HTTPS and HTTP.
# Safety (principle IX): explicit kubeconfig files in a temporary directory, ~/.kube/config asserted unchanged; this script never approves anything.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo"
URL="https://github.com/${GITHUB_REPO}.git"
PUBLISHED="/srv/gh-runner/kubeconfig"
STATE="${REPO}/.tools/real-platform-state.env"
WORKROOT="${REPO}/.tools/real-platform"
WF="deploy-infrastructure.yaml"

PHASE="" EVID="" GITHUB=0
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --phase) PHASE="${2:-}"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; EVID="$2"; shift 2 ;;
    *) echo "usage: $0 --github --evidence DIR --phase prepare|run|finish|abort" >&2; exit 2 ;;
  esac
done
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test dispatches a workflow of ${GITHUB_REPO} and uses the self-hosted runner (the owner's go-ahead is needed)" >&2; exit 2; }
case "${PHASE}" in prepare | run | finish | abort) ;; *) echo "usage: --phase prepare|run|finish|abort" >&2; exit 2 ;; esac
[ -n "${EVID}" ] || { echo "usage: --evidence DIR is required" >&2; exit 2; }
mkdir -p "${EVID}"
EVID="$(cd "${EVID}" && pwd)"
DATA="${EVID}"

if [ -z "${REAL_RUNS_CHILD:-}" ]; then
  if [ "${PHASE}" = prepare ]; then
    if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
    python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${DATA}/env-manifest.json"
    rm -rf "${DATA}"/{real-1.log,real-2.log,real-3.log,real.log,checks.tsv,runs.json,state.csv,idempotence.csv,settings-before.json,settings-after.json,tables.md,SHA256SUMS,raw,ci}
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
      python3 "${REPO}/scripts/evidence/term_shot.py" "${DATA}/real.log" "${DATA}/screenshots/real" --title "scripts/cd/tests/real-platform-runs.sh (${REPO##*/})"
    fi
    (cd "${DATA}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  fi
  exit "${rc}"
fi

for t in gh git python3 jq kind kubectl helm curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found" >&2; exit 2; }; done
GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
export GH_TOKEN
gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work" >&2; exit 2; }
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
hh() { local e="$1"; shift; HELM_CACHE_HOME="${WORKROOT}/helm/cache" HELM_CONFIG_HOME="${WORKROOT}/helm/config" HELM_DATA_HOME="${WORKROOT}/helm/data" helm --kubeconfig "$(kcfg "${e}")" "$@"; }
plat_state() { # ENV: the pods of cert-manager and Traefik (UIDs) and the CA secret: the same objects after an idempotent run
  local e="$1" ns
  { for ns in cert-manager traefik; do kk "${e}" -n "${ns}" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' 2>/dev/null; done
    kk "${e}" -n cert-manager get secret gitops-local-ca -o jsonpath='{.metadata.uid}' 2>/dev/null; } | sort | sha256sum | cut -d' ' -f1
}
gw_ports() { case "$1" in dev) echo "8080 8443" ;; qa) echo "9080 9443" ;; prod) echo "10080 10443" ;; esac; }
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
job_row() { # LABEL ENV JOBNAME: one row of runs.json
  python3 - "${DATA}" "$1" "$2" "$3" <<'PYEOF'
import datetime, json, os, sys
d, label, env, job = sys.argv[1:5]
run = json.load(open(f"{d}/ci/{label}/run.json"))
j = next(j for j in run["jobs"] if j["name"] == job)
f = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
p = f"{d}/runs.json"
rows = json.load(open(p)) if os.path.exists(p) else []
rows.append({"workflow": "Deploy Infrastructure", "run": run["run_id"], "environment": env, "conclusion": run["conclusion"], "job": job, "seconds": int((f(j["completed_utc"]) - f(j["started_utc"])).total_seconds())})
json.dump(rows, open(p, "w"), indent=1)
PYEOF
}
on_runner() { # RUN_ID JOBNAME: did the job run on a self-hosted runner?
  local answer
  answer="$(ghr api "repos/${GITHUB_REPO}/actions/runs/$1/jobs" --jq ".jobs[] | select(.name == \"$2\") | .labels | index(\"self-hosted\") != null")"
  [ "${answer}" = true ]
}
probe_env() { # ENV: what the platform is after the run, and what a client sees through the Gateway; one row of state.csv
  local e="$1" hp sp ca rel gw cert code verify rcode rloc
  read -r hp sp <<<"$(gw_ports "${e}")"
  rel="$(hh "${e}" list -A -o json | jq -r '[.[] | select(.status == "deployed") | .name] | sort | join("+")')"
  gw="$(kk "${e}" -n traefik get gateway gitops-gateway -o jsonpath='{.status.conditions[?(@.type=="Programmed")].status}')"
  cert="$(kk "${e}" -n traefik get certificate gitops-gateway-tls -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
  ca="${WORKROOT}/ca-${e}.crt"
  kk "${e}" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 --decode >"${ca}"
  code="$(curl -s --max-time 15 --resolve "nope.gitops.local:${sp}:127.0.0.1" --cacert "${ca}" -o /dev/null -w '%{http_code}' "https://nope.gitops.local:${sp}/")" || code=000
  verify="$(curl -s --max-time 15 --resolve "nope.gitops.local:${sp}:127.0.0.1" --cacert "${ca}" -o /dev/null -w '%{ssl_verify_result}' "https://nope.gitops.local:${sp}/")" || verify=-
  read -r rcode rloc <<<"$(curl -s --max-time 15 --resolve "nope.gitops.local:${hp}:127.0.0.1" -o /dev/null -w '%{http_code} %{redirect_url}' "http://nope.gitops.local:${hp}/")"
  printf '%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${rel}" "${gw}" "${cert}" "${code}" "${verify}" "${rcode}" "${rloc}" >>"${DATA}/state.csv"
}
cleanup_all() { # unpublish the kubeconfigs, delete the clusters
  local e
  if [ -d "${PUBLISHED}" ]; then bash "${REPO}/runner/publish-kubeconfigs.sh" --remove >/dev/null 2>&1 || echo "WARNING: could not unpublish the kubeconfigs (runner/publish-kubeconfigs.sh --remove)" >&2; fi
  for e in dev qa prod; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  rm -rf "${WORKROOT}/kube"
}

if [ "${PHASE}" = abort ]; then
  if [ -f "${STATE}" ]; then
    # shellcheck source=/dev/null
    . "${STATE}"
    if [ -n "${PROD_RUN:-}" ] && [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" != completed ]; then
      gh run cancel "${PROD_RUN}" --repo "${GITHUB_REPO}" >/dev/null || echo "WARNING: could not cancel the production run ${PROD_RUN}: cancel it in the Actions UI" >&2
    fi
  fi
  cleanup_all
  rm -f "${STATE}"
  echo "abort: the waiting production run cancelled, clusters and published kubeconfigs removed"
  exit 0
fi

if [ "${PHASE}" = prepare ]; then
  printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
  echo 'environment,helm_releases,gateway_programmed,certificate_ready,https_unknown_host_status,tls_verify_result,http_status,http_redirect_to' >"${DATA}/state.csv"
  echo 'environment,state_before,state_after,seconds' >"${DATA}/idempotence.csv"
  KUBE_BEFORE="$(real_sha)"
  step "0. pre-flight: the runner is online and idle, the Environments are as spec 004 made them, nothing of ours exists yet"
  RUNNERS="$(ghr api "repos/${GITHUB_REPO}/actions/runners" --jq '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind") != null))] | length')"
  check "a self-hosted runner with the label kind is online" same "${RUNNERS}" 1
  check "the runner is idle" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/runners --jq '[.runners[] | select(.busy)] | length')\" = 0 ]"
  settings >"${DATA}/settings-before.json"
  check "the Environments dev, qa and prod exist; prod has a required reviewer; qa and prod accept custom branches only" bash -c "jq -e 'map(.name) == [\"dev\",\"prod\",\"qa\"] and (map(select(.name==\"prod\"))[0].reviewers >= 1) and (map(select(.name!=\"dev\")) | all(.branch_policy.custom_branch_policies == true))' '${DATA}/settings-before.json'"
  check "no kubeconfig is published for the runner yet" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
  check "no KIND cluster dev-cluster, qa-cluster or prod-cluster exists" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
  check "the workflow is active on main" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/workflows --jq '[.workflows[] | select((.path | test(\"deploy-infrastructure\")) and .state == \"active\")] | length')\" = 1 ]"
  [ "${FAILED}" -eq 0 ] || { echo "pre-flight failed: nothing was changed" >&2; exit 1; }
  mkdir -p "${WORKROOT}/kube"
  MAIN_SHA="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
  MERGE_RUN="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WF}" --event push --branch main --limit 1 --json databaseId --jq '.[0].databaseId // empty')"
  printf 'MAIN_SHA=%q\nMERGE_RUN=%q\nKUBE_BEFORE=%q\n' "${MAIN_SHA}" "${MERGE_RUN}" "${KUBE_BEFORE}" >"${STATE}"
  trap 'rc=$?; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: unpublishing the kubeconfigs, removing the clusters" >&2; REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; fi; exit "${rc}"' EXIT
  trap 'exit 1' INT TERM HUP PIPE

  step "1. three throw-away clusters (spec 002); no platform, no application"
  for e in dev qa prod; do
    rc=0
    (cd "${REPO}" && KIND_KUBECONFIG_DIR="${WORKROOT}/kube" kind/setup-kind.sh --timeout 420 "${e}") >"${WORKROOT}/setup-${e}.log" 2>&1 || rc=$?
    check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${rc}" 0
  done
  check "the clusters have no cert-manager and no Traefik yet" bash -c "! kubectl --kubeconfig '$(kcfg dev)' get namespace cert-manager traefik 2>/dev/null | grep -q Active"

  step "2. the kubeconfigs are published to the runner (runner/publish-kubeconfigs.sh: loopback only, 0640, group of the runner)"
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
[ -d "${WORKROOT}/kube" ] || { echo "ERROR: ${WORKROOT}/kube is gone: run --phase abort" >&2; exit 2; }
dispatch() { # ENVIRONMENT: dispatch the workflow from main and find the run; sets RUN_ID
  local before
  before="$(last_run "${WF}")"
  gh workflow run "${WF}" --repo "${GITHUB_REPO}" --ref main -f environment="$1" >/dev/null
  find_run "${WF}" "${before}"
}
verify_run() { # ENV LABEL: the run RUN_ID finished; collect it and check what it did
  local e="$1" l="$2"
  wait_run "${RUN_ID}"
  collect "${l}" "Apply the platform (${e})"
  job_row "${l}" "${e}" "Apply the platform (${e})"
  check "${e}: the run ended with the conclusion success" same "${CONCLUSION}" success
  check "${e}: the job ran on the self-hosted runner" on_runner "${RUN_ID}" "Apply the platform (${e})"
  check "${e}: the log shows the commit of main, both charts equal to their pins and RESULT ok" bash -c "grep -q 'COMMIT ${MAIN_SHA}' '${DATA}/ci/${l}/job.log' && [ \"\$(grep -c 'matches the pin' '${DATA}/ci/${l}/job.log')\" = 2 ] && grep -q 'RESULT ok env=${e}' '${DATA}/ci/${l}/job.log'"
}

if [ "${PHASE}" = run ]; then
  step "3. the run that the merge started by itself (a push to main), before any cluster existed: it must fail loudly, not simulate"
  if [ -n "${MERGE_RUN}" ]; then
    RUN_ID="${MERGE_RUN}"
    wait_run "${RUN_ID}"
    collect run-merge-push "Apply the platform (dev)"
    job_row run-merge-push dev "Apply the platform (dev)"
    check "the push-triggered run is red" same "${CONCLUSION}" failure
    check "its log says why: the kubeconfig of the cluster is not readable (nothing was simulated)" bash -c "grep -q 'is not readable' '${DATA}/ci/run-merge-push/job.log' && ! grep -qi 'simulation' '${DATA}/ci/run-merge-push/job.log'"
  else
    echo "note: no push-triggered run of the workflow was found"
  fi

  step "4. deploy-infrastructure for dev (Environment dev) from main on the runner"
  dispatch dev
  verify_run dev run-dev-first
  probe_env dev
  ST_DEV="$(plat_state dev)"
  check "dev: cert-manager and traefik are deployed, the Gateway is Programmed, the certificate Ready, an unknown host gets 404 over verified TLS, the plain port 301" bash -c "tail -n 1 '${DATA}/state.csv' | grep -q '^dev,cert-manager+traefik,True,True,404,0,301,https://nope.gitops.local:8443/\$'"

  step "5. the same again: nothing changes (the same pods, the same CA)"
  dispatch dev
  verify_run dev run-dev-repeat
  printf '%s,%s,%s,%s\n' dev "${ST_DEV:0:12}" "$(plat_state dev | cut -c1-12)" "$(python3 -c "import json;print(json.load(open('${DATA}/runs.json'))[-1]['seconds'])")" >>"${DATA}/idempotence.csv"
  check "dev: the pods of cert-manager and Traefik and the CA secret are the same objects after the repeat" same "$(plat_state dev)" "${ST_DEV}"

  step "6. deploy-infrastructure for qa (Environment qa)"
  dispatch qa
  verify_run qa run-qa
  probe_env qa
  check "qa: cert-manager and traefik are deployed, the Gateway is Programmed, the certificate Ready, an unknown host gets 404 over verified TLS, the plain port 301" bash -c "tail -n 1 '${DATA}/state.csv' | grep -q '^qa,cert-manager+traefik,True,True,404,0,301,https://nope.gitops.local:9443/\$'"
  check "prod was not touched by the dev and qa runs: no cert-manager namespace in prod-cluster" bash -c "! kubectl --kubeconfig '$(kcfg prod)' get namespace cert-manager >/dev/null 2>&1"

  step "7. deploy-infrastructure for prod: the Environment waits for the owner's approval"
  dispatch prod
  PROD_RUN="${RUN_ID}"
  printf 'PROD_RUN=%q\n' "${PROD_RUN}" >>"${STATE}"
  waiting=no
  for _ in $(seq 1 30); do
    if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then waiting=yes; break; fi
    sleep 6
  done
  check "the production run is waiting for the review of the Environment prod: nothing was installed in prod-cluster" bash -c "[ '${waiting}' = yes ] && ! kubectl --kubeconfig '$(kcfg prod)' get namespace cert-manager traefik >/dev/null 2>&1"
  echo "== run phase: ${CHECKS} checks, ${FAILED} failed"
  if [ "${FAILED}" -eq 0 ]; then
    echo "AWAITING THE OWNER: approve the production deployment in the GitHub UI: https://github.com/${GITHUB_REPO}/actions/runs/${PROD_RUN}"
    echo "then run: scripts/cd/tests/real-platform-runs.sh --github --evidence ${EVID#"${REPO}"/} --phase finish"
  fi
  [ "${FAILED}" -eq 0 ] || { REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; exit 1; }
  exit 0
fi

# phase finish
if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then
  echo "NOT APPROVED YET: the production run is still waiting. Approve it in the GitHub UI, then run this phase again (nothing was changed)." >&2
  exit 3
fi
step "8. the owner approved: the production job installs the platform"
RUN_ID="${PROD_RUN}"
verify_run prod run-prod
check "the production job ran after an approval of the Environment prod (the approval record names no person here)" bash -c "gh api repos/${GITHUB_REPO}/actions/runs/${PROD_RUN}/approvals --jq '[.[] | select(.state == \"approved\" and ([.environments[].name] | index(\"prod\") != null))] | length' | grep -qx 1"
probe_env prod
check "prod: cert-manager and traefik are deployed, the Gateway is Programmed, the certificate Ready, an unknown host gets 404 over verified TLS, the plain port 301" bash -c "tail -n 1 '${DATA}/state.csv' | grep -q '^prod,cert-manager+traefik,True,True,404,0,301,https://nope.gitops.local:10443/\$'"
ca_uid() { kk "$1" -n cert-manager get secret gitops-local-ca -o jsonpath='{.metadata.uid}'; }
CA_COUNT="$(printf '%s\n%s\n%s\n' "$(ca_uid dev)" "$(ca_uid qa)" "$(ca_uid prod)" | sort -u | wc -l)"
check "three environments, three different CAs (nothing is shared between clusters)" same "${CA_COUNT}" 3

step "9. everything the run created on the host is removed; the settings are unchanged"
cleanup_all
check "the kubeconfigs are no longer published" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
check "no KIND cluster dev-cluster, qa-cluster or prod-cluster is left" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
settings >"${DATA}/settings-after.json"
check "the Environments are exactly as before the run" bash -c "diff -q '${DATA}/settings-before.json' '${DATA}/settings-after.json'"
check "main did not move (no commit was made)" same "$(git ls-remote "${URL}" refs/heads/main | cut -f1)" "${MAIN_SHA}"
check "the user's real ~/.kube/config is byte-identical (the clusters used their own kubeconfig files)" same "$(real_sha)" "${KUBE_BEFORE}"
rm -rf "${WORKROOT}" "${STATE}"
echo "== finish: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
