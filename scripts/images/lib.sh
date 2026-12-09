#!/usr/bin/env bash
# Shared helpers of scripts/images/*.sh (spec 003). Sourced, never executed.
#
# Environment (all optional; the overrides exist for tests and for the other repository's tooling):
#   IMAGE_REGISTRY  registry path of the images            (default ghcr.io/triplom)
#   IMAGES_ROOT     Git repository holding the contexts     (default: this repository)
#   IMAGES_TSV      list of images                          (default: $IMAGES_ROOT/scripts/images/images.tsv)

if [ -n "${IMAGES_LIB_LOADED:-}" ]; then
  return 0
fi
IMAGES_LIB_LOADED=1

IMAGES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${IMAGES_DIR}/../.." && pwd)"
IMAGES_ROOT="${IMAGES_ROOT:-${REPO_DIR}}"
IMAGES_TSV="${IMAGES_TSV:-${IMAGES_ROOT}/scripts/images/images.tsv}"
IMAGE_REGISTRY="${IMAGE_REGISTRY:-ghcr.io/triplom}"

log() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

# image_rows: "name<TAB>context<TAB>kind" for every image of the list
image_rows() {
  [ -f "${IMAGES_TSV}" ] || die 2 "image list not found: ${IMAGES_TSV}"
  grep -vE '^[[:space:]]*(#|$)' "${IMAGES_TSV}"
}

image_context() { # NAME
  local ctx
  ctx="$(image_rows | awk -F'\t' -v n="$1" '$1 == n {print $2}')"
  [ -n "${ctx}" ] || die 2 "unknown image '$1' (not in ${IMAGES_TSV})"
  printf '%s' "${ctx}"
}

image_kind() { image_rows | awk -F'\t' -v n="$1" '$1 == n {print $3}'; }

registry_host() { printf '%s' "${IMAGE_REGISTRY%%/*}"; }
registry_namespace() { local rest="${IMAGE_REGISTRY#*/}"; [ "${rest}" = "${IMAGE_REGISTRY}" ] && rest=""; printf '%s' "${rest}"; }
registry_scheme() {
  case "$(registry_host)" in localhost | localhost:* | 127.0.0.1 | 127.0.0.1:*) printf 'http' ;; *) printf 'https' ;; esac
}
registry_repo() { local ns; ns="$(registry_namespace)"; if [ -n "${ns}" ]; then printf '%s/%s' "${ns}" "$1"; else printf '%s' "$1"; fi; }
image_ref() { printf '%s/%s:%s' "${IMAGE_REGISTRY}" "$1" "$2"; }
