#!/usr/bin/env bash
# Print the content-addressed tag of an image: "sha-" plus the first 7 hex characters of the Git tree hash of its build context.
#
#   scripts/images/image-tag.sh <image>
#
# The tree hash covers every file of the context (Dockerfile, sources, pins), so identical sources give identical tags in every
# repository. Exit codes: 0 | 2 unknown image or no committed tree.
set -euo pipefail
# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

[ $# -eq 1 ] || die 2 "usage: image-tag.sh <image>"
ctx="$(image_context "$1")"
tree="$(git -C "${IMAGES_ROOT}" rev-parse --verify --quiet "HEAD:${ctx}")" || die 2 "'${ctx}' has no committed tree in ${IMAGES_ROOT} (commit it first)"
printf 'sha-%s\n' "${tree:0:7}"
