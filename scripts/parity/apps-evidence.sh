#!/usr/bin/env bash
# Evidence of spec 005a (docs/evidence.md): the application manifests of this repository before and after the change, against the pull repository.
#
#   scripts/parity/apps-evidence.sh --other <pull repo checkout> --before <git revision before the change> [--out DIR]
#
# Writes under DIR (default specs/005a-apps-manifests-parity/evidence): raw/parity-before.txt, raw/parity-after.txt (scripts/parity-check.sh --other),
# raw/render-{before,after}.tsv and raw/rendered-after/ (kustomize build of every overlay), raw/known-failures-{before,after}.txt (the gate baseline),
# raw/parity-selftest.txt, raw/parity-mutations.txt (the masking cannot hide more than a tag), env-manifest.json, tables.md, SHA256SUMS.
# "Before" is the tree of the given revision (git archive), with only the new parity-check.sh and parity-files.txt put in, so that the old manifests are
# compared by the same rule. Needs a clean tracked tree, the pinned kustomize (scripts/ci/install-tools.sh smoke) and Python 3. No cluster is used.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
OTHER="" BEFORE="" OUT="${REPO}/specs/005a-apps-manifests-parity/evidence"
while [ $# -gt 0 ]; do
  case "$1" in
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    --before) BEFORE="${2:-}"; shift 2 ;;
    --out) [ -n "${2:-}" ] || { echo "usage: --out DIR" >&2; exit 2; }; mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --other <pull repo> --before <revision> [--out DIR]" >&2; exit 2 ;;
  esac
done
[ -n "${OTHER}" ] && [ -n "${BEFORE}" ] || { echo "usage: $0 --other <pull repo> --before <revision> [--out DIR]" >&2; exit 2; }
git -C "${REPO}" rev-parse --verify -q "${BEFORE}^{commit}" >/dev/null || { echo "ERROR: ${BEFORE} is not a revision of this repository" >&2; exit 2; }
for t in kustomize python3 git; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh smoke)" >&2; exit 2; }; done
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
  echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
  exit 2
fi

rm -rf "${OUT}"/{raw,tables.md,SHA256SUMS,env-manifest.json}
mkdir -p "${OUT}/raw/rendered-after" "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/apps-evidence.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT

python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json" --other "${OTHER}"

# E1: the same parity rule applied to the old and to the new tree
mkdir -p "${TMP}/before"
git -C "${REPO}" archive "${BEFORE}" | tar -x -C "${TMP}/before"
cp "${REPO}/scripts/parity-check.sh" "${REPO}/scripts/parity-files.txt" "${TMP}/before/scripts/"
rc=0
(cd "${TMP}/before" && scripts/parity-check.sh --other "${OTHER}") >"${OUT}/raw/parity-before.txt" || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/parity-before.txt"
rc=0
"${REPO}/scripts/parity-check.sh" --other "${OTHER}" >"${OUT}/raw/parity-after.txt" || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/parity-after.txt"

# E2: kustomize build of every overlay, before and after
render() { # TREE OUTPUT.tsv [RENDERED_DIR]
  local tree="$1" tsv="$2" dir="${3:-}" overlay slug rc err
  printf 'overlay\texit\terror\n' >"${tsv}"
  while IFS= read -r overlay; do
    slug="${overlay//\//_}"
    rc=0
    err="$(cd "${tree}" && kustomize build "${overlay}" 2>&1 >"${TMP}/rendered.yaml")" || rc=$?
    if [ -n "${dir}" ] && [ "${rc}" = 0 ]; then cp "${TMP}/rendered.yaml" "${dir}/${slug}.yaml"; fi
    printf '%s\t%s\t%s\n' "${overlay}" "${rc}" "$(grep -v '^# Warning' <<<"${err}" | head -1 | cut -c1-160)" >>"${tsv}"
  done < <(cd "${tree}" && find apps -mindepth 3 -maxdepth 3 -type d -path '*/overlays/*' | LC_ALL=C sort)
}
render "${TMP}/before" "${OUT}/raw/render-before.tsv"
render "${REPO}" "${OUT}/raw/render-after.tsv" "${OUT}/raw/rendered-after"

# E3: the gate baseline
git -C "${REPO}" show "${BEFORE}:.quality-gates/known-failures.txt" >"${OUT}/raw/known-failures-before.txt"
cp "${REPO}/.quality-gates/known-failures.txt" "${OUT}/raw/known-failures-after.txt"

# E4: the self-test, and proof that a broken mask is caught
"${REPO}/scripts/parity-check.sh" --self-test >"${OUT}/raw/parity-selftest.txt" 2>&1
: >"${OUT}/raw/parity-mutations.txt"
mutate() { # NAME OLD NEW: the self-test of a copy of the tree whose parity-check.sh has one defect must FAIL
  local name="$1" old="$2" new="$3" m="${TMP}/mutant"
  rm -rf "${m}"; mkdir -p "${m}/scripts"
  cp -R "${REPO}/apps" "${m}/"
  cp "${REPO}/scripts/parity-files.txt" "${m}/scripts/"
  python3 - "${REPO}/scripts/parity-check.sh" "${m}/scripts/parity-check.sh" "${old}" "${new}" <<'PYEOF'
import sys
src, dst, old, new = sys.argv[1:5]
t = open(src).read()
if t.count(old) < 1:
    sys.exit("pattern not found: " + old)
open(dst, "w").write(t.replace(old, new))
PYEOF
  local rc=0
  (cd "${m}" && bash scripts/parity-check.sh --self-test) >/dev/null 2>&1 || rc=$?
  if [ "${rc}" -ne 0 ]; then echo "ok   mutation '${name}' is caught" >>"${OUT}/raw/parity-mutations.txt"; else echo "FAIL mutation '${name}' was NOT caught" >>"${OUT}/raw/parity-mutations.txt"; fi
}
mutate "the tags are never masked" 'mask=1; path="${entry:1}"' 'mask=0; path="${entry:1}"'
mutate "every line of kustomization.yaml is masked" 's/^([[:space:]]*newTag:[[:space:]]*).*$/\1<tag>/' 's/^.*$/<all>/'
mutate "every file is masked, not only kustomization.yaml" '[ "$(basename "$1")" = kustomization.yaml ]' 'true'
if grep -q '^FAIL' "${OUT}/raw/parity-mutations.txt"; then cat "${OUT}/raw/parity-mutations.txt" >&2; echo "ERROR: a defect of the parity check was not caught" >&2; exit 1; fi

python3 "${HERE}/apps_tables.py" "${OUT}"
(cd "${OUT}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT#"${REPO}"/}"
