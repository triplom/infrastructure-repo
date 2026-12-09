#!/usr/bin/env bash
# Pods in the KIND clusters pull every image anonymously; a missing tag ends in ImagePullBackOff (spec 003, user story 4).
#
#   scripts/images/tests/cluster-pull.sh [--json images.json] [--evidence DIR] [dev|qa|prod ...]     (default: dev)
#
# Creates the clusters with kind/setup-kind.sh (spec 002), runs one pod per image of scripts/images/images.tsv WITHOUT imagePullSecrets,
# records the pull duration (from the "Pulled" event) and the time to Ready, then runs a pod whose tag does not exist and requires
# ErrImagePull -> ImagePullBackOff without ever becoming Ready. Tears the clusters down. Tags come from images.json (CI) or from
# scripts/images/image-tag.sh. With --evidence DIR it writes cluster-pull.csv and cluster-pull-negative.csv there.
#
# Safety (constitution IX): the scripts run with a SANDBOX HOME holding a fake kubeconfig, KUBECONFIG unset, `--kubeconfig` everywhere; the
# test refuses to start unless kind/tests/static-checks.sh passes and when a cluster of the tested names already exists.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
# shellcheck source=/dev/null
. "${REPO}/versions.env"
# shellcheck source=../lib.sh
. "${REPO}/scripts/images/lib.sh"
export PATH="${REPO}/.tools/bin:${PATH}"

JSON=""
EVID=""
ENVS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --json) [ -f "${2:-}" ] || { echo "usage: --json FILE" >&2; exit 2; }; JSON="$(cd "$(dirname "$2")" && pwd)/$(basename "$2")"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    dev | qa | prod) ENVS+=("$1"); shift ;;
    *) echo "usage: $0 [--json images.json] [--evidence DIR] [dev|qa|prod ...]" >&2; exit 2 ;;
  esac
done
[ "${#ENVS[@]}" -gt 0 ] || ENVS=(dev)

for t in kind kubectl docker python3; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }; done
if ! SAFETY="$(bash "${REPO}/kind/tests/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: kind/tests/static-checks.sh fails, so the cluster scripts could touch ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -10 >&2
  exit 2
fi
existing="$(kind get clusters 2>/dev/null)" || existing=""
for e in "${ENVS[@]}"; do
  if grep -qx "${e}-cluster" <<<"${existing}"; then echo "ERROR: ${e}-cluster already exists; this test would delete it. Run kind/teardown-kind.sh first." >&2; exit 2; fi
done

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/clusterpull.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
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

OWNED=0
CHECKS=0
FAILED=0
POSITIVE="${TMP}/cluster-pull.csv"
NEGATIVE="${TMP}/cluster-pull-negative.csv"
echo 'environment,image,tag,result,pull_seconds,ready_seconds,image_bytes' >"${POSITIVE}"
echo 'environment,reference,first_reason,seconds_to_first_reason,final_reason,seconds_to_final_reason,ready' >"${NEGATIVE}"

cleanup() {
  local rc=$?
  if [ "${OWNED}" = 1 ]; then
    bash "${REPO}/kind/teardown-kind.sh" "${ENVS[@]}" >"${TMP}/teardown.log" 2>&1 || { echo "WARNING: teardown failed, see ${TMP}/teardown.log" >&2; rc=1; }
  fi
  if [ -n "${EVID}" ]; then cp "${POSITIVE}" "${NEGATIVE}" "${EVID}/" || rc=1; fi
  if [ "${rc}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

check() { # DESCRIPTION CMD...
  local desc="$1"; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
}
kc() { echo "${KIND_KUBECONFIG_DIR}/${1}-cluster.kubeconfig"; }
tag_of() {
  if [ -n "${JSON}" ]; then python3 -c "import json,sys; print([i['tag'] for i in json.load(open(sys.argv[1])) if i['name']==sys.argv[2]][0])" "${JSON}" "$1"
  else bash "${REPO}/scripts/images/image-tag.sh" "$1"; fi
}

probe_yaml() { # KIND -> container fields, indented to match the pod manifest below
  case "$1" in
    app) printf '    readinessProbe: {httpGet: {path: /health, port: 8080}, periodSeconds: 2}\n    ports: [{containerPort: 8080}]' ;;
    fpm) printf '    readinessProbe: {tcpSocket: {port: 9000}, periodSeconds: 2}\n    ports: [{containerPort: 9000}]' ;;
    nginx) printf '    readinessProbe: {httpGet: {path: /healthz, port: 8080}, periodSeconds: 2}\n    ports: [{containerPort: 8080}]' ;;
  esac
}

apply_pod() { # ENV NAME REF KIND
  kubectl --kubeconfig "$(kc "$1")" -n image-pull-test apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $2
  labels: {app.kubernetes.io/part-of: image-pull-test}
spec:
  restartPolicy: Never
  securityContext: {runAsNonRoot: true, seccompProfile: {type: RuntimeDefault}}
  containers:
  - name: main
    image: $3
    imagePullPolicy: Always
    securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}
$(probe_yaml "$4")
EOF
}

