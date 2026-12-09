#!/usr/bin/env bash
# Thesis evidence run of the image pipeline (spec 003, docs/evidence.md). Needs Docker, curl, the pinned tools and published images.
#
#   scripts/images/tests/images-evidence.sh --evidence DIR [--other DIR]
#
# Steps (each one logged, every check recorded in checks.tsv): static checks and self-test, build-flow test (local registry), parity with
# the other repository, tag derivation in both repositories, local timed rebuild + smoke test, registry facts of the published images,
# anonymous pull, pods in dev, qa and prod (positive and negative). Then tables.md, terminal screenshots and SHA256SUMS.
# Runs from a clean committed tree only (the manifest says tracked_files_modified=false). Hand-written files (figure-map.md,
# screenshots/README.md, ci/) are kept. Exit 0 only when every check passed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
# shellcheck source=../lib.sh
. "${REPO}/scripts/images/lib.sh"
export PATH="${REPO}/.tools/bin:${PATH}"

EVID=""
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --evidence DIR [--other DIR]" >&2; exit 2 ;;
  esac
done
[ -n "${EVID}" ] || { echo "usage: $0 --evidence DIR [--other DIR]" >&2; exit 2; }

if [ -z "${IMAGES_EVIDENCE_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}/build" "${EVID}/screenshots"/images-evidence-*.png
  rm -f "${EVID}"/{images-evidence.log,checks.tsv,tags.tsv,registry-facts.jsonl,public-pull.log,plan.log,static-checks.log,self-test.log,build-flow.log,overlay-commit.log} \
    "${EVID}"/{parity.txt,cluster-pull.csv,cluster-pull-negative.csv,cluster-pull-page.csv,cluster-pull.log,tables.md,SHA256SUMS}
  args=(--evidence "${EVID}")
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  IMAGES_EVIDENCE_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/images-evidence.log"
  rc="${PIPESTATUS[0]}"
  set -e
  if python3 -c 'import PIL' 2>/dev/null; then
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/images-evidence.log" "${EVID}/screenshots/images-evidence" --title "scripts/images/tests/images-evidence.sh (${REPO##*/})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

mkdir -p "${EVID}/build" "${EVID}/screenshots"
printf 'step\tcheck\tresult\n' >"${EVID}/checks.tsv"
FAILED=0
STEP=""
step() { STEP="$1"; echo "-- $1"; }
record() { # RESULT DESCRIPTION
  printf '%s\t%s\t%s\n' "${STEP}" "$2" "$1" >>"${EVID}/checks.tsv"
  if [ "$1" = ok ]; then echo "ok   $2"; else echo "FAIL $2"; FAILED=$((FAILED + 1)); fi
}
# run_logged LOGFILE CMD...: run and log; the caller decides what a non-zero exit means (the evidence run never aborts)
run_logged() {
  local log="$1" rc=0
  shift
  "$@" >"${log}" 2>&1 || rc=$?
  return "${rc}"
}
# record_lines LOGFILE PREFIX: one check per "ok" or "FAIL" line of a log
record_lines() {
  local line
  while IFS= read -r line; do
    case "${line}" in
      "ok   "*) record ok "${2}${line#ok   }" ;;
      "FAIL "*) record FAIL "${2}${line#FAIL }" ;;
    esac
  done <"$1"
}

echo "== image pipeline evidence run ($(git -C "${REPO}" rev-parse --short HEAD), $(date -u +%Y-%m-%dT%H:%MZ))"

step "1. static checks of sources, contract, overlays and workflow"
if run_logged "${EVID}/static-checks.log" bash "${REPO}/scripts/images/static-checks.sh"; then :; fi
record_lines "${EVID}/static-checks.log" ""
if run_logged "${EVID}/self-test.log" bash "${REPO}/scripts/images/static-checks.sh" --self-test; then :; fi
record_lines "${EVID}/self-test.log" ""

step "2. build-flow test (local registry) and rehearsal of the dev overlay commit (bare repository)"
if run_logged "${EVID}/build-flow.log" bash "${REPO}/scripts/images/tests/build-flow.sh"; then :; fi
record_lines "${EVID}/build-flow.log" "build-flow: "
if run_logged "${EVID}/overlay-commit.log" bash "${REPO}/scripts/images/tests/overlay-commit.sh"; then :; fi
record_lines "${EVID}/overlay-commit.log" "overlay-commit: "

step "3. parity and tag derivation"
if [ -n "${OTHER}" ]; then
  if run_logged "${EVID}/parity.txt" bash "${REPO}/scripts/parity-check.sh" --other "${OTHER}"; then record ok "parity with the other repository: 0 differences"; else record FAIL "parity with the other repository"; fi
fi
printf 'image\tcontext\ttree\ttag\tother_tag\n' >"${EVID}/tags.tsv"
while IFS=$'\t' read -r name ctx _kind; do
  tree="$(git -C "${REPO}" rev-parse "HEAD:${ctx}")"
  tag="$(bash "${IMAGES_DIR}/image-tag.sh" "${name}")"
  other_tag=""
  if [ -n "${OTHER}" ]; then other_tag="$(IMAGES_ROOT="${OTHER}" bash "${IMAGES_DIR}/image-tag.sh" "${name}")"; fi
  printf '%s\t%s\t%s\t%s\t%s\n' "${name}" "${ctx}" "${tree}" "${tag}" "${other_tag}" >>"${EVID}/tags.tsv"
  if [ -n "${OTHER}" ]; then
    if [ "${tag}" = "${other_tag}" ]; then record ok "${name}: same tag ${tag} in both repositories"; else record FAIL "${name}: tag ${tag} differs from ${other_tag} in the other repository"; fi
  else
    record ok "${name}: tag ${tag}"
  fi
done < <(image_rows)

step "4. plan against the registry, local timed rebuild and smoke test"
if run_logged "${EVID}/plan.log" bash "${IMAGES_DIR}/build.sh" --plan --out "${EVID}/build"; then record ok "plan against the registry (see plan.log)"; else record FAIL "plan against the registry"; fi
if run_logged "${EVID}/build/run.log" bash "${IMAGES_DIR}/build.sh" --rebuild-local --out "${EVID}/build"; then record ok "all images rebuilt locally"; else record FAIL "local rebuild"; tail -15 "${EVID}/build/run.log"; fi
rm -f "${EVID}"/build/build-*.log "${EVID}/build/images.tsv"
while IFS= read -r line; do
  case "${line}" in
    "SMOKE "*) if [[ "${line}" == *" ok "* ]]; then record ok "smoke: ${line#SMOKE }"; else record FAIL "smoke: ${line#SMOKE }"; fi ;;
  esac
