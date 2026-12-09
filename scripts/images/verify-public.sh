#!/usr/bin/env bash
# Pull every image anonymously (empty Docker configuration), as a cluster without credentials would (spec 003, FR-010).
#
#   scripts/images/verify-public.sh [--json images.json]
#
# Tags come from images.json when given, otherwise from scripts/images/image-tag.sh. A cached local copy is removed first so
# that the pull is real. Output: "PULL <image> <tag> <ok|FAIL> <seconds>"; exit 0 when every pull worked, 1 otherwise, 2 on usage errors.
set -euo pipefail
# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

JSON=""
if [ "${1:-}" = "--json" ]; then JSON="${2:?--json needs a file}"; shift 2; fi
[ $# -eq 0 ] || die 2 "usage: verify-public.sh [--json images.json]"
command -v docker >/dev/null || die 2 "docker not found"

cfg="$(mktemp -d)"
trap 'rm -rf "${cfg}"' EXIT
fails=0
while IFS=$'\t' read -r name _ctx _kind; do
  if [ -n "${JSON}" ]; then
    tag="$(python3 -c "import json,sys; print([i['tag'] for i in json.load(open(sys.argv[1])) if i['name']==sys.argv[2]][0])" "${JSON}" "${name}")"
  else
    tag="$(bash "${IMAGES_DIR}/image-tag.sh" "${name}")"
  fi
  ref="$(image_ref "${name}" "${tag}")"
  if docker image inspect "${ref}" >/dev/null 2>&1; then docker image rm "${ref}" >/dev/null; fi
  start="${SECONDS}"
  if DOCKER_CONFIG="${cfg}" docker pull -q "${ref}" >/dev/null 2>"${cfg}/err"; then
    printf 'PULL %s %s ok %s\n' "${name}" "${tag}" "$((SECONDS - start))"
  else
    printf 'PULL %s %s FAIL %s\n' "${name}" "${tag}" "$(tr '\n' ' ' <"${cfg}/err" | cut -c1-140)"
    fails=$((fails + 1))
  fi
done < <(image_rows)
[ "${fails}" -eq 0 ]
