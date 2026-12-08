#!/usr/bin/env bash
# Lifecycle test for kind/setup-kind.sh and kind/teardown-kind.sh (spec 002, user stories 1-3).
#
#   kind/tests/lifecycle.sh [--all] [--evidence DIR] [--settle SECONDS] [--other DIR]
#     default: dev-cluster only (CI); --all: dev, qa and prod
#     --evidence DIR   also write thesis evidence into DIR (transcript, checks, timings, resources, host memory, container IDs,
#                      environment manifest, generated tables, terminal screenshots, SHA256SUMS); see docs/evidence.md
#     --settle N       with --evidence: wait N seconds after creation and sample resources again (idle footprint)
#     --other DIR      with --evidence: the other scenario repository, for its commit in the environment manifest
#
# Flow: decoy cluster -> create from zero -> idempotent re-run -> broken and mismatching cluster detected ->
#       --force -> kubeconfig re-export -> teardown (decoy survives) -> busy port refused -> re-create -> teardown.
# Needs Docker and the pinned tools (scripts/ci/install-tools.sh smoke). It refuses to run when a cluster of the
# tested names already exists, because it would delete it.
#
# Safety (constitution IX): the scripts under test run with a SANDBOX HOME that holds a seeded fake kubeconfig, and with
# KUBECONFIG unset, so even a script that ignores the rules cannot reach the user's real ~/.kube/config. The test
# asserts that the sandbox kubeconfig and the real one are both byte-identical afterwards. It also refuses to start
# unless kind/tests/static-checks.sh passes, which rejects use-context, sudo and missing --kubeconfig.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=/dev/null
. "${REPO}/versions.env"
export PATH="${REPO}/.tools/bin:${PATH}"

ENVS=(dev)
EVID=""
SETTLE=0
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --all) ENVS=(dev qa prod); shift ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --settle) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --settle SECONDS" >&2; exit 2; }; SETTLE="$2"; shift 2 ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--all] [--evidence DIR] [--settle SECONDS] [--other DIR]" >&2; exit 2 ;;
  esac
done
E1="${ENVS[0]}"

# With --evidence the whole run is also written to DIR/lifecycle.log. The child does the work; this wrapper then renders
# the terminal screenshots from the finished log and records SHA-256 sums of every evidence file.
if [ -n "${EVID}" ] && [ -z "${LIFECYCLE_CHILD:-}" ]; then
  # Rule 2 of docs/evidence.md: evidence comes from a clean committed tree, so the manifest can say tracked_files_modified=false.
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  # Only files this script generates are replaced; hand-written files (figure-map.md, screenshots/README.md, ci/) stay.
  rm -f "${EVID}/lifecycle.log" "${EVID}/checks.tsv" "${EVID}/timings.csv" "${EVID}/resources.csv" "${EVID}/host.csv" \
    "${EVID}/containers.tsv" "${EVID}/tables.md" "${EVID}/SHA256SUMS" "${EVID}"/screenshots/lifecycle-*.png
  args=()
  if [ "${#ENVS[@]}" -gt 1 ]; then args+=(--all); fi
  args+=(--evidence "${EVID}" --settle "${SETTLE}")
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  LIFECYCLE_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/lifecycle.log"
  rc="${PIPESTATUS[0]}"
  set -e
  if python3 -c 'import PIL' 2>/dev/null; then
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/lifecycle.log" "${EVID}/screenshots/lifecycle" \
      --title "kind/tests/lifecycle.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi
SETUP="${REPO}/kind/setup-kind.sh"
TEARDOWN="${REPO}/kind/teardown-kind.sh"
DECOY="lifecycle-decoy"
DECOY_PORT=6470

for t in kind kubectl docker python3; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh smoke)" >&2; exit 2; }
done
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: the scripts do not pass kind/tests/static-checks.sh, so they could modify ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
for e in "${ENVS[@]}"; do
  if cluster_exists "${e}-cluster"; then
    echo "ERROR: ${e}-cluster already exists; this test starts from zero and would delete it. Run kind/teardown-kind.sh first." >&2
    exit 2
  fi