pod_facts() { # ENV NAME -> "pull_seconds ready_seconds image_bytes"
  kubectl --kubeconfig "$(kc "$1")" -n image-pull-test get pod "$2" -o json >"${TMP}/pod.json"
  kubectl --kubeconfig "$(kc "$1")" -n image-pull-test get events --field-selector "involvedObject.name=$2" -o json >"${TMP}/events.json"
  python3 - "${TMP}/pod.json" "${TMP}/events.json" <<'PY'
import json, re, sys, datetime
pod = json.load(open(sys.argv[1])); ev = json.load(open(sys.argv[2]))["items"]
def ts(s): return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
pull, size = "", ""
for e in ev:
    if e.get("reason") == "Pulled":
        m = re.search(r"in ([0-9.]+)(ms|s)\b", e.get("message", ""))
        if m: pull = f"{float(m.group(1)) / (1000 if m.group(2) == 'ms' else 1):.3f}"
        m = re.search(r"Image size: (\d+) bytes", e.get("message", ""))
        if m: size = m.group(1)
ready = ""
for c in pod["status"].get("conditions", []):
    if c["type"] == "Ready" and c["status"] == "True":
        ready = str(int((ts(c["lastTransitionTime"]) - ts(pod["metadata"]["creationTimestamp"])).total_seconds()))
print(pull or "-", ready or "-", size or "-")
PY
}

echo "== cluster pull test: ${ENVS[*]}"
echo "-- 1. create the clusters (spec 002 scripts)"
OWNED=1
if bash "${REPO}/kind/setup-kind.sh" "${ENVS[@]}" >"${TMP}/setup.log" 2>&1; then echo "ok   clusters created"; else echo "FAIL clusters created"; tail -20 "${TMP}/setup.log"; exit 1; fi

echo "-- 2. one pod per image, no pull secret"
for e in "${ENVS[@]}"; do
  kubectl --kubeconfig "$(kc "${e}")" create namespace image-pull-test >/dev/null
  rows=()
  while IFS=$'\t' read -r name _ctx kind; do rows+=("${name}:${kind}"); done < <(image_rows)
  for row in "${rows[@]}"; do
    name="${row%%:*}"; kind="${row##*:}"
    tag="$(tag_of "${name}")"
    ref="$(image_ref "${name}" "${tag}")"
    apply_pod "${e}" "pull-${name}" "${ref}" "${kind}"
  done
  for row in "${rows[@]}"; do
    name="${row%%:*}"
    tag="$(tag_of "${name}")"
    if kubectl --kubeconfig "$(kc "${e}")" -n image-pull-test wait --for=condition=Ready "pod/pull-${name}" --timeout=240s >/dev/null 2>&1; then result=ok; else result=FAIL; fi
    read -r pull ready size <<<"$(pod_facts "${e}" "pull-${name}")"
    printf '%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${name}" "${tag}" "${result}" "${pull}" "${ready}" "${size}" >>"${POSITIVE}"
    printf 'CPULL %s %s %s %s pull=%ss ready=%ss size=%s\n' "${e}" "${name}" "${tag}" "${result}" "${pull}" "${ready}" "${size}"
    check "${e}: ${name} pulled anonymously and Ready" test "${result}" = ok
    if [ "${result}" != ok ]; then kubectl --kubeconfig "$(kc "${e}")" -n image-pull-test describe pod "pull-${name}" 2>&1 | tail -12 | sed 's/^/    /'; fi
  done
  check "${e}: no pod uses imagePullSecrets" bash -c "! kubectl --kubeconfig '$(kc "${e}")' -n image-pull-test get pods -o json | grep -q imagePullSecrets"
done

echo "-- 3. a tag that does not exist ends in ImagePullBackOff and never becomes Ready"
for e in "${ENVS[@]}"; do
  missing="$(image_ref app1 sha-0000000)"
  apply_pod "${e}" pull-missing "${missing}" app
  first=""; first_s=""; final=""; final_s=""; start="${SECONDS}"
  while [ $((SECONDS - start)) -lt 150 ]; do
    reason="$(kubectl --kubeconfig "$(kc "${e}")" -n image-pull-test get pod pull-missing -o jsonpath='{.status.containerStatuses[0].state.waiting.reason}' 2>/dev/null)" || reason=""
    case "${reason}" in
      ErrImagePull) if [ -z "${first}" ]; then first="${reason}"; first_s=$((SECONDS - start)); fi ;;
      ImagePullBackOff) if [ -z "${first}" ]; then first="${reason}"; first_s=$((SECONDS - start)); fi; final="${reason}"; final_s=$((SECONDS - start)); break ;;
    esac
    sleep 1
  done
  ready="$(kubectl --kubeconfig "$(kc "${e}")" -n image-pull-test get pod pull-missing -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}' 2>/dev/null)" || ready=""
  printf '%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${missing}" "${first:--}" "${first_s:--}" "${final:--}" "${final_s:--}" "${ready:-False}" >>"${NEGATIVE}"
  printf 'CNEG %s %s first=%s(%ss) final=%s(%ss) ready=%s\n' "${e}" "${missing}" "${first:--}" "${first_s:--}" "${final:--}" "${final_s:--}" "${ready:-False}"
  check "${e}: the missing tag shows ErrImagePull first" test "${first}" = ErrImagePull
  check "${e}: the missing tag ends in ImagePullBackOff" test "${final}" = ImagePullBackOff
  check "${e}: the pod with the missing tag is never Ready" test "${ready:-False}" != True
done

echo "-- 4. tear down and check the user's kubeconfig"
bash "${REPO}/kind/teardown-kind.sh" "${ENVS[@]}" >"${TMP}/teardown.log" 2>&1 && OWNED=0
check "clusters deleted" test "${OWNED}" = 0
check "the real ~/.kube/config is byte-identical" test "${REAL_SHA_BEFORE}" = "$(
  if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi
)"

echo "== cluster pull: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
