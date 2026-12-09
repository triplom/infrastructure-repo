#!/usr/bin/env bash
# Build, test and (optionally) publish the images of scripts/images/images.tsv (spec 003). Same code locally and in CI.
#
#   scripts/images/build.sh [--plan] [--publish] [--rebuild-local] [--out DIR]
#
#   --plan             only print which images would be built and which reused; build and publish nothing
#   (default)          plan, build the images whose tag is missing, smoke-test them, publish nothing
#   --publish          after every smoke test passed, push the new images (never an existing tag)
#   --rebuild-local    build every image again locally without layer cache (timing evidence); never publishes
#   --out DIR          where images.json, smoke.log and build logs go (default .tools/images-out)
#
# For every image: tag = scripts/images/image-tag.sh; the tag exists in the registry -> "reused" (nothing is built or pushed),
# otherwise it is built, started and checked (scripts/images/smoke.sh). The registry is only written after all smoke tests passed,
# and the existence of each tag is checked again right before its push.
#
# Output: PLAN / BUILD / SMOKE / PUSH lines and one "IMAGE <name> <tag> <state> <digest>" line per image; images.json in --out.
# Exit codes: 0 ok | 1 build, smoke test or overwrite refusal | 2 usage, pre-flight or registry error.
# Environment: IMAGE_REGISTRY, IMAGES_ROOT, IMAGES_TSV (see lib.sh); REGISTRY_TOKEN / REGISTRY_USER for --publish (the workflow passes
# GITHUB_TOKEN and the actor); IMAGES_TEST_BEFORE_PUSH (a command run before each push; used only by the build-flow test).
set -euo pipefail

# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

PUBLISH=false
REBUILD_LOCAL=false
PLAN_ONLY=false
OUT="${IMAGES_ROOT}/.tools/images-out"
while [ $# -gt 0 ]; do
  case "$1" in
    --plan) PLAN_ONLY=true; shift ;;
    --publish) PUBLISH=true; shift ;;
    --rebuild-local) REBUILD_LOCAL=true; shift ;;
    --out) [ -n "${2:-}" ] || die 2 "--out needs a directory"; OUT="$2"; shift 2 ;;
    -h | --help) sed -n '2,21p' "$0"; exit 0 ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done
if "${PUBLISH}" && "${REBUILD_LOCAL}"; then die 2 "--publish and --rebuild-local exclude each other"; fi
if "${PLAN_ONLY}" && { "${PUBLISH}" || "${REBUILD_LOCAL}"; }; then die 2 "--plan excludes --publish and --rebuild-local"; fi

command -v docker >/dev/null || die 2 "docker not found"
docker info >/dev/null 2>&1 || die 2 "Docker is not reachable"
command -v curl >/dev/null || die 2 "curl not found"
git -C "${IMAGES_ROOT}" rev-parse --git-dir >/dev/null 2>&1 || die 2 "${IMAGES_ROOT} is not a Git repository"
mkdir -p "${OUT}"
: >"${OUT}/smoke.log"
export DOCKER_BUILDKIT=1

REVISION="$(git -C "${IMAGES_ROOT}" rev-parse HEAD)"
SOURCE_REPO="${GITHUB_REPOSITORY:-}"
if [ -z "${SOURCE_REPO}" ]; then
  remote="$(git -C "${IMAGES_ROOT}" remote get-url origin 2>/dev/null)" || remote=""
  SOURCE_REPO="$(sed -E 's#^(git@github.com:|https://github.com/)##; s#\.git$##' <<<"${remote}")"
fi
SOURCE_URL="https://github.com/${SOURCE_REPO:-unknown}"

names=()
declare -A CTX TAG REF STATE DIGEST SECONDS_BUILT NOTE

# ---- plan -----------------------------------------------------------------------------------------------------------------
while IFS=$'\t' read -r name ctx _kind; do
  names+=("${name}")
  CTX[${name}]="${ctx}"
  if [ -n "$(git -C "${IMAGES_ROOT}" status --porcelain -- "${ctx}")" ]; then
    die 2 "${ctx} has uncommitted changes: the tag is derived from the committed tree, commit first"
  fi
  TAG[${name}]="$(bash "${IMAGES_DIR}/image-tag.sh" "${name}")"
  REF[${name}]="$(image_ref "${name}" "${TAG[${name}]}")"
  SECONDS_BUILT[${name}]=0
  DIGEST[${name}]=""
  NOTE[${name}]=""
  if "${REBUILD_LOCAL}"; then
    STATE[${name}]=build
    log "PLAN ${name} ${TAG[${name}]} build (--rebuild-local)"
    continue
  fi
  auth=()
  if "${PUBLISH}"; then auth=(--auth); fi
  rc=0
  found="$(bash "${IMAGES_DIR}/registry-exists.sh" "${auth[@]}" "${name}" "${TAG[${name}]}")" || rc=$?
  case "${rc}" in
    0) STATE[${name}]=reused; DIGEST[${name}]="${found}"; log "PLAN ${name} ${TAG[${name}]} reused" ;;
    1) STATE[${name}]=build; log "PLAN ${name} ${TAG[${name}]} build" ;;
    3)
      if "${PUBLISH}"; then
        die 2 "registry denied access to ${name} (private package or no write access for this repository): see docs/images.md, 'GHCR package settings'"
      fi
      STATE[${name}]=build
      NOTE[${name}]="registry-unreadable"
      warn "${name}: the registry cannot be read anonymously (package private or not yet published); building without reuse"
      log "PLAN ${name} ${TAG[${name}]} build"
      ;;
    *) die 2 "registry check failed for ${name} (exit ${rc}); not assuming the tag is missing" ;;
  esac
