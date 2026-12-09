#!/usr/bin/env bash
# Set the image tag in the kustomize overlays of an image's application. The only tool that writes these tags (spec 003, D8).
#
#   scripts/images/set-overlay-tag.sh <image> <tag> [env ...]      (default: dev qa prod)
#
# Runs "kustomize edit set image ghcr.io/triplom/<image>:<tag>" in apps/<app>/overlays/<env> with the pinned kustomize
# (scripts/ci/install-tools.sh gates). The key stays the real image name; only newTag changes. The tag must look like sha-<7 hex>.
# Exit codes: 0 | 1 an overlay is missing or the edit failed | 2 usage error | 3 this repository has no apps/<app> at all
set -euo pipefail
# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

[ $# -ge 2 ] || die 2 "usage: set-overlay-tag.sh <image> <tag> [env ...]"
image="$1"
tag="$2"
shift 2
envs=("$@")
[ "${#envs[@]}" -gt 0 ] || envs=(dev qa prod)
[[ "${tag}" =~ ^sha-[0-9a-f]{7}$ ]] || die 2 "tag '${tag}' is not of the form sha-<7 hex>"

case "${image}" in
  app1 | app2) app="${image}" ;;
  php-web-app-fpm | php-web-app-nginx) app="php-web-app" ;;
  *) die 2 "no application for image '${image}'" ;;
esac

KUSTOMIZE="${IMAGES_ROOT}/.tools/bin/kustomize"
[ -x "${KUSTOMIZE}" ] || KUSTOMIZE="${REPO_DIR}/.tools/bin/kustomize"
[ -x "${KUSTOMIZE}" ] || die 2 "pinned kustomize not found; run scripts/ci/install-tools.sh gates"

if [ ! -d "${IMAGES_ROOT}/apps/${app}" ]; then
  echo "no apps/${app} in this repository" >&2
  exit 3
fi
for env in "${envs[@]}"; do
  case "${env}" in dev | qa | prod) ;; *) die 2 "unknown environment '${env}'" ;; esac
  dir="${IMAGES_ROOT}/apps/${app}/overlays/${env}"
  [ -f "${dir}/kustomization.yaml" ] || { echo "ERROR: ${dir#"${IMAGES_ROOT}"/}/kustomization.yaml not found" >&2; exit 1; }
  (cd "${dir}" && "${KUSTOMIZE}" edit set image "ghcr.io/triplom/${image}:${tag}") || { echo "ERROR: kustomize edit failed in ${dir#"${IMAGES_ROOT}"/}" >&2; exit 1; }
  log "SET ${app}/${env} ${image} ${tag}"
done
