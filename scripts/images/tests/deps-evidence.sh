#!/usr/bin/env bash
# Thesis evidence run of the automated dependency updates (spec 003b, docs/evidence.md). Needs python3 with PyYAML and jsonschema, curl, gh (repo scope).
#
#   scripts/images/tests/deps-evidence.sh --evidence DIR [--other DIR]
#
# Steps: static checks and self-test (drift detection), coverage of the pin sources, rehearsal of the documented versions.md fix-up of a base
# image pull request, validation of dependabot.yml against the published schema, security settings of both repositories. Then tables.md and
# SHA256SUMS. Runs from a clean committed tree only. Hand-written files (figure-map.md, screenshots/, ci/, repo-settings-before.json,
# dependabot-prs.json) are kept. Exit 0 only when every check passed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
SCHEMA_URL="https://www.schemastore.org/dependabot-2.0.json"
REPOS=(triplom/infrastructure-repo triplom/infrastructure-repo-argocd)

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

if [ -z "${DEPS_EVIDENCE_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -f "${EVID}"/{deps-evidence.log,checks.tsv,static-checks.log,self-test.log,coverage.tsv,fixup-rehearsal.log,schema-validation.json,repo-settings.json,parity.txt,tables.md,SHA256SUMS}
  rm -f "${EVID}"/screenshots/deps-evidence-*.png
  args=(--evidence "${EVID}")
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  DEPS_EVIDENCE_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/deps-evidence.log"
  rc="${PIPESTATUS[0]}"
  set -e
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/deps-evidence.log" "${EVID}/screenshots/deps-evidence" --title "scripts/images/tests/deps-evidence.sh (${REPO##*/})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

printf 'step\tcheck\tresult\n' >"${EVID}/checks.tsv"
FAILED=0
STEP=""
step() { STEP="$1"; echo "-- $1"; }
record() { # RESULT DESCRIPTION
  printf '%s\t%s\t%s\n' "${STEP}" "$2" "$1" >>"${EVID}/checks.tsv"
  if [ "$1" = ok ]; then echo "ok   $2"; else echo "FAIL $2"; FAILED=$((FAILED + 1)); fi
}
run_logged() { # LOGFILE CMD...: the caller decides what a non-zero exit means
  local log="$1" rc=0
  shift
  "$@" >"${log}" 2>&1 || rc=$?
  return "${rc}"
}
record_lines() { # LOGFILE PREFIX: one check per "ok" or "FAIL" line of a log
  local line
  while IFS= read -r line; do
    case "${line}" in
      "ok   "*) record ok "${2}${line#ok   }" ;;
      "FAIL "*) record FAIL "${2}${line#FAIL }" ;;
    esac
  done <"$1"
}

echo "== dependency update evidence run ($(git -C "${REPO}" rev-parse --short HEAD), $(date -u +%Y-%m-%dT%H:%MZ))"

step "1. static checks (including dependabot.yml) and self-test of the drifts"
if run_logged "${EVID}/static-checks.log" bash "${REPO}/scripts/images/static-checks.sh"; then :; fi
record_lines "${EVID}/static-checks.log" ""
if run_logged "${EVID}/self-test.log" bash "${REPO}/scripts/images/static-checks.sh" --self-test; then :; fi
record_lines "${EVID}/self-test.log" ""

step "2. coverage of the pin sources by dependabot.yml"
python3 "${REPO}/scripts/images/static_checks.py" --coverage >"${EVID}/coverage.tsv"
total=0
uncovered=0
while IFS=$'\t' read -r kind path _eco covered; do
  [ "${kind}" = kind ] && continue
  total=$((total + 1))
  if [ "${covered}" = yes ]; then record ok "${kind} ${path} is covered"; else record FAIL "${kind} ${path} is not covered"; uncovered=$((uncovered + 1)); fi
done <"${EVID}/coverage.tsv"
if [ "${total}" -gt 0 ] && [ "${uncovered}" -eq 0 ]; then record ok "all ${total} pin sources are covered"; else record FAIL "${uncovered} of ${total} pin sources are not covered"; fi

step "3. rehearsal of the documented versions.md fix-up (a base image digest changes)"
R="$(mktemp -d)"
mkdir -p "${R}/scripts/images" "${R}/docs"
cp -a "${REPO}/src" "${R}/src"
cp "${REPO}/versions.env" "${R}/versions.env"
cp "${REPO}/docs/versions.md" "${R}/docs/versions.md"
cp "${REPO}/scripts/gen-versions-doc.sh" "${R}/scripts/gen-versions-doc.sh"
cp "${REPO}/scripts/images/images.tsv" "${R}/scripts/images/images.tsv"
{
  if bash "${R}/scripts/gen-versions-doc.sh" --check; then echo "ok   before the update, docs/versions.md is current"; else echo "FAIL before the update, docs/versions.md is not current"; fi
  old="$(sed -n 's/^FROM [^@ ]*@sha256:\([0-9a-f]\{12\}\).*/\1/p' "${R}/src/app1/Dockerfile" | head -1)"
  new="000000000000"
  sed -i "s/@sha256:${old}/@sha256:${new}/" "${R}/src/app1/Dockerfile"
  echo "update: src/app1/Dockerfile base digest ${old}... -> ${new}... (what Dependabot does)"
  if bash "${R}/scripts/gen-versions-doc.sh" --check; then echo "FAIL after the update the documentation check still passes (it must fail)"; else echo "ok   after the update the documentation check fails (versions.md is out of date)"; fi
  bash "${R}/scripts/gen-versions-doc.sh"
  if grep -q "@sha256:${new}" "${R}/docs/versions.md"; then echo "ok   scripts/gen-versions-doc.sh wrote the new digest into docs/versions.md"; else echo "FAIL the regenerated versions.md lacks the new digest"; fi
  if bash "${R}/scripts/gen-versions-doc.sh" --check; then echo "ok   after the fix-up the documentation check passes"; else echo "FAIL after the fix-up the documentation check still fails"; fi
} >"${EVID}/fixup-rehearsal.log" 2>&1
rm -rf "${R}"
record_lines "${EVID}/fixup-rehearsal.log" "fix-up: "

step "4. dependabot.yml against the published JSON schema"
if python3 - "${REPO}/.github/dependabot.yml" "${SCHEMA_URL}" "${EVID}/schema-validation.json" <<'PYEOF'
import hashlib
import json
import sys
import urllib.request

import jsonschema
import yaml

cfg, url, out = sys.argv[1:4]
raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
schema = json.loads(raw)
errors = sorted(jsonschema.Draft7Validator(schema).iter_errors(yaml.safe_load(open(cfg, encoding="utf-8"))), key=lambda e: list(e.path))
json.dump({"schema_url": url, "schema_id": schema.get("$id"), "schema_sha256": hashlib.sha256(raw).hexdigest(), "errors": [e.message for e in errors]}, open(out, "w"), indent=2)
sys.exit(1 if errors else 0)
PYEOF
then record ok "dependabot.yml is valid against the published schema (schema-validation.json)"; else record FAIL "dependabot.yml is not valid against the published schema, or the schema could not be fetched"; fi

step "5. security settings of both repositories"
if "${REPO}/scripts/evidence/repo_settings.sh" "${REPOS[@]}" >"${EVID}/repo-settings.json"; then
  for r in "${REPOS[@]}"; do
    for key in dependabot_alerts dependabot_security_updates; do
      v="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['repositories'][sys.argv[2]][sys.argv[3]])" "${EVID}/repo-settings.json" "${r}" "${key}")"
      if [ "${v}" = enabled ]; then record ok "${r}: ${key} is enabled"; else record FAIL "${r}: ${key} is ${v}"; fi
    done
  done
else
  record FAIL "security settings could not be read (gh api)"
fi

step "6. parity of the shared files"
if [ -n "${OTHER}" ]; then
  if run_logged "${EVID}/parity.txt" bash "${REPO}/scripts/parity-check.sh" --other "${OTHER}"; then record ok "parity with the other repository: 0 differences"; else record FAIL "parity with the other repository (see parity.txt)"; fi
fi

python3 "${REPO}/scripts/evidence/deps_tables.py" "${EVID}"
echo "== dependency update evidence: $(($(wc -l <"${EVID}/checks.tsv") - 1)) checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
