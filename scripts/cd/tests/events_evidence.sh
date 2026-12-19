#!/usr/bin/env bash
# Evidence of the tests of the timing events (spec 008, E1 to E3): the vocabulary table, every case of the tests of the schema, the validator and the collector, the deliberate defects
# of the code and of the static checks and that each is caught, from a clean committed tree. No cluster, no network, no GitHub.
#
#   scripts/cd/tests/events_evidence.sh --out DIR
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="${2:-}"; shift 2 ;;
    *) echo "usage: $0 --out DIR" >&2; exit 2 ;;
  esac
done
[ -n "${OUT}" ] || { echo "usage: $0 --out DIR" >&2; exit 2; }
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
mkdir -p "${OUT}/raw"
OUT="$(cd "${OUT}" && pwd)"
rm -rf "${OUT}"/{raw,cases.tsv,defects.tsv,vocabulary.md,chains.md,tables.md,SHA256SUMS,evidence.log,exit-codes.tsv}
mkdir -p "${OUT}/raw"
python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json"

printf 'suite\texit\n' >"${OUT}/exit-codes.tsv"
run() { # NAME LOGFILE COMMAND...: the exit code is recorded, the log kept
  local name="$1" log="$2" rc=0
  shift 2
  "$@" >"${OUT}/raw/${log}" 2>&1 || rc=$?
  printf '%s\t%s\n' "${name}" "${rc}" >>"${OUT}/exit-codes.tsv"
  echo "${name}: exit ${rc}"
}
run "events tests" events-tests.log python3 "${REPO}/scripts/events/tests/events_test.py" -v --report "${OUT}/cases-events.tsv"
run "collector tests" push-tests.log python3 "${REPO}/scripts/events/tests/push_events_test.py" -v --report "${OUT}/cases-push.tsv"
run "events self-test" events-selftest.log python3 "${REPO}/scripts/events/tests/events_test.py" --self-test
run "collector self-test" push-selftest.log python3 "${REPO}/scripts/events/tests/push_events_test.py" --self-test
run "static checks" static-checks.log "${REPO}/scripts/cd/tests/static-checks.sh"
run "static checks self-test" static-selftest.log "${REPO}/scripts/cd/tests/static-checks.sh" --self-test
python3 "${REPO}/scripts/events/events.py" vocabulary >"${OUT}/vocabulary.md"
python3 "${REPO}/scripts/events/events.py" chains >"${OUT}/chains.md"
python3 "${HERE}/events_test_tables.py" "${OUT}"
{ echo "== scripts/cd/tests/events_evidence.sh: exit codes"; cat "${OUT}/exit-codes.tsv"; echo; echo "== the tests of the schema, the validator and the clock arithmetic"; tail -n 4 "${OUT}/raw/events-tests.log"; echo "== the tests of the collector"; tail -n 4 "${OUT}/raw/push-tests.log"; echo "== the self-tests: every deliberate defect is caught"; for f in events-selftest push-selftest static-selftest; do printf '%s: %s defects caught\n' "${f}" "$(grep '^ok   self-test' "${OUT}/raw/${f}.log" | grep -vc 'the unmodified')"; done; } >"${OUT}/evidence.log"
if python3 -c 'import PIL' 2>/dev/null; then
  mkdir -p "${OUT}/screenshots"
  python3 "${REPO}/scripts/evidence/term_shot.py" "${OUT}/evidence.log" "${OUT}/screenshots/events-tests" --title "scripts/cd/tests/events_evidence.sh (${REPO##*/})"
fi
(cd "${OUT}" && find . -type f ! -name SHA256SUMS ! -path './real/*' | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT}"
