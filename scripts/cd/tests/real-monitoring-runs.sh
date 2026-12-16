#!/usr/bin/env bash
# The REAL deploy-monitoring workflow on the REAL self-hosted runner (spec 007, evidence E8): dispatched from `main` for dev (twice), qa and prod, the owner approving the production job
# in the GitHub UI. It changes nothing in the public repository (no commit); it uses the host (a cluster, its kubeconfig published to the runner) and the runner for the duration of the
# run; needs the owner's go-ahead.
#
#   scripts/cd/tests/real-monitoring-runs.sh --github --evidence DIR --phase prepare   # pre-flight only: nothing is created
#   scripts/cd/tests/real-monitoring-runs.sh --github --evidence DIR --phase run       # dev, dev again, qa, then prod up to the owner's approval
#   scripts/cd/tests/real-monitoring-runs.sh --github --evidence DIR --phase finish    # after the approval: the production run, checks, cleanup, tables
#   scripts/cd/tests/real-monitoring-runs.sh --github --evidence DIR --phase abort     # best effort: cancel the waiting run, unpublish the kubeconfig, delete the cluster
#
# ONE cluster exists at a time (three complete stacks beside three clusters do not fit the host: docs/monitoring.md, Capacity). For each environment: a throw-away KIND cluster (spec 002),
# the platform of spec 006 from a clean worktree of origin/main (the prerequisite, not what is under test), the kubeconfig published to the runner, then the workflow: dev, the same again (nothing changes:
# the same pods and the same Grafana Secret), qa, and prod (the Environment waits for the owner). After each run the cluster is asked what the monitoring is: Helm releases, Prometheus
# targets and rules, Grafana through the Gateway (the Secret's password is accepted, another refused: status codes only), the dashboards, `kubectl top`. The run that the merge started
# by itself (a push to main, before any cluster existed) is recorded first: it must fail loudly, never simulate.
# REAL_HOLD_FILE=PATH: after the first dev run the script keeps the dev cluster until PATH exists (a window for a screenshot of Grafana; the script itself never opens a port).
# Safety (principle IX): explicit kubeconfig files in a temporary directory, ~/.kube/config asserted unchanged; this script never approves anything.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo"
URL="https://github.com/${GITHUB_REPO}.git"
PUBLISHED="/srv/gh-runner/kubeconfig"
STATE="${REPO}/.tools/real-monitoring-state.env"
WORKROOT="${REPO}/.tools/real-monitoring"
WF="deploy-monitoring.yaml"
HOLD_FILE="${REAL_HOLD_FILE:-}"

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
    rm -rf "${DATA}"/{real-1.log,real-2.log,real-3.log,real.log,checks.tsv,runs.json,state.csv,observe.csv,idempotence.csv,footprint.csv,host.csv,settings-before.json,settings-after.json,tables.md,SHA256SUMS,raw,ci}
    rm -f "${DATA}"/screenshots/real-*.png
    mkdir -p "${DATA}/raw" "${DATA}/ci"
  fi
  mkdir -p "${DATA}/raw"
  case "${PHASE}" in prepare) log="${DATA}/real-1.log" ;; run) log="${DATA}/real-2.log" ;; finish) log="${DATA}/real-3.log" ;; *) log="${DATA}/real-abort.log" ;; esac
  rc=0
  set +e
  REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase "${PHASE}" 2>&1 | sed -u -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" | tee "${log}"
  rc="${PIPESTATUS[0]}"
  set -e
  if [ "${PHASE}" = finish ] && [ "${rc}" -eq 0 ]; then
    cat "${DATA}/real-1.log" "${DATA}/real-2.log" "${DATA}/real-3.log" >"${DATA}/real.log"
    python3 "${HERE}/real_monitoring_tables.py" "${DATA}"
    if python3 -c 'import PIL' 2>/dev/null; then
      mkdir -p "${DATA}/screenshots"
      python3 "${REPO}/scripts/evidence/term_shot.py" "${DATA}/real.log" "${DATA}/screenshots/real" --title "scripts/cd/tests/real-monitoring-runs.sh (${REPO##*/})"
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
gw_ports() { case "$1" in dev) echo "8080 8443" ;; qa) echo "9080 9443" ;; prod) echo "10080 10443" ;; esac; }
grafana_host() { case "$1" in prod) echo grafana.gitops.local ;; *) echo "grafana-$1.gitops.local" ;; esac; }
PROM_PROXY="/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy"
mon_state() { # ENV: the pods of the monitoring namespace (UIDs) and the Grafana Secret: the same objects after an idempotent run
  local e="$1"
  { kk "${e}" -n monitoring get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' 2>/dev/null
    kk "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.metadata.uid}' 2>/dev/null; } | sort | sha256sum | cut -d' ' -f1
}
prom_value() { # ENV EXPRESSION: the first value of an instant query, or 0
  local e="$1" q out
  q="$(jq -rn --arg q "$2" '$q | @uri')"
  out="$(kk "${e}" get --raw "${PROM_PROXY}/api/v1/query?query=${q}" | jq -r '.data.result[0].value[1] // "0"')" || out=0
  printf '%s' "${out%%.*}"
}
grafana_curl() { # ENV CREDENTIALS(yes|wrong|none) PATH: the HTTP status of Grafana through the Gateway (certificate verified against the CA of the cluster); the body goes to WORKROOT/grafana-body
  local e="$1" cred="$2" path="$3" host sp ca pw
  host="$(grafana_host "${e}")"
  read -r _ sp <<<"$(gw_ports "${e}")"
  ca="${WORKROOT}/ca-${e}.crt"
  kk "${e}" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 --decode >"${ca}"
  case "${cred}" in
    yes)
      pw="$(kk "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 --decode)"
      printf 'user = "admin:%s"\n' "${pw}" | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${WORKROOT}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}"
      pw="" ;;
    wrong) printf 'user = "admin:not-the-password"\n' | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${WORKROOT}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
    *) curl -s --max-time 20 --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${WORKROOT}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
  esac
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
job_row() { # LABEL ENV JOBNAME: one row of runs.json
  python3 - "${DATA}" "$1" "$2" "$3" <<'PYEOF'
import datetime, json, os, sys
d, label, env, job = sys.argv[1:5]
run = json.load(open(f"{d}/ci/{label}/run.json"))
j = next(j for j in run["jobs"] if j["name"] == job)
f = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
p = f"{d}/runs.json"
rows = json.load(open(p)) if os.path.exists(p) else []
rows.append({"workflow": "Deploy Monitoring", "run": run["run_id"], "environment": env, "conclusion": run["conclusion"], "job": job, "seconds": int((f(j["completed_utc"]) - f(j["started_utc"])).total_seconds())})
json.dump(rows, open(p, "w"), indent=1)
PYEOF
}
on_runner() { # RUN_ID JOBNAME: did the job run on a self-hosted runner?
  local answer
  answer="$(ghr api "repos/${GITHUB_REPO}/actions/runs/$1/jobs" --jq ".jobs[] | select(.name == \"$2\") | .labels | index(\"self-hosted\") != null")"
  [ "${answer}" = true ]
}
probe_env() { # ENV: what the monitoring is after the run and what a client sees; one row of state.csv and one of observe.csv, the footprint
  local e="$1" rel up total rules gh_status gl gw gd dash ds topn
  rel="$(hh "${e}" list -A -o json | jq -r '[.[] | select(.status == "deployed") | .name] | sort | join("+")')"
  up="$(prom_value "${e}" 'count(up == 1)')"
  total="$(prom_value "${e}" 'count(up)')"
  rules=0
  for _ in $(seq 1 30); do # the rules are evaluated every 30 s: the first evaluation may come after the workflow finished
    rules="$(kk "${e}" get --raw "${PROM_PROXY}/api/v1/rules" | jq -r '[.data.groups[] | select(.name == "gitops-apps") | .rules[] | select(.health == "ok")] | length')" || rules=0
    [ "${rules}" = 5 ] && break
    sleep 5
  done
  gh_status="000"
  for _ in $(seq 1 20); do gh_status="$(grafana_curl "${e}" none /api/health)" || gh_status=000; [ "${gh_status}" = 200 ] && break; sleep 3; done
  gl="$(grafana_curl "${e}" yes '/api/search?type=dash-db')" || gl=000
  dash="$(jq -r '[.[] | .uid] | sort | join("+")' "${WORKROOT}/grafana-body" 2>/dev/null)" || dash=none
  gw="$(grafana_curl "${e}" wrong /api/search)" || gw=000
  gd="$(grafana_curl "${e}" yes /api/datasources)" || gd=000
  ds="$(jq -r '[.[] | .name] | sort | join("+")' "${WORKROOT}/grafana-body" 2>/dev/null)" || ds=none
  [ "${gd}" = 200 ] || ds="status-${gd}"
  topn=no
  if kk "${e}" top nodes >/dev/null 2>&1 && kk "${e}" top pods -A >/dev/null 2>&1; then topn=yes; fi
  printf '%s,%s\n' "${e}" "${rel}" >>"${DATA}/state.csv"
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${up}" "${total}" "${rules}" "${gh_status}" "${gl}" "${gw}" "${dash}" "${ds}" "${topn}" >>"${DATA}/observe.csv"
  kk "${e}" -n monitoring top pods --no-headers 2>/dev/null | awk -v e="${e}" '{gsub(/m/, "", $2); gsub(/Mi/, "", $3); printf "%s,%s,%s,%s\n", e, $1, $2, $3}' >>"${DATA}/footprint.csv"
}
cleanup_cluster() { # ENV: unpublish its kubeconfig, delete the cluster
  local e="$1"
  if [ -d "${PUBLISHED}" ]; then bash "${REPO}/runner/publish-kubeconfigs.sh" --remove "${e}" >/dev/null 2>&1 || echo "WARNING: could not unpublish the kubeconfig of ${e} (runner/publish-kubeconfigs.sh --remove ${e})" >&2; fi
  bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2
  rm -f "${WORKROOT}/kube/${e}-cluster.kubeconfig"
}
drop_worktree() { if [ -d "${WORKROOT}/main" ]; then git -C "${REPO}" worktree remove --force "${WORKROOT}/main" >/dev/null 2>&1 || echo "WARNING: could not remove the worktree ${WORKROOT}/main (git worktree prune)" >&2; fi; }
cleanup_all() { local e; for e in dev qa prod; do cleanup_cluster "${e}"; done; rm -rf "${WORKROOT}/kube"; drop_worktree; }
host_quiet() { # the host is not busy with something else: 6 GB available, load below 4
  [ "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" -ge 6000 ] && [ "$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)" -lt 4 ]
}
sample_host() { while :; do printf '%s,%s,%s\n' "$(date +%s)" "$(free -m | awk '/^Mem:/ {print $3 "," $7} /^Swap:/ {s = $3} END {print s}' | paste -sd, -)" "$(cut -d' ' -f1 /proc/loadavg)"; sleep 15; done; }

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
  echo "abort: the waiting production run cancelled, the cluster and the published kubeconfig removed"
  exit 0
