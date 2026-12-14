#!/usr/bin/env bash
# apply-env.sh - apply the application manifests of ONE environment from a checked-out, published commit and wait for the rollouts (spec 005).
#
#   scripts/cd/apply-env.sh --env dev|qa|prod (--all | --app NAME [--app NAME ...]) [--kubeconfig FILE] [--rollout-timeout SECONDS]
#                           [--branch main] [--images images.json] [--verify-registry]
#
# Every application is applied into the namespace <app>-<env> (constitution VIII); objects that name another namespace are rejected by the API server.
# Sequence: pre-flight (tools, the cluster named by the kubeconfig is kind-<env>-cluster on loopback, a clean checkout whose HEAD is on origin/<branch>) ->
# kustomize build of every selected overlay and the immutable-image guard (only ghcr.io/triplom/<image>:sha-<7 hex> of images.tsv; --verify-registry asks the
# registry) -> the cluster must answer -> client dry run of every application -> create the missing namespaces -> server dry run of every application ->
# ONLY THEN server-side apply of every application -> rollout status of every workload with a timeout -> with --images, the digest of every running image
# must be the one the build reported. A failure before the apply leaves the objects of the cluster unchanged (at most an empty namespace was created).
# Nothing is pruned (objects removed from Git stay: decision D-2). Never `use-context`, never the user's kubeconfig, never `|| true`.
# Environment: CD_KUBECONFIG_DIR (default /srv/gh-runner/kubeconfig), CD_REGISTRY_EXISTS (registry check, for tests), IMAGE_REGISTRY (default ghcr.io/triplom).
# Exit codes: 0 applied and rolled out | 1 a step failed | 2 usage or refusal before any call to the cluster.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "${HERE}/lib.sh"

ENV_NAME="" ALL=0 APPS=() KUBECONFIG_FILE="" ROLLOUT_TIMEOUT=180 BRANCH=main IMAGES_JSON="" VERIFY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --env) ENV_NAME="${2:-}"; shift 2 ;;
    --all) ALL=1; shift ;;
    --app) APPS+=("${2:-}"); shift 2 ;;
    --kubeconfig) KUBECONFIG_FILE="${2:-}"; shift 2 ;;
    --rollout-timeout) ROLLOUT_TIMEOUT="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    --images) IMAGES_JSON="${2:-}"; shift 2 ;;
    --verify-registry) VERIFY=1; shift ;;
    -h | --help) sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done