done <"${EVID}/build/smoke.log"

step "5. registry facts and anonymous pull of the published images"
: >"${EVID}/registry-facts.jsonl"
while IFS=$'\t' read -r name _ctx _kind; do
  tag="$(bash "${IMAGES_DIR}/image-tag.sh" "${name}")"
  if python3 "${IMAGES_DIR}/image_facts.py" "${name}" "${tag}" >>"${EVID}/registry-facts.jsonl" 2>"${EVID}/build/facts-err.txt"; then
    record ok "${name}:${tag} is published and readable anonymously"
  else
    record FAIL "${name}:${tag} is not published or not readable: $(tr '\n' ' ' <"${EVID}/build/facts-err.txt" | cut -c1-100)"
  fi
done < <(image_rows)
rm -f "${EVID}/build/facts-err.txt"
if run_logged "${EVID}/public-pull.log" bash "${IMAGES_DIR}/verify-public.sh"; then record ok "every image pulls with an empty Docker configuration"; else record FAIL "anonymous pull of every image"; fi

step "6. pods in dev, qa and prod pull every image; a missing tag ends in ImagePullBackOff"
if run_logged "${EVID}/cluster-pull.log" bash "${IMAGES_DIR}/tests/cluster-pull.sh" --evidence "${EVID}" dev qa prod; then :; fi
record_lines "${EVID}/cluster-pull.log" "cluster-pull: "

python3 "${REPO}/scripts/evidence/images_tables.py" "${EVID}"
echo "== image evidence: $(($(wc -l <"${EVID}/checks.tsv") - 1)) checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