done

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/lifecycle.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"

if [ -n "${EVID}" ]; then
  printf 'step\tcheck\tresult\n' >"${EVID}/checks.tsv"
  echo 'phase,environment,seconds' >"${EVID}/timings.csv"
  echo 'sample,environment,node,cpu_percent,mem_mib,pids' >"${EVID}/resources.csv"
  echo 'phase,mem_available_mib,load1' >"${EVID}/host.csv"
  echo 'phase,environment,container_ids' >"${EVID}/containers.tsv"
fi

# Sandbox: from here on HOME is a throw-away directory with a fake "user" kubeconfig (decoy of the real ~/.kube/config).
REAL_KUBECONFIG="${HOME}/.kube/config"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
export DOCKER_CONFIG="${DOCKER_CONFIG:-${HOME}/.docker}"
export HOME="${TMP}/home"
unset KUBECONFIG
mkdir -p "${HOME}/.kube"
cat >"${HOME}/.kube/config" <<'EOF'
apiVersion: v1
kind: Config
current-context: fake-aks-prod
clusters:
- name: fake-aks-prod
  cluster:
    server: https://fake-aks-prod.invalid:443
contexts:
- name: fake-aks-prod
  context:
    cluster: fake-aks-prod
    user: fake-user
users:
- name: fake-user
  user: {}
EOF
chmod 600 "${HOME}/.kube/config"
CHECKS=0
FAILED=0
OWNED=0
LISTENER_PID=""

STEP=""
step() { STEP="$1"; echo "-- $1"; }
check() {
  local desc="$1" result=ok; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else result=FAIL; echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
  if [ -n "${EVID}" ]; then printf '%s\t%s\t%s\n' "${STEP}" "${desc}" "${result}" >>"${EVID}/checks.tsv"; fi
}

# ---- evidence recorders (no-ops without --evidence); every value comes from the tools under test or from docker/proc
record_elapsed() { # PHASE: "elapsed=<n>s" of every RESULT line of the last run, from the scripts themselves
  [ -n "${EVID}" ] || return 0
  local line env secs
  while IFS= read -r line; do
    env="$(sed -E 's/^RESULT ([a-z]+)-cluster.*/\1/' <<<"${line}")"
    secs="$(sed -E 's/.*elapsed=([0-9]+)s.*/\1/' <<<"${line}")"
    printf '%s,%s,%s\n' "$1" "${env}" "${secs}" >>"${EVID}/timings.csv"
  done < <(grep '^RESULT ' "${OUT}")
}
host_sample() { # PHASE
  [ -n "${EVID}" ] || return 0
  printf '%s,%s,%s\n' "$1" "$(awk '/^MemAvailable/ {printf "%d", $2 / 1024}' /proc/meminfo)" "$(cut -d' ' -f1 /proc/loadavg)" >>"${EVID}/host.csv"
}
resource_sample() { # PHASE: per node container of the tested clusters (decoy excluded)
  [ -n "${EVID}" ] || return 0
  local e cids
  for e in "${ENVS[@]}"; do
    mapfile -t cids < <(docker ps -q --filter "label=io.x-k8s.kind.cluster=${e}-cluster")
    [ "${#cids[@]}" -gt 0 ] || continue
    docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.PIDs}}' "${cids[@]}" |
      awk -F, -v phase="$1" -v env="${e}" '{ m = $3; sub(/ .*/, "", m); v = m + 0
        if (m ~ /GiB/) v *= 1024; else if (m ~ /KiB/) v /= 1024; else if (m ~ /B$/ && m !~ /MiB/) v /= 1048576
        cpu = $2; sub(/%/, "", cpu); printf "%s,%s,%s,%s,%.1f,%s\n", phase, env, $1, cpu, v, $4 }' >>"${EVID}/resources.csv"
  done
}
record_ids() { # PHASE: short container IDs per cluster (idempotency evidence)
  [ -n "${EVID}" ] || return 0
  local e
  for e in "${ENVS[@]}"; do
    printf '%s,%s,%s\n' "$1" "${e}" "$(docker ps -aq --filter "label=io.x-k8s.kind.cluster=${e}-cluster" | sort | tr '\n' '|')" >>"${EVID}/containers.tsv"
  done
}

