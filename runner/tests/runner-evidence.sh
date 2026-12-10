#!/usr/bin/env bash
# Thesis evidence of the runner and credential model (spec 004, docs/evidence.md): the part that needs neither root nor the host install.
#
#   runner/tests/runner-evidence.sh --evidence DIR [--other DIR]
#
# Runs the static checks, their self-test and the container test from a clean committed tree, writes the transcripts, checks.tsv, the unit analysis,
# tables.md (together with any host evidence already in DIR: isolation-gh-runner.csv, environments.json, settings-*.json, ci/), terminal screenshots and
# SHA256SUMS. Hand-written or host-made files (decommission.md, figure-map.md, screenshots/README.md, isolation-*.csv, environments.json, ci/) are kept.
# Exit 0 only when every check passed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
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

if [ -z "${RUNNER_EVIDENCE_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -f "${EVID}"/{runner-evidence.log,checks.tsv,static-checks.log,self-test.log,container-test.log,unit-security.txt,unit-verify.txt,tables.md,SHA256SUMS}
  rm -f "${EVID}"/screenshots/runner-evidence-*.png
  args=(--evidence "${EVID}")
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  RUNNER_EVIDENCE_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/runner-evidence.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/runner-evidence.log" "${EVID}/screenshots/runner-evidence" --title "runner/tests/runner-evidence.sh (${REPO##*/})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

printf 'step\tcheck\tresult\n' >"${EVID}/checks.tsv"
FAILED=0
STEP=""
record_lines() { # LOGFILE STEP: one check per "ok" or "FAIL" line of a log
  local line
  while IFS= read -r line; do
    case "${line}" in
      "-- "*) STEP="${line#-- }" ;;
      "ok   "*) printf '%s\t%s\tok\n' "${STEP:-$2}" "${line#ok   }" >>"${EVID}/checks.tsv"; echo "ok   ${line#ok   }" ;;
      "FAIL "*) printf '%s\t%s\tFAIL\n' "${STEP:-$2}" "${line#FAIL }" >>"${EVID}/checks.tsv"; echo "FAIL ${line#FAIL }"; FAILED=$((FAILED + 1)) ;;
    esac
  done <"$1"
}

echo "== runner evidence run ($(git -C "${REPO}" rev-parse --short HEAD), $(date -u +%Y-%m-%dT%H:%MZ))"
echo "-- 1. static checks of the runner and credential model"
if "${REPO}/runner/tests/static-checks.sh" >"${EVID}/static-checks.log" 2>&1; then :; fi
STEP="1. static checks"
record_lines "${EVID}/static-checks.log" "1. static checks"
echo "-- 2. each rule fails on a deliberate drift (self-test)"
if "${REPO}/runner/tests/static-checks.sh" --self-test >"${EVID}/self-test.log" 2>&1; then :; fi
STEP="2. self-test"
record_lines "${EVID}/self-test.log" "2. self-test"
echo "-- 3. container test of setup, publish, environments, settings and teardown"
if "${REPO}/runner/tests/container-test.sh" --evidence "${EVID}" >"${EVID}/container-test.out" 2>&1; then :; fi
rm -f "${EVID}/container-test.out"
STEP="3. container test"
record_lines "${EVID}/container-test.log" "3. container test"
echo "== runner evidence: $(($(wc -l <"${EVID}/checks.tsv") - 1)) checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