done < <(image_rows)

if "${PLAN_ONLY}"; then exit 0; fi

# ---- build ----------------------------------------------------------------------------------------------------------------
for name in "${names[@]}"; do
  [ "${STATE[${name}]}" = build ] || continue
  start="${SECONDS}"
  log "BUILD ${name} ${TAG[${name}]}"
  nocache=()
  if "${REBUILD_LOCAL}"; then nocache=(--no-cache); fi
  if ! docker build "${nocache[@]}" \
    --build-arg "APP_VERSION=${TAG[${name}]}" \
    --label "org.opencontainers.image.title=${name}" \
    --label "org.opencontainers.image.source=${SOURCE_URL}" \
    --label "org.opencontainers.image.revision=${REVISION}" \
    --label "org.opencontainers.image.version=${TAG[${name}]}" \
    -t "${REF[${name}]}" "${IMAGES_ROOT}/${CTX[${name}]}" >"${OUT}/build-${name}.log" 2>&1; then
    tail -20 "${OUT}/build-${name}.log" | sed 's/^/    /'
    die 1 "docker build of ${name} failed (log: ${OUT}/build-${name}.log)"
  fi
  SECONDS_BUILT[${name}]=$((SECONDS - start))
  STATE[${name}]=built
  if "${REBUILD_LOCAL}"; then STATE[${name}]=rebuilt-local; fi
  log "BUILT ${name} ${TAG[${name}]} ${SECONDS_BUILT[${name}]}s"
done

# ---- smoke tests (before anything is published) -----------------------------------------------------------------------------
smoke_fail=0
run_smoke() { # ARGS...
  local rc=0
  bash "${IMAGES_DIR}/smoke.sh" "$@" 2>&1 | tee -a "${OUT}/smoke.log" || rc=${PIPESTATUS[0]}
  [ "${rc}" -eq 0 ] || smoke_fail=1
}
for name in "${names[@]}"; do
  [ "$(image_kind "${name}")" = app ] || continue
  case "${STATE[${name}]}" in built | rebuilt-local) run_smoke app "${name}" "${REF[${name}]}" ;; esac
done
if [[ -n "${REF[php-web-app-fpm]:-}" && -n "${REF[php-web-app-nginx]:-}" ]]; then
  case "${STATE[php-web-app-fpm]}-${STATE[php-web-app-nginx]}" in
    built-* | *-built | rebuilt-local-* | *-rebuilt-local) run_smoke php "${REF[php-web-app-fpm]}" "${REF[php-web-app-nginx]}" ;;
  esac
fi
[ "${smoke_fail}" -eq 0 ] || die 1 "smoke test failed: nothing was published"

# ---- publish ----------------------------------------------------------------------------------------------------------------
if "${PUBLISH}"; then
  for name in "${names[@]}"; do
    [ "${STATE[${name}]}" = built ] || continue
    if [ -n "${IMAGES_TEST_BEFORE_PUSH:-}" ]; then bash -c "${IMAGES_TEST_BEFORE_PUSH}"; fi
    rc=0
    bash "${IMAGES_DIR}/registry-exists.sh" --auth "${name}" "${TAG[${name}]}" >/dev/null || rc=$?
    case "${rc}" in
      0) die 1 "refusing to overwrite ${REF[${name}]}: the tag appeared in the registry after the plan" ;;
      1) ;;
      *) die 2 "registry check before the push of ${name} failed (exit ${rc})" ;;
    esac
    if ! docker push "${REF[${name}]}" >"${OUT}/push-${name}.log" 2>&1; then
      tail -10 "${OUT}/push-${name}.log" | sed 's/^/    /'
      die 2 "docker push of ${name} failed (registry write access? see docs/images.md)"
    fi
    DIGEST[${name}]="$(docker inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "${REF[${name}]}" | sed -n "s#^${IMAGE_REGISTRY}/${name}@##p" | head -1)"
    [ -n "${DIGEST[${name}]}" ] || die 2 "no digest for ${name} after the push"
    log "PUSH ${name} ${TAG[${name}]} ${DIGEST[${name}]}"
  done
fi

# ---- result -----------------------------------------------------------------------------------------------------------------
{
  for name in "${names[@]}"; do
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "${name}" "${REF[${name}]}" "${TAG[${name}]}" "${STATE[${name}]}" "${DIGEST[${name}]}" "${SECONDS_BUILT[${name}]}" "${NOTE[${name}]}"
  done
} >"${OUT}/images.tsv"
python3 - "${OUT}/images.tsv" "${OUT}/images.json" "${REVISION}" "${PUBLISH}" <<'PY'
import json, sys
rows = []
for line in open(sys.argv[1], encoding="utf-8"):
    name, ref, tag, state, digest, secs, note = (line.rstrip("\n").split("\t") + [""] * 7)[:7]
    rows.append({"name": name, "ref": ref, "tag": tag, "state": state, "digest": digest, "build_seconds": int(secs or 0),
                 "published": sys.argv[4] == "true" and state == "built", "note": note, "revision": sys.argv[3]})
json.dump(rows, open(sys.argv[2], "w"), indent=2)
open(sys.argv[2], "a").write("\n")
PY
for name in "${names[@]}"; do
  printf 'IMAGE %s %s %s %s\n' "${name}" "${TAG[${name}]}" "${STATE[${name}]}" "${DIGEST[${name}]:--}"
done