kc() { echo "${KIND_KUBECONFIG_DIR}/${1}-cluster.kubeconfig"; }
kube_sha() { if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d' ' -f1; else echo absent; fi; }
current_ctx() { kubectl config current-context 2>/dev/null || echo none; }
ids() { docker ps -aq --no-trunc --filter "label=io.x-k8s.kind.cluster=${1}-cluster" | sort | tr '\n' ' '; }
mode600() { [ "$(stat -c %a "$1")" = 600 ]; }
ready_nodes() { kubectl --kubeconfig "$(kc "$1")" get nodes --no-headers 2>/dev/null | awk '$2=="Ready"{n++} END{print n+0}'; }
all_ready() { [ "$(ready_nodes "$1")" = 3 ]; }
kubelets_match() { [ "$(kubectl --kubeconfig "$(kc "$1")" get nodes -o jsonpath='{range .items[*]}{.status.nodeInfo.kubeletVersion}{"\n"}{end}' | sort -u)" = "v${KUBERNETES_VERSION}" ]; }
node_images_match() { local c; for c in $(docker ps -aq --filter "label=io.x-k8s.kind.cluster=${1}-cluster"); do [ "$(docker inspect --format '{{.Config.Image}}' "${c}")" = "${KIND_NODE_IMAGE}" ] || return 1; done; }
three_containers() { [ "$(docker ps -aq --filter "label=io.x-k8s.kind.cluster=${1}-cluster" | wc -l)" = 3 ]; }
no_containers() { [ -z "$(docker ps -aq --filter "label=io.x-k8s.kind.cluster=${1}-cluster")" ]; }
loopback_server() { [[ "$(kubectl --kubeconfig "$(kc "$1")" config view --minify -o jsonpath='{.clusters[0].cluster.server}')" == "https://127.0.0.1:"* ]]; }
decoy_running() { [ "$(docker inspect --format '{{.State.Running}}' "${DECOY}-control-plane" 2>/dev/null)" = true ]; }
same() { [ "$1" = "$2" ]; }
differs() { [ "$1" != "$2" ]; }
wait_until() { local t="$1"; shift; local i; for ((i = 0; i < t; i += 3)); do if "$@" >/dev/null 2>&1; then return 0; fi; sleep 3; done; return 1; }
api_port() { case "$1" in dev) echo 6443 ;; qa) echo 6444 ;; prod) echo 6445 ;; esac; }

LOGN=0
RC=0
OUT=""
run() {
  LOGN=$((LOGN + 1))
  RC=0
  "$@" >"${TMP}/run-${LOGN}.log" 2>&1 || RC=$?
  OUT="${TMP}/run-${LOGN}.log"
}
out_has() { grep -qE "$1" "${OUT}"; }

# The listener only exists to occupy a port; its exit status is irrelevant.
stop_listener() {
  if [ -n "${LISTENER_PID}" ] && kill -0 "${LISTENER_PID}" 2>/dev/null; then
    kill "${LISTENER_PID}"
    if wait "${LISTENER_PID}" 2>/dev/null; then :; fi
  fi
  LISTENER_PID=""
}

