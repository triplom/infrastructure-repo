#!/usr/bin/env bash
# Static checks for the KIND provisioning toolkit (spec 002). No Docker needed.
#
#   kind/tests/static-checks.sh [--root DIR]   check the repository (or a copy of it)
#   kind/tests/static-checks.sh --self-test    prove every check fails on a deliberate drift
#
# Checks: version pins, docs/versions.md in sync, one config per environment that matches docs/kind-clusters.md,
# scripts free of sudo/package managers/use-context/masked failures, no kubeconfig files in the repository root.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
ROOT="${REPO}"
MODE=check

while [ $# -gt 0 ]; do
  case "$1" in
    --root) ROOT="$(cd "$2" && pwd)"; shift 2 ;;
    --self-test) MODE=self-test; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "usage: $0 [--root DIR | --self-test]" >&2; exit 2 ;;
  esac
done

FAILS=0
ok() { echo "ok   $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }

list_files() {
  if git -C "${ROOT}" rev-parse --git-dir >/dev/null 2>&1; then
    git -C "${ROOT}" ls-files --cached --others --exclude-standard
  else
    (cd "${ROOT}" && find . -type f -not -path './.git/*' | sed 's|^\./||')
  fi
}

run_checks() {
  # shellcheck source=/dev/null
  . "${ROOT}/versions.env"
  local k
  for k in KIND_VERSION KIND_NODE_IMAGE KUBERNETES_VERSION KUBECTL_VERSION HELM_VERSION KUSTOMIZE_VERSION; do
    if [ -n "${!k:-}" ]; then ok "versions.env defines ${k}"; else fail "versions.env does not define ${k}"; fi
  done
  if [[ "${KIND_NODE_IMAGE:-}" =~ ^kindest/node:v${KUBERNETES_VERSION//./\\.}@sha256:[0-9a-f]{64}$ ]]; then
    ok "KIND_NODE_IMAGE is the node image of Kubernetes ${KUBERNETES_VERSION}, pinned by digest"
  else
    fail "KIND_NODE_IMAGE must be kindest/node:v${KUBERNETES_VERSION:-?}@sha256:<64 hex> (got '${KIND_NODE_IMAGE:-}')"
  fi

  # 1. no other file may name a different node image or kind version
  local f hit n_drift=0
  while IFS= read -r f; do
    case "${f}" in
      specs/*|.specify/*|.opencode/*|.tools/*|docs/security/*|scripts/ci/tests/fixtures/*|versions.env|docs/versions.md|kind/tests/static-checks.sh) continue ;;
    esac
    [ -f "${ROOT}/${f}" ] || continue
    while IFS= read -r hit; do
      [ -n "${hit}" ] || continue
      case "${hit}" in
        *"kindest/node:v${KUBERNETES_VERSION}") ;;
        *kindest/node:*) fail "${f}: node image differs from versions.env (${hit#*:})"; n_drift=$((n_drift + 1)) ;;
      esac
    done < <(grep -noE 'kindest/node:v[0-9]+\.[0-9]+\.[0-9]+' "${ROOT}/${f}" 2>/dev/null)
    while IFS= read -r hit; do
      [ -n "${hit}" ] || continue
      case "${hit}" in
        *"/v${KIND_VERSION}") ;;
        *) fail "${f}: kind version differs from versions.env (${hit#*:})"; n_drift=$((n_drift + 1)) ;;
      esac
    done < <(grep -noE '(kind/releases/download|kind\.sigs\.k8s\.io/dl)/v[0-9]+\.[0-9]+\.[0-9]+' "${ROOT}/${f}" 2>/dev/null)
  done < <(list_files)
  [ "${n_drift}" -eq 0 ] && ok "no file names a node image or kind version that differs from versions.env"

  # 2. docs/versions.md is generated from versions.env
  if [ -x "${ROOT}/scripts/gen-versions-doc.sh" ] && "${ROOT}/scripts/gen-versions-doc.sh" --check >/dev/null 2>&1; then
    ok "docs/versions.md is in sync with versions.env"
  else
    fail "docs/versions.md is missing or out of sync with versions.env (run scripts/gen-versions-doc.sh)"
  fi

  # 3. configs versus the port plan in docs/kind-clusters.md
  local py="${REPO}/.tools/venv/bin/python"
  [ -x "${py}" ] || py="$(command -v python3)"
  if out="$("${py}" - "${ROOT}" <<'PY'
import sys, os, glob
try:
    import yaml
except ImportError:
    print("FAIL python module 'yaml' not available (run scripts/ci/install-tools.sh gates)"); sys.exit(0)
root = sys.argv[1]
fails = []
doc = os.path.join(root, "docs", "kind-clusters.md")
rows = {}
if os.path.exists(doc):
    for line in open(doc):
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) == 7 and cells[0] in ("dev", "qa", "prod"):
            rows[cells[0]] = dict(zip(("env", "cluster", "context", "api", "nodeport", "http", "https"), cells))
else:
    fails.append("docs/kind-clusters.md is missing")
cfgdir = os.path.join(root, "kind", "clusters")
expected_files = {f"{e}-cluster-config.yaml" for e in ("dev", "qa", "prod")}
present = {os.path.basename(p) for p in glob.glob(os.path.join(cfgdir, "*"))}
for extra in sorted(present - expected_files):
    fails.append(f"kind/clusters/{extra}: not a dev/qa/prod config (other environments must not live next to the experiment clusters)")
seen_ports = {}
for env in ("dev", "qa", "prod"):
    path = os.path.join(cfgdir, f"{env}-cluster-config.yaml")
    if not os.path.exists(path):
        fails.append(f"kind/clusters/{env}-cluster-config.yaml is missing"); continue
    cfg = yaml.safe_load(open(path)) or {}
    tag = f"kind/clusters/{env}-cluster-config.yaml"
    if cfg.get("kind") != "Cluster": fails.append(f"{tag}: kind is not Cluster")
    row = rows.get(env)
    if row is None and os.path.exists(doc): fails.append(f"docs/kind-clusters.md has no row for {env}")
    if cfg.get("name") != f"{env}-cluster": fails.append(f"{tag}: name must be {env}-cluster (got {cfg.get('name')})")
    nodes = cfg.get("nodes") or []
    roles = [n.get("role") for n in nodes]
    if roles != ["control-plane", "worker", "worker"]: fails.append(f"{tag}: topology must be 1 control-plane + 2 workers (got {roles})")
    for n in nodes:
        if "image" in n: fails.append(f"{tag}: a node sets image (the node image comes only from versions.env)")
        if "extraMounts" in n: fails.append(f"{tag}: a node has extraMounts (host mounts are not allowed)")
    net = cfg.get("networking") or {}
    if net.get("apiServerAddress") != "127.0.0.1": fails.append(f"{tag}: apiServerAddress must be 127.0.0.1 (got {net.get('apiServerAddress')})")
    maps = []
    for n in nodes:
        maps += n.get("extraPortMappings") or []
    for m in maps:
        if m.get("listenAddress") != "127.0.0.1": fails.append(f"{tag}: port {m.get('hostPort')} must have listenAddress 127.0.0.1")
        if m.get("protocol") != "TCP": fails.append(f"{tag}: port {m.get('hostPort')} must set protocol TCP")
    ports = [net.get("apiServerPort")] + [m.get("hostPort") for m in maps]
    for p in ports:
        if p in seen_ports and seen_ports[p] != env: fails.append(f"{tag}: host port {p} is also used by {seen_ports[p]}")
        seen_ports[p] = env
    if row:
        if row["cluster"] != f"{env}-cluster": fails.append(f"docs/kind-clusters.md: cluster of {env} must be {env}-cluster")
        if row["context"] != f"kind-{env}-cluster": fails.append(f"docs/kind-clusters.md: context of {env} must be kind-{env}-cluster")
        if row["api"] != f"127.0.0.1:{net.get('apiServerPort')}": fails.append(f"docs/kind-clusters.md: API server of {env} is {row['api']}, config says 127.0.0.1:{net.get('apiServerPort')}")
        try:
            lo, hi = (int(x) for x in row["nodeport"].split("-"))
        except ValueError:
            lo = hi = -1
        want = {(p, p) for p in range(lo, hi + 1)} | {(80, int(row["http"])), (443, int(row["https"]))}
        have = {(m.get("containerPort"), m.get("hostPort")) for m in maps}
        if want != have:
            fails.append(f"{tag}: port mappings {sorted(have)} differ from docs/kind-clusters.md {sorted(want)}")
for f in fails: print("FAIL " + f)
if not fails: print("ok   cluster configs match docs/kind-clusters.md (topology, loopback addresses, ports, no image or mounts)")
PY
)"; then
    echo "${out}"
    if grep -q '^FAIL' <<<"${out}"; then FAILS=$((FAILS + $(grep -c '^FAIL' <<<"${out}"))); fi
  else
    fail "config check crashed"; echo "${out}"
  fi

  # 4. scripts: no installs, no sudo, no context switching, no masked failures, explicit kubeconfig
  local s pat bad code
  for s in kind/setup-kind.sh kind/teardown-kind.sh kind/lib/common.sh; do
    if [ ! -f "${ROOT}/${s}" ]; then fail "${s} is missing"; continue; fi
    bad=0
    code="$(sed '/^[[:space:]]*#/d' "${ROOT}/${s}")"
    while IFS= read -r pat; do
      if grep -qE "${pat}" <<<"${code}"; then fail "${s}: forbidden pattern /${pat}/"; bad=1; fi
    done < <(grep -vE '^[[:space:]]*(#|$)' "${HERE}/forbidden-patterns.txt")
    case "${s}" in
      kind/setup-kind.sh|kind/teardown-kind.sh)
        grep -q 'set -euo pipefail' "${ROOT}/${s}" || { fail "${s}: missing 'set -euo pipefail'"; bad=1; }
        grep -q -- '--kubeconfig' "${ROOT}/${s}" "${ROOT}/kind/lib/common.sh" 2>/dev/null || { fail "${s}: never passes --kubeconfig"; bad=1; } ;;
    esac
    [ "${bad}" -eq 0 ] && ok "${s}: no install, sudo, context switch or masked failure"
  done

  # 5. every file the toolkit needs must be tracked, not hidden by a .gitignore rule (CI only sees tracked files)
  if git -C "${ROOT}" rev-parse --git-dir >/dev/null 2>&1; then
    local ignored=0 rel
    for rel in kind/setup-kind.sh kind/teardown-kind.sh kind/lib/common.sh kind/tests/static-checks.sh kind/tests/lifecycle.sh \
      kind/tests/forbidden-patterns.txt scripts/gen-versions-doc.sh scripts/parity-check.sh scripts/parity-files.txt \
      scripts/evidence/env_manifest.py scripts/evidence/lifecycle_tables.py scripts/evidence/term_shot.py \
      docs/versions.md docs/kind-clusters.md docs/evidence.md kind/clusters/dev-cluster-config.yaml; do
      if git -C "${ROOT}" check-ignore -q "${rel}"; then fail "${rel} is matched by a .gitignore rule, so CI would not see it"; ignored=1; fi
    done
    [ "${ignored}" -eq 0 ] && ok "no file of the toolkit is hidden by .gitignore"
  fi

  # 6. credentials never in the repository root; per-cluster kubeconfig directory ignored
  if grep -qE '^[^/]*-cluster-kubeconfig' < <(list_files); then fail "a *-cluster-kubeconfig file is in the repository root"; else ok "no kubeconfig file in the repository root"; fi
  if grep -qxE '\.kube/?' "${ROOT}/.gitignore" 2>/dev/null; then ok ".kube/ is gitignored"; else fail ".gitignore does not ignore .kube/"; fi
}

self_test() {
  local tmp base work m rc out
  tmp="$(mktemp -d)"
  trap 'rm -rf "${tmp}"' RETURN
  base="${tmp}/base"; mkdir -p "${base}"
  local p
  for p in versions.env docs kind scripts src .gitignore; do [ -e "${REPO}/${p}" ] && cp -a "${REPO}/${p}" "${base}/"; done
  rm -rf "${base}/scripts/ci/tests/fixtures"
  if bash "${BASH_SOURCE[0]}" --root "${base}" >"${tmp}/base.log" 2>&1; then echo "ok   self-test: the unmodified copy passes"; else echo "FAIL self-test: the unmodified copy must pass"; cat "${tmp}/base.log"; return 1; fi
  local failed=0
  declare -a muts=(
    "pin drift|a node image other than the pin in a doc|echo 'image: kindest/node:v1.29.4' >> WORK/docs/extra.md"
    "docs drift|versions.env changed without regenerating docs/versions.md|sed -i 's/^KIND_VERSION=.*/KIND_VERSION=0.99.0/' WORK/versions.env"
    "port drift|a hostPort changed in a config|sed -i '0,/hostPort: 30000/s//hostPort: 30009/' WORK/kind/clusters/dev-cluster-config.yaml"
    "image in config|image: set on a node|sed -i '0,/- role: control-plane/s//- role: control-plane\\n  image: kindest\\/node:v1.32.2/' WORK/kind/clusters/dev-cluster-config.yaml"
    "script drift|a context switch added to setup-kind.sh|printf 'kubectl config %s-context kind-dev-cluster\\n' use >> WORK/kind/setup-kind.sh"
  )
  for m in "${muts[@]}"; do
    IFS='|' read -r name desc cmd <<<"${m}"
    work="${tmp}/work"; rm -rf "${work}"; cp -a "${base}" "${work}"
    eval "${cmd//WORK/${work}}"
    rc=0; out="$(bash "${BASH_SOURCE[0]}" --root "${work}" 2>&1)" || rc=$?
    if [ "${rc}" -ne 0 ] && grep -q '^FAIL' <<<"${out}"; then echo "ok   self-test: ${name} is detected (${desc})"; else echo "FAIL self-test: ${name} not detected (${desc})"; failed=1; fi
  done
  return "${failed}"
}

if [ "${MODE}" = self-test ]; then
  self_test
  exit $?
fi

run_checks
if [ "${FAILS}" -gt 0 ]; then echo "static checks: ${FAILS} failure(s)"; exit 1; fi
echo "static checks: all passed"