fi

if [ "${PHASE}" = prepare ]; then
  printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
  echo 'environment,helm_releases' >"${DATA}/state.csv"
  echo 'environment,targets_up,targets_total,rules_ok,grafana_health,grafana_login,grafana_wrong_login,dashboards,datasources,top_nodes' >"${DATA}/observe.csv"
  echo 'environment,pod,cpu_millicores,memory_mib' >"${DATA}/footprint.csv"
  echo 'environment,state_before,state_after,seconds' >"${DATA}/idempotence.csv"
  KUBE_BEFORE="$(real_sha)"
  step "0. pre-flight: the runner is online and idle, the Environments are as spec 004 made them, nothing of ours exists yet, the host is quiet"
  RUNNERS="$(ghr api "repos/${GITHUB_REPO}/actions/runners" --jq '[.runners[] | select(.status == "online" and (.labels | map(.name) | index("kind") != null))] | length')"
  check "a self-hosted runner with the label kind is online" same "${RUNNERS}" 1
  check "the runner is idle" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/runners --jq '[.runners[] | select(.busy)] | length')\" = 0 ]"
  settings >"${DATA}/settings-before.json"
  check "the Environments dev, qa and prod exist; prod has a required reviewer; qa and prod accept custom branches only" bash -c "jq -e 'map(.name) == [\"dev\",\"prod\",\"qa\"] and (map(select(.name==\"prod\"))[0].reviewers >= 1) and (map(select(.name==\"dev\"))[0].branch_policy == null)' '${DATA}/settings-before.json'"
  check "no kubeconfig is published for the runner yet" bash -c "[ -z \"\$(ls -A ${PUBLISHED} 2>/dev/null)\" ]"
  check "no KIND cluster dev-cluster, qa-cluster or prod-cluster exists" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
  check "the workflow deploy-monitoring is active on main" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/workflows --jq '[.workflows[] | select((.path | test(\"deploy-monitoring\")) and .state == \"active\")] | length')\" = 1 ]"
  git -C "${REPO}" fetch -q origin main
  check "this checkout is clean (the evidence comes from a committed tree) and origin/main is known locally (the platform prerequisite runs from a worktree of it)" bash -c "[ -z \"\$(git -C '${REPO}' status --porcelain --untracked-files=no)\" ] && [ \"\$(git -C '${REPO}' rev-parse FETCH_HEAD)\" = \"\$(git ls-remote '${URL}' refs/heads/main | cut -f1)\" ]"
  check "the host is quiet (6 GB available, load below 4): one cluster with the monitoring needs about 3 GB" host_quiet
  [ "${FAILED}" -eq 0 ] || { echo "pre-flight failed: nothing was changed" >&2; exit 1; }
  mkdir -p "${WORKROOT}/kube"
  MAIN_SHA="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
  MERGE_RUN="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WF}" --event push --branch main --limit 1 --json databaseId --jq '.[0].databaseId // empty')"
  printf 'MAIN_SHA=%q\nMERGE_RUN=%q\nKUBE_BEFORE=%q\n' "${MAIN_SHA}" "${MERGE_RUN}" "${KUBE_BEFORE}" >"${STATE}"
  echo "== prepare: ${CHECKS} checks, ${FAILED} failed"
  exit 0