cleanup() {
  local rc=$?
  stop_listener
  if [ "${OWNED}" = 1 ] && [ -x "${TEARDOWN}" ]; then
    "${TEARDOWN}" "${ENVS[@]}" >"${TMP}/cleanup-teardown.log" 2>&1 || { echo "WARNING: cleanup teardown failed, see ${TMP}/cleanup-teardown.log" >&2; rc=1; }
  fi
  if cluster_exists "${DECOY}"; then
    kind delete cluster --name "${DECOY}" --kubeconfig "${TMP}/decoy.kubeconfig" >/dev/null 2>&1 || { echo "WARNING: could not delete ${DECOY}" >&2; rc=1; }
  fi
  if [ "${rc}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

echo "== lifecycle test for: ${ENVS[*]} (kind $(kind version | awk '{print $2}'), node image ${KIND_NODE_IMAGE%%@*})"

host_sample "baseline-before-decoy"
step "1. decoy cluster (must survive everything below)"
cat >"${TMP}/decoy.yaml" <<EOF
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
networking:
  apiServerAddress: "127.0.0.1"
  apiServerPort: ${DECOY_PORT}
EOF
kind create cluster --name "${DECOY}" --kubeconfig "${TMP}/decoy.kubeconfig" --config "${TMP}/decoy.yaml" --image "${KIND_NODE_IMAGE}" --wait 180s >"${TMP}/decoy.log" 2>&1
check "decoy cluster is running" decoy_running
host_sample "decoy-up"

KUBE_BEFORE="$(kube_sha)"
CTX_BEFORE="$(current_ctx)"

step "2. create from zero"
OWNED=1
START="$(date +%s)"
run "${SETUP}"  "${ENVS[@]}"
ELAPSED=$(( $(date +%s) - START ))
check "setup exits 0 (took ${ELAPSED}s)" same "${RC}" 0
[ "${RC}" = 0 ] || { echo "---- setup output"; tail -30 "${OUT}"; }
for e in "${ENVS[@]}"; do
  check "${e}: result line says created" out_has "^RESULT ${e}-cluster created"
  check "${e}: kubeconfig exists with mode 600" mode600 "$(kc "${e}")"
  check "${e}: API server is https://127.0.0.1:<port>" loopback_server "${e}"
  check "${e}: API port is $(api_port "${e}")" bash -c "grep -q '127.0.0.1:$(api_port "${e}")' '$(kc "${e}")'"
  check "${e}: three node containers" three_containers "${e}"
  check "${e}: three nodes Ready" all_ready "${e}"
  check "${e}: every kubelet is v${KUBERNETES_VERSION}" kubelets_match "${e}"
  check "${e}: every node container runs the pinned image" node_images_match "${e}"
done
CIDS=()
for e in "${ENVS[@]}"; do
  mapfile -t one < <(docker ps -q --filter "label=io.x-k8s.kind.cluster=${e}-cluster")
  CIDS+=("${one[@]}")
done
MEM="$(docker stats --no-stream --format '{{.MemUsage}}' "${CIDS[@]}" | awk '{v=$1; if (v ~ /GiB/) {sub(/GiB/,"",v); t+=v*1024} else if (v ~ /MiB/) {sub(/MiB/,"",v); t+=v} else if (v ~ /KiB/) {sub(/KiB/,"",v); t+=v/1024}} END {printf "%.0f", t}')"
echo "MEASURE clusters=${#ENVS[@]} nodes=$((3 * ${#ENVS[@]})) seconds=${ELAPSED} node_memory_mib=${MEM}"
record_elapsed "create-from-zero"
resource_sample "after-create"
host_sample "after-create"
record_ids "after-create"
if [ -n "${EVID}" ] && [ "${SETTLE}" -gt 0 ]; then
  echo "settling for ${SETTLE}s to sample the idle footprint"
  sleep "${SETTLE}"
  resource_sample "settled-${SETTLE}s"
  host_sample "settled-${SETTLE}s"
fi

step "3. idempotent re-run"
declare -A BEFORE
for e in "${ENVS[@]}"; do BEFORE[$e]="$(ids "${e}")"; done
run "${SETUP}" "${ENVS[@]}"
record_elapsed "rerun-unchanged"
record_ids "after-rerun"
check "re-run exits 0" same "${RC}" 0
for e in "${ENVS[@]}"; do
  check "${e}: result line says unchanged" out_has "^RESULT ${e}-cluster unchanged"
  check "${e}: container IDs identical" same "${BEFORE[$e]}" "$(ids "${e}")"
done
run "${SETUP}" --verify "${ENVS[@]}"
check "--verify exits 0 on healthy clusters" same "${RC}" 0

step "4. broken and mismatching clusters are reported, not skipped"
docker stop "${E1}-cluster-worker2" >/dev/null
run "${SETUP}" "${E1}"
check "stopped node: setup exits 1" same "${RC}" 1
check "stopped node: message names the node" out_has "worker2"
check "stopped node: nothing was changed" same "${BEFORE[$E1]}" "$(ids "${E1}")"
docker start "${E1}-cluster-worker2" >/dev/null
check "node becomes Ready again" wait_until 180 all_ready "${E1}"
sed -E "s/^(KIND_NODE_IMAGE=.*@sha256:)[0-9a-f]{8}/\1deadbeef/" "${REPO}/versions.env" >"${TMP}/versions-other-digest.env"
KIND_VERSIONS_FILE="${TMP}/versions-other-digest.env" run "${SETUP}" "${E1}"
check "other node image pinned: setup exits 1" same "${RC}" 1
check "other node image pinned: message says node image" out_has "node image"
check "other node image pinned: nothing was changed" same "${BEFORE[$E1]}" "$(ids "${E1}")"
sed -E "s/^KUBERNETES_VERSION=.*/KUBERNETES_VERSION=1.31.0/" "${REPO}/versions.env" >"${TMP}/versions-other-k8s.env"
KIND_VERSIONS_FILE="${TMP}/versions-other-k8s.env" run "${SETUP}" "${E1}"
check "other Kubernetes version pinned: setup exits 1" same "${RC}" 1
check "other Kubernetes version pinned: message names kubelet" out_has "kubelet"
run "${SETUP}" "${E1}"
check "after repair: setup exits 0 and reports unchanged" bash -c "[ ${RC} = 0 ] && grep -qE '^RESULT ${E1}-cluster unchanged' '${OUT}'"

step "5. --force recreates only the named environment"
run "${SETUP}" --force "${E1}"
record_elapsed "force-recreate"
record_ids "after-force"
check "--force exits 0" same "${RC}" 0
check "${E1}: result line says recreated" out_has "^RESULT ${E1}-cluster recreated"
check "${E1}: containers were replaced" differs "${BEFORE[$E1]}" "$(ids "${E1}")"
check "${E1}: three nodes Ready" all_ready "${E1}"
for e in "${ENVS[@]:1}"; do check "${e}: untouched by --force of ${E1}" same "${BEFORE[$e]}" "$(ids "${e}")"; done
BEFORE[$E1]="$(ids "${E1}")"

step "6. deleted kubeconfig is re-exported without re-creating the cluster"
rm -f "$(kc "${E1}")"
run "${SETUP}" "${E1}"
record_elapsed "kubeconfig-restore"
record_ids "after-kubeconfig-restore"
check "setup exits 0" same "${RC}" 0
check "result line says kubeconfig-restored" out_has "^RESULT ${E1}-cluster kubeconfig-restored"
check "kubeconfig is back with mode 600" mode600 "$(kc "${E1}")"
check "container IDs identical" same "${BEFORE[$E1]}" "$(ids "${E1}")"

step "7. teardown removes only the experiment clusters"
run "${TEARDOWN}" girus
check "teardown of an unknown name exits 2" same "${RC}" 2
run "${TEARDOWN}" "${ENVS[@]}"
record_elapsed "teardown"
host_sample "after-teardown"
check "teardown exits 0" same "${RC}" 0
for e in "${ENVS[@]}"; do
  check "${e}: no container left" no_containers "${e}"
  check "${e}: kubeconfig removed" bash -c "[ ! -e '$(kc "${e}")' ]"
  check "${e}: result line says deleted" out_has "^RESULT ${e}-cluster deleted"
done
check "decoy cluster is still running" decoy_running
run "${TEARDOWN}" "${ENVS[@]}"
check "teardown with nothing to delete exits 0" same "${RC}" 0
check "the user kubeconfig (sandbox HOME/.kube/config) is byte-identical" same "${KUBE_BEFORE}" "$(kube_sha)"
check "the real ~/.kube/config is byte-identical" same "${REAL_SHA_BEFORE}" "$(real_sha)"

step "8. pre-flight failures are refused before anything is created (exit 2)"
python3 -c "
import socket, time
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('127.0.0.1', $(api_port "${E1}"))); s.listen(); time.sleep(120)" &
LISTENER_PID=$!
sleep 1
run "${SETUP}" "${E1}"
check "busy API port: setup exits 2" same "${RC}" 2
check "busy API port: message names the port" out_has "$(api_port "${E1}")"
check "busy API port: no container was created" no_containers "${E1}"
stop_listener
run env DOCKER_HOST=tcp://127.0.0.1:2375 "${SETUP}" "${E1}"
check "remote Docker endpoint: setup exits 2" same "${RC}" 2
check "remote Docker endpoint: message says not a local socket" out_has "not a local socket"
check "remote Docker endpoint: no container was created" no_containers "${E1}"
run env KIND_KUBECONFIG_DIR=/proc/lifecycle-cannot-create/kube "${SETUP}" "${E1}"
check "unwritable kubeconfig directory: setup exits 2" same "${RC}" 2
check "unwritable kubeconfig directory: message says cannot create" out_has "cannot create"
check "unwritable kubeconfig directory: no container was created" no_containers "${E1}"
sed -E "s/^KIND_VERSION=.*/KIND_VERSION=0.99.0/" "${REPO}/versions.env" >"${TMP}/versions-other-kind.env"
KIND_VERSIONS_FILE="${TMP}/versions-other-kind.env" run "${SETUP}" "${E1}"
check "kind at another version than the pin: setup exits 2" same "${RC}" 2
check "kind at another version than the pin: message names the pin" out_has "kind is not v0.99.0"
check "kind at another version than the pin: no container was created" no_containers "${E1}"

step "9. a cluster that fails verification right after creation is removed (or kept on request)"
KIND_VERSIONS_FILE="${TMP}/versions-other-k8s.env" run "${SETUP}" "${E1}"
check "failed verification: setup exits 1" same "${RC}" 1
check "failed verification: message names the kubelet" out_has "kubelet"
check "failed verification: the half-created cluster was deleted" no_containers "${E1}"
check "failed verification: no kubeconfig left behind" bash -c "[ ! -e '$(kc "${E1}")' ]"
KIND_KEEP_ON_FAILURE=1 KIND_VERSIONS_FILE="${TMP}/versions-other-k8s.env" run "${SETUP}" "${E1}"
check "KIND_KEEP_ON_FAILURE=1: setup exits 1" same "${RC}" 1
check "KIND_KEEP_ON_FAILURE=1: the cluster was kept for inspection" three_containers "${E1}"
run "${TEARDOWN}" "${E1}"
check "kept cluster is removed by teardown" no_containers "${E1}"

step "10. re-create from zero and tear down again"
run "${SETUP}" "${ENVS[@]}"
record_elapsed "recreate-from-zero"
check "re-create exits 0" same "${RC}" 0
for e in "${ENVS[@]}"; do check "${e}: three nodes Ready after re-create" all_ready "${e}"; done
run "${TEARDOWN}" "${ENVS[@]}"
record_elapsed "teardown-final"
check "final teardown exits 0" same "${RC}" 0
for e in "${ENVS[@]}"; do check "${e}: no container left" no_containers "${e}"; done
OWNED=0

step "11. the user's kubeconfig was never touched"
check "the user kubeconfig (sandbox HOME/.kube/config) is byte-identical" same "${KUBE_BEFORE}" "$(kube_sha)"
check "the real ~/.kube/config is byte-identical" same "${REAL_SHA_BEFORE}" "$(real_sha)"
check "current kubectl context is unchanged (${CTX_BEFORE})" same "${CTX_BEFORE}" "$(current_ctx)"
check "decoy cluster is still running" decoy_running

if [ -n "${EVID}" ]; then python3 "${REPO}/scripts/evidence/lifecycle_tables.py" "${EVID}"; fi
echo "== lifecycle: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
