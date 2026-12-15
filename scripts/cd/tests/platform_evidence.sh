#!/usr/bin/env bash
# Evidence of the chart pins of spec 006 (docs/evidence.md): the SHA-256 of a fresh download of each pinned chart, the digest the repository index publishes for that
# version, and what the chart says about itself (application version, Kubernetes constraint). Needs the network and Helm.
#
#   scripts/cd/tests/platform_evidence.sh --out DIR     writes DIR/charts.tsv and DIR/raw/ (the index excerpts, chart metadata) ; needs a clean tracked tree
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) [ -n "${2:-}" ] || { echo "usage: --out DIR" >&2; exit 2; }; mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --out DIR" >&2; exit 2 ;;
  esac
done
[ -n "${OUT}" ] || { echo "usage: $0 --out DIR" >&2; exit 2; }
for t in helm curl python3; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh smoke helm)" >&2; exit 2; }; done
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
  echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
  exit 2
fi
# shellcheck source=/dev/null
. "${REPO}/versions.env"
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
export HELM_CACHE_HOME="${WORK}/helm/cache" HELM_CONFIG_HOME="${WORK}/helm/config" HELM_DATA_HOME="${WORK}/helm/data"
mkdir -p "${OUT}/raw" "${WORK}/charts"
rm -f "${OUT}/charts.tsv" "${OUT}"/raw/chart-*.txt "${OUT}"/raw/index-*.txt
printf 'chart\tversion\trepository\tpinned_sha256\tdownloaded_sha256\tindex_sha256\tapp_version\tkube_version\n' >"${OUT}/charts.tsv"
for NAME in cert-manager traefik kube-prometheus-stack metrics-server; do
  P="$(printf '%s' "${NAME}" | tr 'a-z-' 'A-Z_')"
  V="${P}_CHART_VERSION"; V="${!V}"
  R="${P}_CHART_REPO"; R="${!R}"
  S="${P}_CHART_SHA256"; S="${!S}"
  helm pull "${NAME}" --repo "${R}" --version "${V}" --destination "${WORK}/charts" >/dev/null
  GOT="$(sha256sum "${WORK}/charts/${NAME}-${V}.tgz" | cut -d' ' -f1)"
  curl -fsSL --max-time 90 "${R}/index.yaml" -o "${WORK}/index-${NAME}.yaml"
  python3 - "${WORK}/index-${NAME}.yaml" "${NAME}" "${V}" >"${OUT}/raw/index-${NAME}.txt" <<'PYEOF'
import sys, yaml
d = yaml.safe_load(open(sys.argv[1]))
e = next(x for x in d["entries"][sys.argv[2]] if x["version"] == sys.argv[3])
print("name", e["name"]); print("version", e["version"]); print("appVersion", e.get("appVersion")); print("kubeVersion", e.get("kubeVersion")); print("created", e.get("created", "")[:10]); print("digest", e["digest"]); print("url", e["urls"][0])
PYEOF
  helm show chart "${WORK}/charts/${NAME}-${V}.tgz" >"${OUT}/raw/chart-${NAME}.txt"
  IDX="$(sed -n 's/^digest //p' "${OUT}/raw/index-${NAME}.txt")"
  APPV="$(sed -n 's/^appVersion //p' "${OUT}/raw/index-${NAME}.txt")"
  KV="$(sed -n 's/^kubeVersion //p' "${OUT}/raw/index-${NAME}.txt")"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "${NAME}" "${V}" "${R}" "${S}" "${GOT}" "${IDX}" "${APPV}" "${KV}" >>"${OUT}/charts.tsv"
done
python3 "${HERE}/evidence_tables.py" "${OUT}"
(cd "${OUT}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "wrote ${OUT#"${REPO}"/}/charts.tsv and regenerated tables.md"