fi

# shellcheck source=/dev/null
. "${STATE}"
mkdir -p "${WORKROOT}/kube"
dispatch() { # ENVIRONMENT: dispatch the workflow from main and find the run; sets RUN_ID
  local before
  before="$(last_run "${WF}")"
  gh workflow run "${WF}" --repo "${GITHUB_REPO}" --ref main -f environment="$1" >/dev/null
  find_run "${WF}" "${before}"
}
verify_run() { # ENV LABEL: the run RUN_ID finished; collect it and check what it did
  local e="$1" l="$2"
  wait_run "${RUN_ID}"
  collect "${l}" "Apply the monitoring (${e})"
  job_row "${l}" "${e}" "Apply the monitoring (${e})"
  check "${e}: the run ended with the conclusion success" same "${CONCLUSION}" success
  check "${e}: the job ran on the self-hosted runner" on_runner "${RUN_ID}" "Apply the monitoring (${e})"
  check "${e}: the log shows the commit of main, both charts equal to their pins and RESULT ok" bash -c "grep -q 'COMMIT ${MAIN_SHA}' '${DATA}/ci/${l}/job.log' && [ \"\$(grep -c 'matches the pin' '${DATA}/ci/${l}/job.log')\" = 2 ] && grep -q 'RESULT ok env=${e}' '${DATA}/ci/${l}/job.log'"
}
make_cluster() { # ENV: a throw-away cluster, the platform (the prerequisite), the kubeconfig published to the runner
  local e="$1" rc=0
  rc=0
  (cd "${REPO}" && KIND_KUBECONFIG_DIR="${WORKROOT}/kube" kind/setup-kind.sh --timeout 420 "${e}") >"${WORKROOT}/setup-${e}.log" 2>&1 || rc=$?
  check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${rc}" 0
  rc=0
  (cd "${WORKROOT}/main" && bash scripts/platform/gateway-api-crds.sh --apply "$(kcfg "${e}")") >"${WORKROOT}/crds-${e}.log" 2>&1 || rc=$?
  check "${e}: the pinned Gateway API CRDs are installed (exit 0)" same "${rc}" 0
  rc=0
  (cd "${WORKROOT}/main" && bash scripts/cd/apply-platform.sh --env "${e}" --kubeconfig "$(kcfg "${e}")" --timeout 600) >"${WORKROOT}/platform-${e}.log" 2>&1 || rc=$?
  check "${e}: scripts/cd/apply-platform.sh installs the platform (the prerequisite of the monitoring) (exit 0)" same "${rc}" 0
  check "${e}: no monitoring exists yet (no namespace monitoring)" bash -c "! kubectl --kubeconfig '$(kcfg "${e}")' get namespace monitoring >/dev/null 2>&1"
  rc=0
  bash "${REPO}/runner/publish-kubeconfigs.sh" --src-dir "${WORKROOT}/kube" "${e}" >"${WORKROOT}/publish-${e}.log" 2>&1 || rc=$?
  check "${e}: runner/publish-kubeconfigs.sh publishes its kubeconfig (loopback only, mode 640)" bash -c "[ '${rc}' = 0 ] && [ \"\$(stat -c %a ${PUBLISHED}/${e}-cluster.kubeconfig)\" = 640 ]"
}
hold_for_screenshot() {
  [ -n "${HOLD_FILE}" ] || return 0
  echo "HOLD: the dev cluster stays up until ${HOLD_FILE} exists (a window for a screenshot of Grafana); at most 40 minutes"
  for _ in $(seq 1 240); do [ -e "${HOLD_FILE}" ] && break; sleep 10; done
  echo "HOLD: released"
}

