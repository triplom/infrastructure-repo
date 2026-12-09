#!/usr/bin/env bash
# Commit the tags of a build (images.json of build-images.yaml) to the DEV overlays and nothing else (spec 003, user story 5).
#
#   scripts/images/update-dev-overlay.sh <images.json> [--push]
#
# For every image: scripts/images/set-overlay-tag.sh <image> <tag> dev. Then it refuses (exit 1) if anything but
# apps/<app>/overlays/dev/kustomization.yaml changed, commits once as the bot with "[skip ci]" (no build loop) and, with --push, pushes
# to OVERLAY_REMOTE/OVERLAY_BRANCH (default origin/main) with pull --rebase and up to three attempts, so that two runs in quick
# succession never lose or reject a commit. An image without apps/<app> in this repository is skipped (logged). Nothing to change -> exit 0 without a commit. Needs the pinned kustomize (install-tools.sh smoke).
# Exit codes: 0 | 1 guard, commit or push failed | 2 usage.
set -euo pipefail
# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

[ $# -ge 1 ] || die 2 "usage: update-dev-overlay.sh <images.json> [--push]"
json="$1"
push=false
if [ "${2:-}" = "--push" ]; then push=true; fi
[ -s "${json}" ] || die 2 "no images.json given or it is empty: ${json}"
remote="${OVERLAY_REMOTE:-origin}"
branch="${OVERLAY_BRANCH:-main}"

cd "${IMAGES_ROOT}"
while read -r name tag; do
  rc=0
  bash "${IMAGES_DIR}/set-overlay-tag.sh" "${name}" "${tag}" dev || rc=$?
  case "${rc}" in
    0) ;;
    3) log "SKIP ${name}: this repository has no application directory for it yet" ;;
    *) die 1 "setting the dev tag of ${name} failed (exit ${rc})" ;;
  esac
done < <(python3 -c 'import json,sys; [print(i["name"], i["tag"]) for i in json.load(open(sys.argv[1]))]' "${json}")

changed="$(git diff --name-only)"
unexpected="$(awk '!/^apps\/[^\/]+\/overlays\/dev\/kustomization\.yaml$/' <<<"${changed}")"
if [ -n "${unexpected}" ]; then
  echo "ERROR: files other than the dev overlays changed:" >&2
  echo "${unexpected}" >&2
  exit 1
fi
if [ -z "${changed}" ]; then log "dev overlays already up to date"; exit 0; fi
git diff --stat

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -q -am "chore: update dev image tags to ${GITHUB_SHA:-$(git rev-parse HEAD)} sources [skip ci]"
log "COMMIT $(git rev-parse --short HEAD) $(wc -l <<<"${changed}") dev overlay file(s)"

if "${push}"; then
  for attempt in 1 2 3; do
    git pull -q --rebase "${remote}" "${branch}"
    if git push -q "${remote}" "HEAD:${branch}"; then log "PUSHED ${remote}/${branch} (attempt ${attempt})"; exit 0; fi
    warn "push attempt ${attempt} failed"
    sleep $((attempt * 2))
  done
  die 1 "could not push the overlay commit"
fi
