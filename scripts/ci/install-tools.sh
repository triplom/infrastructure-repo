#!/usr/bin/env bash
# Install the pinned CI tools into <repo>/.tools (hermetic: SHA-256 verified, no sudo, nothing outside the repo).
#
#   scripts/ci/install-tools.sh                 # group "gates" (default)
#   scripts/ci/install-tools.sh smoke           # kubectl, kind, kustomize
#   scripts/ci/install-tools.sh all
#   scripts/ci/install-tools.sh shellcheck helm # individual tools
#
# Environment (used by the self-test): QG_VERSIONS_FILE, QG_TOOLS_DIR (must be inside the repository).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
VERSIONS="${QG_VERSIONS_FILE:-${REPO}/versions.env}"
TOOLS="${QG_TOOLS_DIR:-${REPO}/.tools}"

TOOLS="$(realpath -m "${TOOLS}")"
case "${TOOLS}/" in
  "${REPO}"/*) ;;
  *) echo "ERROR: tools directory '${TOOLS}' is outside the repository '${REPO}'" >&2; exit 2 ;;
esac
mkdir -p "${TOOLS}"
BIN="${TOOLS}/bin"
TMP="${TOOLS}/tmp"
STAMPS="${TOOLS}/.stamps"
mkdir -p "${BIN}" "${TMP}" "${STAMPS}"
trap 'rm -rf "${TMP}"' EXIT

# shellcheck source=/dev/null
. "${VERSIONS}"

GATES_GROUP="shellcheck actionlint kustomize kubeconform gitleaks helm yamllint"
SMOKE_GROUP="kubectl kind kustomize"

fetch_verified() { # url sha256 outfile
  local url="$1" sha="$2" out="$3"
  curl -fsSL --retry 3 --retry-delay 2 -o "${out}" "${url}"
  if ! echo "${sha}  ${out}" | sha256sum -c --status -; then
    echo "ERROR: SHA-256 mismatch for ${url}" >&2
    echo "  expected ${sha}" >&2
    echo "  actual   $(sha256sum "${out}" | cut -d' ' -f1)" >&2
    rm -f "${out}"
    return 1
  fi
}

installed_ok() { [ -f "${STAMPS}/$1" ] && [ "$(cat "${STAMPS}/$1")" = "$2" ] && [ -e "${BIN}/$1" ]; }

install_archive() { # tool version url sha member (path inside archive)
  local tool="$1" version="$2" url="$3" sha="$4" member="$5"
  if installed_ok "${tool}" "${sha}"; then echo "ok        ${tool} ${version} (already installed)"; return 0; fi
  local archive="${TMP}/${tool}.archive"
  fetch_verified "${url}" "${sha}" "${archive}"
  rm -rf "${TMP:?}/${tool}.x"; mkdir -p "${TMP}/${tool}.x"
  case "${url}" in
    *.tar.xz) tar -xJf "${archive}" -C "${TMP}/${tool}.x" ;;
    *) tar -xzf "${archive}" -C "${TMP}/${tool}.x" ;;
  esac
  install -m 0755 "${TMP}/${tool}.x/${member}" "${BIN}/${tool}"
  echo "${sha}" > "${STAMPS}/${tool}"
  echo "installed ${tool} ${version} (sha256 verified)"
}

install_binary() { # tool version url sha
  local tool="$1" version="$2" url="$3" sha="$4"
  if installed_ok "${tool}" "${sha}"; then echo "ok        ${tool} ${version} (already installed)"; return 0; fi
  fetch_verified "${url}" "${sha}" "${TMP}/${tool}.bin"
  install -m 0755 "${TMP}/${tool}.bin" "${BIN}/${tool}"
  echo "${sha}" > "${STAMPS}/${tool}"
  echo "installed ${tool} ${version} (sha256 verified)"
}

install_yamllint() {
  if [ -f "${STAMPS}/yamllint" ] && [ "$(cat "${STAMPS}/yamllint")" = "${YAMLLINT_VERSION}" ] && [ -e "${BIN}/yamllint" ]; then
    echo "ok        yamllint ${YAMLLINT_VERSION} (already installed)"; return 0
  fi
  python3 -m venv "${TOOLS}/venv"
  "${TOOLS}/venv/bin/pip" install --quiet --disable-pip-version-check "yamllint==${YAMLLINT_VERSION}"
  ln -sf "../venv/bin/yamllint" "${BIN}/yamllint"
  echo "${YAMLLINT_VERSION}" > "${STAMPS}/yamllint"
  echo "installed yamllint ${YAMLLINT_VERSION} (pip, version pinned)"
}

install_tool() {
  case "$1" in
    shellcheck) install_archive shellcheck "${SHELLCHECK_VERSION}" "${SHELLCHECK_URL}" "${SHELLCHECK_SHA256}" "shellcheck-v${SHELLCHECK_VERSION}/shellcheck" ;;
    actionlint) install_archive actionlint "${ACTIONLINT_VERSION}" "${ACTIONLINT_URL}" "${ACTIONLINT_SHA256}" "actionlint" ;;
    kustomize)  install_archive kustomize "${KUSTOMIZE_VERSION}" "${KUSTOMIZE_URL}" "${KUSTOMIZE_SHA256}" "kustomize" ;;
    kubeconform) install_archive kubeconform "${KUBECONFORM_VERSION}" "${KUBECONFORM_URL}" "${KUBECONFORM_SHA256}" "kubeconform" ;;
    gitleaks)   install_archive gitleaks "${GITLEAKS_VERSION}" "${GITLEAKS_URL}" "${GITLEAKS_SHA256}" "gitleaks" ;;
    helm)       install_archive helm "${HELM_VERSION}" "${HELM_URL}" "${HELM_SHA256}" "linux-amd64/helm" ;;
    kubectl)    install_binary kubectl "${KUBECTL_VERSION}" "${KUBECTL_URL}" "${KUBECTL_SHA256}" ;;
    kind)       install_binary kind "${KIND_VERSION}" "${KIND_URL}" "${KIND_SHA256}" ;;
    yamllint)   install_yamllint ;;
    *) echo "ERROR: unknown tool '$1'" >&2; return 2 ;;
  esac
}

if [ "$(uname -s)-$(uname -m)" != "Linux-x86_64" ]; then
  echo "ERROR: only linux-amd64 is supported (got $(uname -s)-$(uname -m))" >&2; exit 2
fi

requested=("$@")
[ ${#requested[@]} -eq 0 ] && requested=(gates)
tools=()
for r in "${requested[@]}"; do
  case "${r}" in
    gates) read -r -a g <<<"${GATES_GROUP}"; tools+=("${g[@]}") ;;
    smoke) read -r -a g <<<"${SMOKE_GROUP}"; tools+=("${g[@]}") ;;
    all)   read -r -a g <<<"${GATES_GROUP} ${SMOKE_GROUP}"; tools+=("${g[@]}") ;;
    *)     tools+=("${r}") ;;
  esac
done

declare -A seen=()
for t in "${tools[@]}"; do
  [ -n "${seen[${t}]:-}" ] && continue
  seen["${t}"]=1
  install_tool "${t}"
done
echo "tools directory: ${BIN}"
