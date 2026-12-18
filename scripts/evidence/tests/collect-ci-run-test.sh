#!/usr/bin/env bash
# Test of scripts/evidence/collect-ci-run.sh with a fake `gh` (no network): the job log is read through the API (GitHub CLI 2.45 writes an empty file for `gh run view --job --log`),
# an empty log is an error and is not kept, a token-like string is refused, the machine name is redacted. Exit 0 all checks ok | 1 a check failed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REAL="$(cd "${HERE}/.." && pwd)/collect-ci-run.sh"
SCRIPT="${COLLECT_SCRIPT:-${REAL}}"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

if [ "${1:-}" = "--self-test" ]; then # --self-test: the checks must fail for each deliberate defect of a copy of the script
  bad=0
  mutate() { # NAME OLD NEW
    python3 - "${REAL}" "${TMP}/mutant.sh" "$2" "$3" <<'PY'
import sys
src, dst, old, new = sys.argv[1:5]
t = open(src).read()
assert t.count(old) == 1, old
open(dst, "w").write(t.replace(old, new))
PY
    chmod +x "${TMP}/mutant.sh"
    if COLLECT_SCRIPT="${TMP}/mutant.sh" bash "${BASH_SOURCE[0]}" >/dev/null 2>&1; then echo "FAIL self-test: the checks did not catch '$1'"; bad=1; else echo "ok   self-test: '$1' is caught"; fi
  }
  bash "${BASH_SOURCE[0]}" >/dev/null || { echo "FAIL self-test: the checks fail on the unmodified script"; exit 1; }
  mutate "the log is read with gh run view --log again" 'gh api "repos/${repo}/actions/jobs/${job_id}/logs"' 'gh run view --repo "${repo}" --job "${job_id}" --log'
  mutate "an empty log is accepted" 'if [ ! -s "${out}/job.log" ]; then' 'if false; then'
  mutate "a token-like string is kept" "grep -qE 'gh[pousr]_" "grep -qE 'NEVER_"
  mutate "the machine name is not redacted" 'sed -i -E "s/(Machine name:' ': sed -i -E "s/(Machine name:'
  mutate "a failed read leaves a file" 'rm -f "${out}/job.log"
    echo "ERROR: the log of the job '"'"'${logjob}'"'"' (${job_id}) could not be read"' 'echo "ERROR: the log of the job '"'"'${logjob}'"'"' (${job_id}) could not be read"'
  mutate "the byte order mark is kept" "sed -i '1s/^\\xEF\\xBB\\xBF//' \"\${out}/job.log\"" ":"
  exit "${bad}"
fi
mkdir -p "${TMP}/bin" "${TMP}/data"

cat >"${TMP}/bin/gh" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"${FAKE_DIR}/calls.log"
case "$1 $2" in
  "run view")
    expr=""
    args=("$@")
    for ((i = 0; i < ${#args[@]}; i++)); do if [ "${args[i]}" = "--jq" ]; then expr="${args[i + 1]}"; fi; done
    jq "${expr}" "${FAKE_DIR}/run-raw.json" ;;
  "api repos/"*)
    case "$2" in
      */actions/jobs/*/logs) if [ -n "${FAKE_FAIL_LOGS:-}" ]; then echo "HTTP 404" >&2; exit 1; fi; cat "${FAKE_DIR}/job.log" ;;
      *) echo "fake gh: unexpected api call: $*" >&2; exit 9 ;;
    esac ;;
  *) echo "fake gh: unexpected call: $*" >&2; exit 9 ;;
esac
FAKE
chmod +x "${TMP}/bin/gh"
export PATH="${TMP}/bin:${PATH}" FAKE_DIR="${TMP}"
cat >"${TMP}/run-raw.json" <<'JSON'
{"databaseId": 5, "headSha": "abc", "headBranch": "main", "event": "push", "status": "completed", "conclusion": "success", "createdAt": "2026-12-18T10:00:00Z", "updatedAt": "2026-12-18T10:05:00Z",
 "url": "https://github.com/o/r/actions/runs/5", "jobs": [{"name": "job a", "conclusion": "success", "startedAt": "2026-12-18T10:00:05Z", "completedAt": "2026-12-18T10:04:00Z",
 "url": "https://github.com/o/r/actions/runs/5/job/77", "steps": [{"name": "s1", "conclusion": "success", "startedAt": "2026-12-18T10:00:06Z", "completedAt": "2026-12-18T10:00:07Z"}]}]}
JSON

CHECKS=0
FAILED=0
check() {
  local desc="$1"
  shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
}
collect() { rm -rf "${TMP}/data/x"; : >"${TMP}/calls.log"; "${SCRIPT}" o/r 5 x "${TMP}/data" "$@" >"${TMP}/out.txt" 2>&1; }

printf '\xEF\xBB\xBF2026-12-18T10:00:00.1Z the first line\n2026-12-18T10:00:01.2Z Machine name: '"'"'my-host'"'"'\n2026-12-18T10:00:02.3Z last\n' >"${TMP}/job.log"
rc=0
collect --log "job a" || rc=$?
check "a job log is collected (exit 0)" test "${rc}" = 0
check "the log was read through the API" grep -q 'api repos/o/r/actions/jobs/77/logs' "${TMP}/calls.log"
check "gh run view --job --log is not used (it writes an empty file with GitHub CLI 2.45)" bash -c "! grep -q -e '--log' '${TMP}/calls.log'"
check "the log has its lines and no byte order mark" bash -c "[ \"\$(wc -l < '${TMP}/data/x/job.log')\" = 3 ] && [ \"\$(head -c 3 '${TMP}/data/x/job.log' | od -An -tx1 | tr -d ' ')\" != efbbbf ]"
check "the machine name is redacted" bash -c "grep -q \"Machine name: '<redacted>'\" '${TMP}/data/x/job.log' && ! grep -q my-host '${TMP}/data/x/job.log'"
check "run.json names the commit, the conclusion and the job" bash -c "jq -e '.commit == \"abc\" and .conclusion == \"success\" and .jobs[0].name == \"job a\"' '${TMP}/data/x/run.json'"

: >"${TMP}/job.log"
rc=0
collect --log "job a" || rc=$?
check "an empty log is an error (exit 1)" test "${rc}" = 1
check "the error says that the log is empty" grep -q 'is empty' "${TMP}/out.txt"
check "an empty log is not kept" test ! -e "${TMP}/data/x/job.log"

printf '2026-12-18T10:00:00.1Z token ghp_%s\n' "$(printf 'a%.0s' {1..30})" >"${TMP}/job.log"
rc=0
collect --log "job a" || rc=$?
check "a log with a token-like string is refused (exit 1)" test "${rc}" = 1
check "a log with a token-like string is not kept" test ! -e "${TMP}/data/x/job.log"

printf 'x\n' >"${TMP}/job.log"
rc=0
FAKE_FAIL_LOGS=1 collect --log "job a" || rc=$?
check "an API failure is an error (exit 1), not an empty file" test "${rc}" = 1
check "a failed read leaves no log" test ! -e "${TMP}/data/x/job.log"

rc=0
collect --log "no such job" || rc=$?
check "a job that is not in the run is an error" test "${rc}" != 0

rc=0
collect || rc=$?
check "without --log no log is collected" bash -c "[ '${rc}' = 0 ] && [ ! -e '${TMP}/data/x/job.log' ] && ! grep -q 'jobs/77/logs' '${TMP}/calls.log'"

echo "== collect-ci-run test: ${CHECKS} checks, ${FAILED} failed"
test "${FAILED}" = 0
