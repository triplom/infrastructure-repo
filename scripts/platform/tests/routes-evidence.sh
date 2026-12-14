#!/usr/bin/env bash
# Evidence of spec 006a (docs/evidence.md): the pinned Gateway API bundle and its refusals, the application routes before and after, the checks and their self-tests,
# the gate baseline and the parity against the other repository.
#
#   scripts/platform/tests/routes-evidence.sh --other <pull repo checkout> --before <git revision before the change> [--out DIR]
#
# Writes under DIR (default specs/006a-gateway-api-routes/evidence): raw/ (render-before/after.tsv and rendered-after/, crds-test.tsv and logs, bundle-verify.log,
# bundle-crds.tsv, static-checks logs, known-failures-before/after.txt, parity-after.txt), env-manifest.json, tables.md, SHA256SUMS. "Before" = the tree of the revision
# (git archive); its render is read from raw/rendered-before/ when present (saved before the change), else rebuilt. Needs a clean tracked tree, the pinned kustomize
# and network access to fetch the bundle once (the SHA-256 pin decides). No cluster is used (the real clusters are the acceptance test of spec 005).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
OTHER="" BEFORE="" OUT="${REPO}/specs/006a-gateway-api-routes/evidence"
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
for t in kustomize python3 git curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh smoke)" >&2; exit 2; }; done
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
  echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
  exit 2
fi

KEEP_BEFORE=""
if [ -d "${OUT}/raw/rendered-before" ] && [ -f "${OUT}/raw/render-before.tsv" ]; then
  KEEP_BEFORE="$(mktemp -d)"
  cp -R "${OUT}/raw/rendered-before" "${OUT}/raw/render-before.tsv" "${KEEP_BEFORE}/"
fi
rm -rf "${OUT}"/{raw,tables.md,SHA256SUMS,env-manifest.json}
mkdir -p "${OUT}/raw/rendered-after" "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/routes-evidence.XXXXXX")"
trap 'rm -rf "${TMP}" "${KEEP_BEFORE}"' EXIT
python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json" --other "${OTHER}"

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
if [ -n "${KEEP_BEFORE}" ]; then
  mkdir -p "${OUT}/raw/rendered-before"
  cp -R "${KEEP_BEFORE}/rendered-before/." "${OUT}/raw/rendered-before/"
  cp "${KEEP_BEFORE}/render-before.tsv" "${OUT}/raw/render-before.tsv"
else
  mkdir -p "${TMP}/before" "${OUT}/raw/rendered-before"
  git -C "${REPO}" archive "${BEFORE}" | tar -x -C "${TMP}/before"
  render "${TMP}/before" "${OUT}/raw/render-before.tsv" "${OUT}/raw/rendered-before"
fi
render "${REPO}" "${OUT}/raw/render-after.tsv" "${OUT}/raw/rendered-after"

# the bundle: verified by the real script (network once, then the cache), its CRDs listed from the verified file
# a fresh cache directory: the evidence shows a real download that matched the pin, not a cached file
BUNDLE="$("${REPO}/scripts/platform/gateway-api-crds.sh" --cache "${TMP}/cache" 2>"${OUT}/raw/bundle-verify.log")"
sed -i "s#${TMP}#<tmp>#g; s#${REPO}#<repo>#g" "${OUT}/raw/bundle-verify.log"
python3 - "${BUNDLE}" "${OUT}/raw/bundle-crds.tsv" <<'PYEOF'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
rows = ["name\tgroup\tkind\tversions\tbundle_version\tchannel"]
for doc in re.split(r"^---\s*$", text, flags=re.M):
    if not re.search(r"^kind: CustomResourceDefinition\s*$", doc, re.M):
        continue
    name = re.search(r"^  name: (\S+)", doc, re.M).group(1)
    group = re.search(r"^  group: (\S+)", doc, re.M).group(1)
    kind = re.search(r"^    kind: (\S+)", doc, re.M).group(1)
    names, served = re.findall(r"^    name: (v\w+)\n", doc, re.M), re.findall(r"^    served: (\w+)", doc, re.M)
    versions = ",".join(n if s == "true" else f"{n} (not served)" for n, s in zip(names, served))
    bv = re.search(r"gateway.networking.k8s.io/bundle-version: (\S+)", doc).group(1)
    ch = re.search(r"gateway.networking.k8s.io/channel: (\S+)", doc)
    rows.append("\t".join([name, group, kind, versions, bv, ch.group(1) if ch else ""]))
open(sys.argv[2], "w").write("\n".join(rows) + "\n")
PYEOF

# the tests and their self-tests
rc=0
bash "${REPO}/scripts/platform/tests/crds_test.sh" --tsv "${OUT}/raw/crds-test.tsv" >"${OUT}/raw/crds-test.log" 2>&1 || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/crds-test.log"
rc=0
bash "${REPO}/scripts/platform/tests/crds_test.sh" --self-test >"${OUT}/raw/crds-selftest.log" 2>&1 || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/crds-selftest.log"
rc=0
"${REPO}/scripts/platform/tests/static-checks.sh" >"${OUT}/raw/static-checks.log" 2>&1 || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/static-checks.log"
rc=0
"${REPO}/scripts/platform/tests/static-checks.sh" --self-test >"${OUT}/raw/static-selftest.log" 2>&1 || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/static-selftest.log"

# the gate baseline and the parity against the other repository
git -C "${REPO}" show "${BEFORE}:.quality-gates/known-failures.txt" >"${OUT}/raw/known-failures-before.txt"
cp "${REPO}/.quality-gates/known-failures.txt" "${OUT}/raw/known-failures-after.txt"
rc=0
"${REPO}/scripts/parity-check.sh" --other "${OTHER}" >"${OUT}/raw/parity-after.txt" 2>&1 || rc=$?
echo "exit ${rc}" >>"${OUT}/raw/parity-after.txt"

python3 "${HERE}/evidence_tables.py" "${OUT}"
if python3 -c 'import PIL' 2>/dev/null; then
  mkdir -p "${OUT}/screenshots"
  rm -f "${OUT}"/screenshots/routes-*.png
  {
    echo "== bundle (fresh download, verified against the pin)"; cat "${OUT}/raw/bundle-verify.log"
    echo "== scripts/platform/tests/crds_test.sh"; cat "${OUT}/raw/crds-test.log"
    echo "== scripts/platform/tests/crds_test.sh --self-test"; cat "${OUT}/raw/crds-selftest.log"
    echo "== scripts/platform/tests/static-checks.sh --self-test"; cat "${OUT}/raw/static-selftest.log"
  } >"${TMP}/summary.log"
  python3 "${REPO}/scripts/evidence/term_shot.py" "${TMP}/summary.log" "${OUT}/screenshots/routes" --title "spec 006a: the pinned bundle and its tests (${REPO##*/})"
fi
(cd "${OUT}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT#"${REPO}/"}"