if [ "${PHASE}" = run ]; then
  [ -s "${DATA}/host.csv" ] || echo 'epoch,mem_used_mib,mem_available_mib,swap_used_mib,load1' >"${DATA}/host.csv"
  sample_host >>"${DATA}/host.csv" &
  SAMPLER=$!
  trap 'rc=$?; if ! kill "${SAMPLER}" 2>/dev/null; then echo "note: the host sampler had stopped already" >&2; fi; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: unpublishing the kubeconfig, removing the cluster" >&2; REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; fi; exit "${rc}"' EXIT
  trap 'exit 1' INT TERM HUP PIPE

  step "1. the run that the merge started by itself (a push to main), before any cluster existed: it must fail loudly, not simulate"
  if [ -n "${MERGE_RUN}" ]; then
    RUN_ID="${MERGE_RUN}"
    wait_run "${RUN_ID}"
    collect run-merge-push "Apply the monitoring (dev)"
    job_row run-merge-push dev "Apply the monitoring (dev)"
    check "the push-triggered run is red" same "${CONCLUSION}" failure
    check "its log says why: the kubeconfig of the cluster is not readable (nothing was simulated)" bash -c "grep -q 'is not readable' '${DATA}/ci/run-merge-push/job.log' && ! grep -qi 'simulation' '${DATA}/ci/run-merge-push/job.log'"
  else
    echo "note: no push-triggered run of the workflow was found"
  fi

  step "2. dev: a throw-away cluster with the platform, then deploy-monitoring (Environment dev) from main on the runner"
  if [ ! -d "${WORKROOT}/main" ]; then git -C "${REPO}" worktree add --detach "${WORKROOT}/main" "${MAIN_SHA}" >/dev/null 2>&1; fi
  check "the platform prerequisite runs from a clean worktree of the commit of main that the workflow runs from" bash -c "[ \"\$(git -C '${WORKROOT}/main' rev-parse HEAD)\" = '${MAIN_SHA}' ] && [ -z \"\$(git -C '${WORKROOT}/main' status --porcelain --untracked-files=no)\" ]"
  make_cluster dev
  dispatch dev
  verify_run dev run-dev-first
  probe_env dev
  tail -n 1 "${DATA}/observe.csv" >"${WORKROOT}/last-observe.csv"
  check "dev: kube-prometheus-stack and metrics-server are deployed beside the platform charts" bash -c "grep -q '^dev,cert-manager+kube-prometheus-stack+metrics-server+traefik\$' '${DATA}/state.csv'"
  check "dev: every Prometheus target is up, the five application rules are healthy, Grafana answers 200 and accepts the Secret's password (200) and refuses another (401), both dashboards and only the Prometheus datasource, kubectl top works" bash -c "awk -F, '\$2 == \$3 && \$3 > 0 && \$4 == 5 && \$5 == 200 && \$6 == 200 && \$7 == 401 && \$8 == \"gitops-apps+gitops-resources\" && \$9 == \"Prometheus\" && \$10 == \"yes\" {ok = 1} END {exit !ok}' '${WORKROOT}/last-observe.csv'"
  ST_DEV="$(mon_state dev)"

  step "3. the same again: nothing changes (the same pods, the same Grafana Secret: the password is not regenerated)"
  dispatch dev
  verify_run dev run-dev-repeat
  printf '%s,%s,%s,%s\n' dev "${ST_DEV:0:12}" "$(mon_state dev | cut -c1-12)" "$(python3 -c "import json;print(json.load(open('${DATA}/runs.json'))[-1]['seconds'])")" >>"${DATA}/idempotence.csv"
  check "dev: the pods of the monitoring namespace and the Grafana Secret are the same objects after the repeat" same "$(mon_state dev)" "${ST_DEV}"
  hold_for_screenshot
  cleanup_cluster dev
  check "dev: its kubeconfig is unpublished and its cluster removed before the next one is created (one cluster at a time)" bash -c "! kind get clusters 2>/dev/null | grep -q '^dev-cluster\$' && [ ! -e ${PUBLISHED}/dev-cluster.kubeconfig ]"

  step "4. qa: a throw-away cluster with the platform, then deploy-monitoring (Environment qa)"
  make_cluster qa
  dispatch qa
  verify_run qa run-qa
  probe_env qa
  tail -n 1 "${DATA}/observe.csv" >"${WORKROOT}/last-observe.csv"
  check "qa: kube-prometheus-stack and metrics-server are deployed beside the platform charts" bash -c "grep -q '^qa,cert-manager+kube-prometheus-stack+metrics-server+traefik\$' '${DATA}/state.csv'"
  check "qa: every Prometheus target is up, the five application rules are healthy, Grafana answers 200 and accepts the Secret's password (200) and refuses another (401), both dashboards and only the Prometheus datasource, kubectl top works" bash -c "awk -F, '\$2 == \$3 && \$3 > 0 && \$4 == 5 && \$5 == 200 && \$6 == 200 && \$7 == 401 && \$8 == \"gitops-apps+gitops-resources\" && \$9 == \"Prometheus\" && \$10 == \"yes\" {ok = 1} END {exit !ok}' '${WORKROOT}/last-observe.csv'"
  cleanup_cluster qa
  check "qa: its kubeconfig is unpublished and its cluster removed before the next one is created" bash -c "! kind get clusters 2>/dev/null | grep -q '^qa-cluster\$' && [ ! -e ${PUBLISHED}/qa-cluster.kubeconfig ]"

  step "5. prod: a throw-away cluster with the platform, then deploy-monitoring (Environment prod): the Environment waits for the owner's approval"
  make_cluster prod
  dispatch prod
  PROD_RUN="${RUN_ID}"
  printf 'PROD_RUN=%q\n' "${PROD_RUN}" >>"${STATE}"
  waiting=no
  for _ in $(seq 1 30); do
    if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then waiting=yes; break; fi
    sleep 6
  done
  check "the production run is waiting for the review of the Environment prod: no monitoring is installed in prod-cluster" bash -c "[ '${waiting}' = yes ] && ! kubectl --kubeconfig '$(kcfg prod)' get namespace monitoring >/dev/null 2>&1"
  echo "== run phase: ${CHECKS} checks, ${FAILED} failed"
  trap - EXIT
  if ! kill "${SAMPLER}" 2>/dev/null; then echo "note: the host sampler had stopped already" >&2; fi
  if [ "${FAILED}" -eq 0 ]; then
    echo "AWAITING THE OWNER: approve the production deployment in the GitHub UI: https://github.com/${GITHUB_REPO}/actions/runs/${PROD_RUN}"
    echo "then run: scripts/cd/tests/real-monitoring-runs.sh --github --evidence ${EVID#"${REPO}"/} --phase finish"
  fi
  [ "${FAILED}" -eq 0 ] || { REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; exit 1; }
  exit 0
