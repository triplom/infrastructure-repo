#!/usr/bin/env bash
# Shared helpers of scripts/cd/*.sh (spec 005). Sourced, never executed.
#
# Safety (constitution principles V and IX): every kubectl call names its kubeconfig file explicitly (kc); the user's default kubeconfig, the KUBECONFIG
# variable and the current context are never read, written or switched; the kubeconfig of an environment must name exactly the cluster of that environment.

if [ -n "${CD_LIB_LOADED:-}" ]; then
  return 0
fi
CD_LIB_LOADED=1

log() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

kc() { kubectl --kubeconfig "${KUBECONFIG_FILE}" --request-timeout=120s "$@"; }

# check_kubeconfig ENV FILE: sets KUBECONFIG_FILE and CLUSTER_NAME; exit 2 unless the file is readable, names kind-<ENV>-cluster and points at a loopback API server
check_kubeconfig() {
  local ENV_NAME="$1" file="$2" server
  [ -n "${file}" ] || file="${CD_KUBECONFIG_DIR:-/srv/gh-runner/kubeconfig}/${ENV_NAME}-cluster.kubeconfig"
  [ -r "${file}" ] || die 2 "the kubeconfig ${file} is not readable (the owner publishes it after every cluster (re-)creation: runner/publish-kubeconfigs.sh)"
  KUBECONFIG_FILE="${file}"
  CLUSTER_NAME="$(kc config view --minify -o jsonpath='{.clusters[0].name}')" || die 2 "the kubeconfig ${file} cannot be read by kubectl"
  [ "${CLUSTER_NAME}" = "kind-${ENV_NAME}-cluster" ] || die 2 "the kubeconfig $(basename "${file}") names the cluster '${CLUSTER_NAME}', not kind-${ENV_NAME}-cluster: refusing to apply ${ENV_NAME} to another cluster"
  server="$(kc config view --minify -o jsonpath='{.clusters[0].cluster.server}')" || die 2 "the kubeconfig ${file} has no API server"
  case "${server}" in
    https://127.0.0.1:* | https://localhost:* | https://\[::1\]:*) ;;
    *) die 2 "the API server '${server}' of $(basename "${file}") is not loopback (the experiment clusters listen on loopback only)" ;;
  esac
}

# check_published BRANCH: exit 2 unless the tracked tree is clean and HEAD is contained in origin/BRANCH (nothing is applied that is not committed and published)
check_published() {
  local BRANCH="$1"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || die 2 "the checkout is not clean: nothing is applied that is not committed"
  git fetch -q origin "${BRANCH}" 2>/dev/null || die 2 "origin/${BRANCH} cannot be fetched (does the branch '${BRANCH}' exist on origin?)"
  git merge-base --is-ancestor HEAD "origin/${BRANCH}" || die 2 "HEAD $(git rev-parse --short HEAD) is not on origin/${BRANCH}: nothing is applied that is not published"
}

# helm_private DIR: Helm keeps its cache, config and data in DIR (no `helm repo add`, nothing in the home directory)
helm_private() {
  export HELM_CACHE_HOME="$1/helm/cache"
  export HELM_CONFIG_HOME="$1/helm/config"
  export HELM_DATA_HOME="$1/helm/data"
  mkdir -p "${HELM_CACHE_HOME}" "${HELM_CONFIG_HOME}" "${HELM_DATA_HOME}" "$1/charts"
}

# verify_chart WORK NAME: download chart NAME (a chart of versions.env: <NAME in capitals>_CHART_VERSION, _REPO, _SHA256) into WORK/charts with `helm pull --repo` and refuse it
# (exit 1) unless its SHA-256 equals the pin; nothing is installed by this function
verify_chart() {
  local WORK="$1" NAME="$2" PREFIX VERSION REPO EXPECTED ACTUAL
  PREFIX="$(printf '%s' "${NAME}" | tr 'a-z-' 'A-Z_')"
  VERSION="${PREFIX}_CHART_VERSION"; VERSION="${!VERSION}"
  REPO="${PREFIX}_CHART_REPO"; REPO="${!REPO}"
  EXPECTED="${PREFIX}_CHART_SHA256"; EXPECTED="${!EXPECTED}"
  helm pull "${NAME}" --repo "${REPO}" --version "${VERSION}" --destination "${WORK}/charts" >/dev/null || die 1 "the chart ${NAME} ${VERSION} cannot be downloaded from ${REPO}"
  ACTUAL="$(sha256sum "${WORK}/charts/${NAME}-${VERSION}.tgz" | cut -d' ' -f1)"
  if [ "${ACTUAL}" != "${EXPECTED}" ]; then
    die 1 "the chart ${NAME} ${VERSION} downloaded from ${REPO} has SHA-256 ${ACTUAL}, the pin in versions.env is ${EXPECTED}: refusing it (nothing was installed)"
  fi
  log "CHART ${NAME} ${VERSION} sha256=${ACTUAL} (matches the pin)"
}