case "${ENV_NAME}" in dev | qa | prod) ;; *) die 2 "--env must be dev, qa or prod (got '${ENV_NAME}')" ;; esac
if [ "${ALL}" = 1 ] && [ "${#APPS[@]}" -gt 0 ]; then die 2 "select the applications with --app NAME or --all, not both"; fi
if [ "${ALL}" = 0 ] && [ "${#APPS[@]}" -eq 0 ]; then die 2 "select the applications with --app NAME (repeatable) or --all"; fi
for a in "${APPS[@]}"; do [[ "${a}" =~ ^[a-z0-9][a-z0-9-]*$ ]] || die 2 "--app '${a}' is not an application name"; done
[[ "${ROLLOUT_TIMEOUT}" =~ ^[0-9]+$ ]] && [ "${ROLLOUT_TIMEOUT}" -ge 1 ] && [ "${ROLLOUT_TIMEOUT}" -le 3600 ] || die 2 "--rollout-timeout must be a number of seconds between 1 and 3600 (got '${ROLLOUT_TIMEOUT}')"
[[ "${BRANCH}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die 2 "--branch '${BRANCH}' is not a plain branch name"
if [ -n "${IMAGES_JSON}" ]; then [ -s "${IMAGES_JSON}" ] || die 2 "--images ${IMAGES_JSON} is missing or empty"; fi
for t in kubectl kustomize git python3; do command -v "${t}" >/dev/null || die 2 "${t} not found (scripts/ci/install-tools.sh smoke)"; done

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die 2 "run inside a git checkout of the repository"
cd "${REPO_ROOT}"
check_published "${BRANCH}"
COMMIT="$(git rev-parse HEAD)"
check_kubeconfig "${ENV_NAME}" "${KUBECONFIG_FILE}"
log "COMMIT ${COMMIT}"
log "TARGET ${ENV_NAME} ${CLUSTER_NAME} kubeconfig=$(basename "${KUBECONFIG_FILE}")"

SEL=()
if [ "${ALL}" = 1 ]; then
  for d in apps/*/; do
    n="$(basename "${d}")"
    if [ -f "apps/${n}/overlays/${ENV_NAME}/kustomization.yaml" ]; then SEL+=("${n}"); fi
  done
else
  for n in "${APPS[@]}"; do
    [ -f "apps/${n}/overlays/${ENV_NAME}/kustomization.yaml" ] || die 2 "application '${n}' has no overlay for ${ENV_NAME} (apps/${n}/overlays/${ENV_NAME})"
    SEL+=("${n}")
  done
fi
[ "${#SEL[@]}" -gt 0 ] || die 2 "no application has an overlay for ${ENV_NAME}"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
REGISTRY="${IMAGE_REGISTRY:-ghcr.io/triplom}"
IMAGE_RE="^${REGISTRY//./\\.}/([a-z0-9-]+):sha-[0-9a-f]{7}$"
IMAGES_TSV="scripts/images/images.tsv"
REGISTRY_EXISTS="${CD_REGISTRY_EXISTS:-${HERE}/../images/registry-exists.sh}"

# 1. render every selected overlay and refuse any image that is not an immutable image of the list (before any call to the cluster)
REFS=()
for app in "${SEL[@]}"; do
  if ! kustomize build "apps/${app}/overlays/${ENV_NAME}" >"${WORK}/${app}.yaml" 2>"${WORK}/${app}.err"; then
    die 1 "kustomize build of apps/${app}/overlays/${ENV_NAME} failed: $(grep -v '^# Warning' "${WORK}/${app}.err" | head -3 | tr '\n' ' ')"
  fi
  while read -r ref; do
    [ -n "${ref}" ] || continue
    if [[ ! "${ref}" =~ ${IMAGE_RE} ]]; then die 2 "${app}: the image '${ref}' is not ${REGISTRY}/<image>:sha-<7 hex>: mutable and foreign images are never applied"; fi
    name="${BASH_REMATCH[1]}"
    awk -F'\t' -v n="${name}" '$1 == n {found = 1} END {exit !found}' "${IMAGES_TSV}" || die 2 "${app}: the image '${ref}' is not in ${IMAGES_TSV}"
    REFS+=("${ref}")
  done < <(awk '/^[[:space:]]+image:/ {print $2}' "${WORK}/${app}.yaml")
done
if [ "${VERIFY}" = 1 ]; then
  while read -r ref; do
    rc=0
    "${REGISTRY_EXISTS}" "${ref%%:*}" "${ref##*:}" >"${WORK}/registry.err" 2>&1 || rc=$?
    [ "${rc}" = 0 ] || die 1 "the image ${ref} does not exist in the registry or cannot be checked (registry-exists exit ${rc}: 1 = no such tag, 2 = registry not reachable, 3 = denied)"
  done < <(printf '%s\n' "${REFS[@]}" | sort -u | sed "s#^${REGISTRY}/##")
fi

# 2. the cluster must answer, then every application is validated before any application is applied
if ! kc --request-timeout=20s get --raw /readyz >"${WORK}/ready.out" 2>"${WORK}/ready.err"; then
  die 1 "the cluster ${CLUSTER_NAME} does not answer: $(head -3 "${WORK}/ready.err" | tr '\n' ' ')"
fi
for app in "${SEL[@]}"; do
  kc apply -n "${app}-${ENV_NAME}" --dry-run=client --validate=strict -f - <"${WORK}/${app}.yaml" >/dev/null 2>"${WORK}/${app}.client.err" ||
    die 1 "${app}: the manifests are invalid (client dry run): $(head -3 "${WORK}/${app}.client.err" | tr '\n' ' ')"
  # PHASE_A_END
done
for app in "${SEL[@]}"; do
  ns="${app}-${ENV_NAME}"
  kc get namespace "${ns}" -o name >/dev/null 2>&1 || kc create namespace "${ns}" >/dev/null
done
for app in "${SEL[@]}"; do
  kc apply -n "${app}-${ENV_NAME}" --server-side --dry-run=server --field-manager=push-cd --force-conflicts -f - -o json <"${WORK}/${app}.yaml" >"${WORK}/${app}.json" 2>"${WORK}/${app}.server.err" ||
    die 1 "${app}: the cluster rejects the manifests (server dry run): $(head -3 "${WORK}/${app}.server.err" | tr '\n' ' ')"
done
# every application is validated and nothing has been applied yet

# 3. apply (server side, one field manager); nothing is pruned
for app in "${SEL[@]}"; do
  kc apply -n "${app}-${ENV_NAME}" --server-side --field-manager=push-cd --force-conflicts -f - <"${WORK}/${app}.yaml" >"${WORK}/${app}.applied" 2>"${WORK}/${app}.apply.err" ||
    die 1 "${app}: the apply failed: $(head -3 "${WORK}/${app}.apply.err" | tr '\n' ' ')"
  while read -r line; do log "APPLIED ${app} ${line}"; done <"${WORK}/${app}.applied"
done

# 4. every workload must finish its rollout within the timeout
python3 - "${WORK}" "${SEL[@]}" >"${WORK}/workloads.tsv" <<'PYEOF'
import json, sys
work = sys.argv[1]
for app in sys.argv[2:]:
    for item in json.load(open(f"{work}/{app}.json"))["items"]:
        if item["kind"] in ("Deployment", "StatefulSet", "DaemonSet"):
            sel = ",".join(f"{k}={v}" for k, v in sorted(((item.get("spec") or {}).get("selector") or {}).get("matchLabels", {}).items()))
            images = " ".join(c["image"] for c in item["spec"]["template"]["spec"]["containers"])
            print("\t".join((app, item["kind"].lower(), item["metadata"]["name"], item["metadata"]["namespace"], sel, images)))
PYEOF
[ -s "${WORK}/workloads.tsv" ] || die 1 "the rendered manifests contain no workload to wait for"
while IFS=$'\t' read -r app kind name ns _ _; do
  t0="$(date +%s)"
  kc rollout status "${kind}/${name}" -n "${ns}" --timeout="${ROLLOUT_TIMEOUT}s" || die 1 "${app}: ${kind}/${name} in ${ns} did not finish its rollout within ${ROLLOUT_TIMEOUT}s"
  log "ROLLOUT ok ${kind}/${name} ${ns} $(($(date +%s) - t0))s"
done <"${WORK}/workloads.tsv"

# 5. what runs is what was built: the digest of every running image of a workload equals the one the build reported
if [ -n "${IMAGES_JSON}" ]; then
  while IFS=$'\t' read -r app kind name ns sel images; do
    kc get pods -n "${ns}" -l "${sel}" -o json >"${WORK}/${name}.pods.json" || die 1 "${app}: the pods of ${kind}/${name} could not be listed"
    python3 - "${IMAGES_JSON}" "${WORK}/${name}.pods.json" "${name}" ${images} <<'PYEOF' || die 1 "${app}: the running image of ${kind}/${name} is not the image that was built (digest)"
import json, sys
built = {i["ref"]: i["digest"] for i in json.load(open(sys.argv[1]))}
pods = [p for p in json.load(open(sys.argv[2]))["items"] if not p["metadata"].get("deletionTimestamp") and p["status"].get("phase") == "Running"]
name, refs, bad = sys.argv[3], sys.argv[4:], 0
for ref in refs:
    if ref not in built:
        continue
    seen = {(c["imageID"].rsplit("@", 1)[-1]) for p in pods for c in p["status"].get("containerStatuses", []) if c.get("image", "").rsplit("/", 1)[-1] == ref.rsplit("/", 1)[-1] or c.get("image") == ref}
    if not pods or seen != {built[ref]}:
        print(f"digest mismatch for {ref}: built {built[ref]}, running {sorted(seen)}", file=sys.stderr)
        bad = 1
    else:
        print(f"DIGEST ok {name} {ref} {built[ref][:19]}")
sys.exit(bad)
PYEOF
  done <"${WORK}/workloads.tsv"
fi
log "RESULT ok env=${ENV_NAME} commit=${COMMIT} apps=$(IFS=,; echo "${SEL[*]}")"