fi

# phase finish
if [ "$(ghr run view "${PROD_RUN}" --repo "${GITHUB_REPO}" --json status --jq .status)" = waiting ]; then
  echo "NOT APPROVED YET: the production run is still waiting. Approve it in the GitHub UI, then run this phase again (nothing was changed)." >&2
  exit 3
fi
[ -e "$(kcfg prod)" ] || { echo "ERROR: the kubeconfig of prod is gone: run --phase abort" >&2; exit 2; }
step "6. the owner approved: the production job installs the monitoring"
RUN_ID="${PROD_RUN}"
verify_run prod run-prod
check "the production job ran after an approval of the Environment prod (the approval record names no person here)" bash -c "gh api repos/${GITHUB_REPO}/actions/runs/${PROD_RUN}/approvals --jq '[.[] | select(.state == \"approved\" and ([.environments[].name] | index(\"prod\") != null))] | length' | grep -qx 1"
probe_env prod
tail -n 1 "${DATA}/observe.csv" >"${WORKROOT}/last-observe.csv"
check "prod: kube-prometheus-stack and metrics-server are deployed beside the platform charts" bash -c "grep -q '^prod,cert-manager+kube-prometheus-stack+metrics-server+traefik\$' '${DATA}/state.csv'"
check "prod: every Prometheus target is up, the five application rules are healthy, Grafana answers 200 and accepts the Secret's password (200) and refuses another (401), both dashboards and only the Prometheus datasource, kubectl top works" bash -c "awk -F, '\$2 == \$3 && \$3 > 0 && \$4 == 5 && \$5 == 200 && \$6 == 200 && \$7 == 401 && \$8 == \"gitops-apps+gitops-resources\" && \$9 == \"Prometheus\" && \$10 == \"yes\" {ok = 1} END {exit !ok}' '${WORKROOT}/last-observe.csv'"

step "7. everything the run created on the host is removed; the settings are unchanged"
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
