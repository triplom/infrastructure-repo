#!/usr/bin/env bash
# Acceptance test of the push CD scripts (spec 005) on REAL KIND clusters, GHCR images and a LOCAL bare repository as `origin` (no GitHub, no runner).
#
#   scripts/cd/tests/acceptance.sh [--all] [--evidence DIR] [--keep] [--use-existing] [--other DIR]
#
# Default: ONE throw-away cluster (dev): baseline apply, idempotence, the negative tests (what CI runs on a hosted runner). --all: three clusters (dev, qa, prod): also
# the promotions dev -> qa -> prod (commit, push, apply), the refused promotions and the Git-ahead recovery. --evidence DIR writes checks.tsv, sequence.csv,
# running.csv, negative.csv, recovery.csv, raw/, tables.md, screenshots and SHA256SUMS from a clean committed tree (docs/evidence.md).
# What it proves: each target cluster runs the registry digest of the tag Git says; a repeat changes nothing; every negative test fails with the documented exit code
# and leaves the specification of the cluster unchanged; a promotion commit that could not be applied is recovered by a re-run.
# Safety (principle IX): sandbox HOME with a seeded fake kubeconfig, KUBECONFIG unset, explicit kubeconfig files in a temporary directory; the user's real
# ~/.kube/config must be byte-identical afterwards. The clusters are created for the test and removed (unless --keep).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
# shellcheck source=/dev/null
. "${REPO}/versions.env"
export PATH="${REPO}/.tools/bin:${PATH}"
CD="${REPO}/scripts/cd"

ALL=0 EVID="" KEEP=0 USE_EXISTING=0 OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --all) ALL=1; shift ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --use-existing) USE_EXISTING=1; shift ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--all] [--evidence DIR] [--keep] [--use-existing] [--other DIR]" >&2; exit 2 ;;
  esac
done
ENVS=(dev)
if [ "${ALL}" = 1 ]; then ENVS=(dev qa prod); fi

# Three clusters, the platform, the applications and a monitoring stack need about 8 GB and the CPUs of the host. On a host that something else is using, the run does not fail in a way that
# says anything about the scripts (spec 007: swap full, load average 200, etcd timeouts), so it is refused before it creates anything. Override: ACCEPTANCE_ALLOW_BUSY_HOST=1.
if [ "${ALL}" = 1 ] && [ -z "${ACCEPTANCE_ALLOW_BUSY_HOST:-}" ]; then
  AVAIL_MIB="$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)"
  LOAD1="$(cut -d' ' -f1 /proc/loadavg)"
  if [ "${AVAIL_MIB}" -lt 8500 ] || [ "${LOAD1%%.*}" -ge 4 ]; then
    echo "REFUSING to run on a busy host: ${AVAIL_MIB} MiB available (8500 needed) and a one-minute load of ${LOAD1} (below 4 needed). Stop what else is running (IDE, other agents, containers) and retry." >&2
    exit 2
  fi
fi

if [ -n "${EVID}" ] && [ -z "${CD_ACCEPTANCE_CHILD:-}" ]; then
  [ "${ALL}" = 1 ] || { echo "REFUSING to write evidence without --all (the evidence run uses the three clusters)" >&2; exit 2; }
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}"/{acceptance.log,checks.tsv,sequence.csv,running.csv,negative.csv,recovery.csv,platform.csv,monitoring.csv,observe.csv,footprint.csv,host.csv,idempotence.csv,https.csv,routes.csv,charts.tsv,tables.md,SHA256SUMS,raw}
  rm -f "${EVID}"/screenshots/acceptance-*.png
  mkdir -p "${EVID}/raw"
  python3 "${HERE}/stub_test.py" --report "${EVID}/raw/stub-report.json" >"${EVID}/raw/stub-test.log" 2>&1 || { echo "REFUSING to continue: the stub test failed (raw/stub-test.log)" >&2; exit 2; }
  python3 "${HERE}/stub_test.py" --self-test >"${EVID}/raw/stub-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the stub test failed (raw/stub-selftest.log)" >&2; exit 2; }
  python3 "${HERE}/platform_stub_test.py" --report "${EVID}/raw/platform-stub-report.json" >"${EVID}/raw/platform-stub-test.log" 2>&1 || { echo "REFUSING to continue: the platform stub test failed (raw/platform-stub-test.log)" >&2; exit 2; }
  python3 "${HERE}/platform_stub_test.py" --self-test >"${EVID}/raw/platform-stub-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the platform stub test failed (raw/platform-stub-selftest.log)" >&2; exit 2; }
  python3 "${HERE}/monitoring_stub_test.py" --report "${EVID}/raw/monitoring-stub-report.json" >"${EVID}/raw/monitoring-stub-test.log" 2>&1 || { echo "REFUSING to continue: the monitoring stub test failed (raw/monitoring-stub-test.log)" >&2; exit 2; }
  python3 "${HERE}/monitoring_stub_test.py" --self-test >"${EVID}/raw/monitoring-stub-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the monitoring stub test failed (raw/monitoring-stub-selftest.log)" >&2; exit 2; }
  bash "${REPO}/scripts/platform/tests/secret_test.sh" --tsv "${EVID}/raw/secret-test.tsv" >"${EVID}/raw/secret-test.log" 2>&1 || { echo "REFUSING to continue: the Secret test failed (raw/secret-test.log)" >&2; exit 2; }
  bash "${REPO}/scripts/platform/tests/secret_test.sh" --self-test >"${EVID}/raw/secret-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the Secret test failed (raw/secret-selftest.log)" >&2; exit 2; }
  bash "${HERE}/static-checks.sh" >"${EVID}/raw/static-checks.log" 2>&1 || { echo "REFUSING to continue: the static checks fail (raw/static-checks.log)" >&2; exit 2; }
  bash "${HERE}/static-checks.sh" --self-test >"${EVID}/raw/static-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the static checks fails (raw/static-selftest.log)" >&2; exit 2; }
  args=(--all --evidence "${EVID}")
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  CD_ACCEPTANCE_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | sed -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" | tee "${EVID}/acceptance.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/acceptance.log" "${EVID}/screenshots/acceptance" --title "scripts/cd/tests/acceptance.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

for t in kind kubectl kustomize helm docker python3 curl git jq; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/cd-acceptance.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
mkdir -p "${KIND_KUBECONFIG_DIR}"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}/raw"
CHECKS=0
FAILED=0
STEP=""
OWNED=()
REAL_KUBECONFIG="${HOME}/.kube/config"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
export DOCKER_CONFIG="${DOCKER_CONFIG:-${HOME}/.docker}"
REAL_HOME="${HOME}"
export HOME="${TMP}/home"
unset KUBECONFIG
mkdir -p "${HOME}/.kube"
cat >"${HOME}/.kube/config" <<'KCEOF'
apiVersion: v1
kind: Config
current-context: fake-aks-prod
clusters:
- name: fake-aks-prod
  cluster:
    server: https://fake-aks-prod.invalid:443
contexts:
- name: fake-aks-prod
  context:
    cluster: fake-aks-prod
    user: fake-user
users:
- name: fake-user
  user: {}
KCEOF
chmod 600 "${HOME}/.kube/config"
SANDBOX_SHA_BEFORE="$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

step() { STEP="$1"; echo "-- $1"; }
check() {
  local desc="$1" result=ok; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else result=FAIL; echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
  printf '%s\t%s\t%s\n' "${STEP}" "${desc}" "${result}" >>"${DATA}/checks.tsv"
}
same() { [ "$1" = "$2" ]; }
kcfg() { printf '%s/%s-cluster.kubeconfig' "${KIND_KUBECONFIG_DIR}" "$1"; }
kk() { local e="$1"; shift; kubectl --kubeconfig "$(kcfg "${e}")" "$@"; }
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }
now_ms() { date +%s%3N; }
RC=0
OUT=""
SECS=0
RUNN=0
timed() { # CMD...: runs in the clone; sets RC, OUT (a file) and SECS (seconds, one decimal)
  local t0
  RUNN=$((RUNN + 1))
  OUT="${TMP}/run-${RUNN}.log"
  t0="$(now_ms)"
  RC=0
  env -C "${CLONE}" "$@" >"${OUT}" 2>&1 </dev/null || RC=$?
  SECS="$(awk -v a="$(now_ms)" -v b="${t0}" 'BEGIN {printf "%.1f", (a - b) / 1000}')"
}
# evidence never carries a home path or a host name (docs/evidence.md, rule 3): everything that is kept goes through redact
redact() { sed -e "s#${REPO}#<repo>#g" -e "s#${REAL_HOME}#~#g" -e "s#${TMP}#<tmp>#g"; }
keep() { redact <"${OUT}" >"$1"; } # keep FILE: the output of the last timed command, redacted
first_line() { # the first error line of the last timed command (or its first line), redacted, 200 characters at most
  local text line
  text="$(redact <"${OUT}")"
  line="$(grep -m1 -E '^(ERROR|FAIL)' <<<"${text}")" || line="$(sed -n '1p' <<<"${text}")"
  printf '%s' "${line:0:200}"
}
CLONE="${TMP}/clone"
ORIGIN="${TMP}/origin.git"
gc() { git -C "${CLONE}" "$@"; }
overlay_tag() { # ENV APP: the tag of the app in the overlay on origin/main
  gc fetch -q origin main
  gc show "origin/main:apps/$2/overlays/$1/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1
}
dep_tag() { kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
run_digest() { kk "$1" -n "$2-$1" get pods -l "app=$2" -o jsonpath='{range .items[?(@.status.phase=="Running")]}{.status.containerStatuses[0].imageID}{"\n"}{end}' | sed 's/.*@//' | sort -u | paste -sd, -; }
ready_of() { echo "$(kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.status.readyReplicas}')/$(kk "$1" -n "$2-$1" get deployment "$2" -o jsonpath='{.spec.replicas}')"; }
registry_digest() { bash "${REPO}/scripts/images/registry-exists.sh" "$1" "$2" 2>/dev/null; }
spec_fp() { # ENV: the specification of every deployment of the environment (generation and images): changes only when a spec changes
  local e="$1" a
  for a in app1 app2 php-web-app; do kk "${e}" -n "${a}-${e}" get deployment -o jsonpath='{range .items[*]}{.metadata.name}={.metadata.generation}:{.spec.template.spec.containers[*].image}{"\n"}{end}' 2>/dev/null; done | sort | sha256sum | cut -c1-16
}

# the platform (spec 006): the state a refused or repeated run must not change, and the probes through the Gateway
plat_state() { # ENV: the pods of cert-manager and Traefik (UIDs) and the CA secret: the same objects after an idempotent run
  local e="$1" ns
  { for ns in cert-manager traefik; do kk "${e}" -n "${ns}" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' 2>/dev/null; done
    kk "${e}" -n cert-manager get secret gitops-local-ca -o jsonpath='{.metadata.uid}' 2>/dev/null; } | sort | sha256sum | cut -d' ' -f1
}
plat_fp() { # ENV: plat_state plus the Helm revisions: changes when anything was installed, even to the same version
  local e="$1"
  { plat_state "${e}"; helm --kubeconfig "$(kcfg "${e}")" list -A -o json 2>/dev/null | jq -r '.[] | "\(.name)=\(.revision)"'; } | sort | sha256sum | cut -d' ' -f1
}
negative_p() { # CASE EXPECTED_EXIT ENV BEFORE_FP: like negative, for the platform
  local unchanged=yes
  [ "$(plat_fp "$3")" = "$4" ] || unchanged=no
  printf '%s,%s,%s,"%s",%s\n' "$1" "$2" "${RC}" "$(first_line | tr '"' "'")" "${unchanged}" >>"${DATA}/negative.csv"
  check "$1: exit ${RC} (expected $2) and the platform is $([ "${unchanged}" = yes ] && echo unchanged || echo CHANGED)" bash -c "[ '${RC}' = '$2' ] && [ '${unchanged}' = yes ]"
}
pw_absent() { # ENV: the Grafana password (read from the Secret into this shell only, handed to grep through a pattern file descriptor) is in no file of the clone and of the evidence
  local pw
  pw="$(kk "$1" -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d)"
  if grep -rqF -f <(printf '%s\n' "${pw}") "${CLONE}" "${DATA}" 2>/dev/null; then return 1; fi
  return 0
}
negative_m() { # CASE EXPECTED_EXIT ENV BEFORE_FP: like negative, for the monitoring
  local unchanged=yes
  [ "$(mon_fp "$3")" = "$4" ] || unchanged=no
  printf '%s,%s,%s,"%s",%s\n' "$1" "$2" "${RC}" "$(first_line | tr '"' "'")" "${unchanged}" >>"${DATA}/negative.csv"
  check "$1: exit ${RC} (expected $2) and the monitoring is $([ "${unchanged}" = yes ] && echo unchanged || echo CHANGED)" bash -c "[ '${RC}' = '$2' ] && [ '${unchanged}' = yes ]"
}
gw_ports() { case "$1" in dev) echo "8080 8443" ;; qa) echo "9080 9443" ;; prod) echo "10080 10443" ;; esac; } # HTTP and HTTPS host ports (docs/kind-clusters.md)
app_host() { if [ "$1" = prod ]; then echo "$2.gitops.local"; else echo "$2-$1.gitops.local"; fi; }
probe() { # ENV APP: HTTPS through the Gateway (name resolved to loopback, certificate verified against the CA of the cluster), the redirect on the plain port; one row of https.csv
  local e="$1" a="$2" hp sp host ca code="000" verify="-" issuer="-" rcode="000" rloc="-"
  read -r hp sp <<<"$(gw_ports "${e}")"
  host="$(app_host "${e}" "${a}")"
  ca="${TMP}/ca-${e}.crt"
  kk "${e}" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 -d >"${ca}"
  for _ in $(seq 1 30); do
    if curl -sv --max-time 10 --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/body-${e}-${a}" -w '%{http_code} %{ssl_verify_result}\n' "https://${host}:${sp}/health" >"${TMP}/curl-out" 2>"${TMP}/curl-err"; then
      read -r code verify <"${TMP}/curl-out"
      [ "${code}" = 200 ] && break
    fi
    sleep 2
  done
  issuer="$(sed -n 's/^\*[[:space:]]*issuer:[[:space:]]*//p' "${TMP}/curl-err" | head -1)"
  read -r rcode rloc <<<"$(curl -s --max-time 10 --resolve "${host}:${hp}:127.0.0.1" -o /dev/null -w '%{http_code} %{redirect_url}' "http://${host}:${hp}/")"
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${a}" "${host}" "${sp}" "${code}" "${verify}" "${issuer:-none}" "${rcode}" "${rloc}" >>"${DATA}/https.csv"
  check "${e}/${a}: https://${host}:${sp}/health answers 200 'ok', the certificate verifies against the CA of the cluster (status ${code}, verify result ${verify}, issuer ${issuer:-none}); http://${host}:${hp}/ answers 301 to https (status ${rcode})" \
    bash -c "[ '${code}' = 200 ] && [ '${verify}' = 0 ] && [ '${issuer}' = 'CN=gitops-local-ca' ] && grep -q ok '${TMP}/body-${e}-${a}' && [ '${rcode}' = 301 ] && [ '${rloc}' = 'https://${host}:${sp}/' ]"
}

# the monitoring (spec 007): the state a refused or repeated run must not change, and the probes of Prometheus and Grafana. Prometheus is asked through the API server's service proxy;
# the Grafana password is read only to prove that the Secret is what Grafana uses: it goes to curl through standard input, never an argument, and no status line carries it.
mon_state() { # ENV: the pods of the monitoring namespace (UIDs) and the Grafana Secret: the same objects after an idempotent run
  local e="$1"
  { kk "${e}" -n monitoring get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' 2>/dev/null
    kk "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.metadata.uid}' 2>/dev/null; } | sort | sha256sum | cut -d' ' -f1
}
mon_fp() { # ENV: mon_state plus the Helm revisions of the monitoring releases
  local e="$1"
  { mon_state "${e}"; helm --kubeconfig "$(kcfg "${e}")" list -A -o json 2>/dev/null | jq -r '.[] | select(.name == "kube-prometheus-stack" or .name == "metrics-server") | "\(.name)=\(.revision)"'; } | sort | sha256sum | cut -d' ' -f1
}
PROM_PROXY="/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy"
prom() { # ENV PATH_AND_QUERY: the answer of Prometheus
  kk "$1" get --raw "${PROM_PROXY}$2"
}
prom_value() { # ENV EXPRESSION: the first value of an instant query, or 0
  local e="$1" q out
  q="$(jq -rn --arg q "$2" '$q | @uri')"
  out="$(prom "${e}" "/api/v1/query?query=${q}" | jq -r '.data.result[0].value[1] // "0"')" || out=0
  printf '%s' "${out%%.*}"
}
grafana_curl() { # ENV CREDENTIALS(yes|wrong|none) PATH: HTTP status and body of Grafana through the Gateway, certificate verified against the CA of the cluster
  local e="$1" cred="$2" path="$3" host sp ca
  host="$(app_host "${e}" grafana)"
  read -r _ sp <<<"$(gw_ports "${e}")"
  ca="${TMP}/ca-${e}.crt"
  kk "${e}" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 -d >"${ca}"
  case "${cred}" in
    yes) kk "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d | { IFS= read -r PWV || [ -n "${PWV}" ]; printf 'user = "admin:%s"\n' "${PWV}"; } | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
    wrong) printf 'user = "admin:not-the-password"\n' | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
    *) curl -s --max-time 20 --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
  esac
}
echo 'phase,environment,app,overlay_tag,deployment_tag,running_digest,registry_digest,ready' >"${DATA}/running.csv"
echo 'epoch,mem_used_mib,mem_available_mib,swap_used_mib,load1' >"${DATA}/host.csv"
echo 'environment,release,chart,app_version,status,revision' >"${DATA}/monitoring.csv"
echo 'environment,targets_expected,targets_up,app_series,requests_total,rules_ok,grafana_health,grafana_login,grafana_wrong_login,dashboards,datasources,top_nodes' >"${DATA}/observe.csv"
echo 'environment,pod,cpu_millicores,memory_mib' >"${DATA}/footprint.csv"
echo 'environment,release,chart,app_version,status,revision' >"${DATA}/platform.csv"
echo 'component,environment,state_before,state_after,seconds' >"${DATA}/idempotence.csv"
echo 'environment,app,host,https_port,status,tls_verify_result,issuer,redirect_status,redirect_location' >"${DATA}/https.csv"
echo 'operation,environment,exit,seconds' >"${DATA}/sequence.csv"
echo 'case,expected_exit,exit,message,cluster_spec_unchanged' >"${DATA}/negative.csv"
echo 'step,exit,origin_head_moved,qa_cluster_tag,tag_in_git,note' >"${DATA}/recovery.csv"
printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
record() { # PHASE: running.csv rows
  local e a
  for e in "${ENVS[@]}"; do
    for a in app1 app2; do
      printf '%s,%s,%s,%s,%s,%s,%s,%s\n' "$1" "${e}" "${a}" "$(overlay_tag "${e}" "${a}")" "$(dep_tag "${e}" "${a}")" "$(run_digest "${e}" "${a}" | cut -c1-19)" "$(registry_digest "${a}" "$(dep_tag "${e}" "${a}")" | cut -c1-19)" "$(ready_of "${e}" "${a}")" >>"${DATA}/running.csv"
    done
  done
}
seq_row() { printf '%s,%s,%s,%s\n' "$1" "$2" "${RC}" "${SECS}" >>"${DATA}/sequence.csv"; }
negative() { # CASE EXPECTED_EXIT ENV BEFORE_FP: the last timed command is the negative test
  local unchanged=yes
  [ "$(spec_fp "$3")" = "$4" ] || unchanged=no
  printf '%s,%s,%s,"%s",%s\n' "$1" "$2" "${RC}" "$(first_line | tr '"' "'")" "${unchanged}" >>"${DATA}/negative.csv"
  check "$1: exit ${RC} (expected $2) and the cluster specification is $([ "${unchanged}" = yes ] && echo unchanged || echo CHANGED)" bash -c "[ '${RC}' = '$2' ] && [ '${unchanged}' = yes ]"
}
commit_push() { gc add -A && gc -c user.name=acceptance -c user.email=acceptance@users.noreply.github.com commit -q -m "$1" && gc push -q origin main && gc fetch -q origin main; }
reset_to() { gc reset -q --hard "$1" && gc push -q -f origin main && gc fetch -q origin main; }
set_tag() { # APP ENV TAG
  sed -i "s/^\( *newTag: *\)\"\{0,1\}[^\" #]*\"\{0,1\}/\1$3/" "${CLONE}/apps/$1/overlays/$2/kustomization.yaml"
}

cleanup() {
  local rc=$? e
  if [ -n "${SAMPLER:-}" ] && ! kill "${SAMPLER}" 2>/dev/null; then echo "note: the host sampler had stopped already" >&2; fi
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

OLD_TAG="sha-9422a87"
SAMPLER=""
sample_host() { # the load on the host every 15 s: memory used and available (MiB), swap used (MiB), one-minute load: numbers only (the capacity finding of spec 007)
  while :; do
    printf '%s,%s,%s\n' "$(date +%s)" "$(free -m | awk '/^Mem:/ {print $3 "," $7} /^Swap:/ {s = $3} END {print s}' | paste -sd, -)" "$(cut -d' ' -f1 /proc/loadavg)"
    sleep 15
  done
}

sample_host >>"${DATA}/host.csv" &
SAMPLER=$!

# The monitoring (spec 007) in three steps that every environment goes through: install, repeat, observe. Three complete stacks do not fit beside three clusters on the 16 GB host (the first
# attempt thrashed: etcd timeouts, restarted control planes), so dev releases its stack after its checks and qa and prod get theirs one at a time in step 8b (after the promotions: the baseline release of app2 in qa and prod exposes /metrics as text/html, which Prometheus 3 refuses), each released afterwards.
mon_install() { # ENV: apply-monitoring.sh from the published commit, and what must hold after it
  local e="$1" HEAD_NOW
  HEAD_NOW="$(gc rev-parse HEAD)"
  timed bash "${CD}/apply-monitoring.sh" --env "${e}" --kubeconfig "$(kcfg "${e}")" --timeout 900
  seq_row "monitoring" "${e}"
  keep "${DATA}/raw/monitoring-${e}.log"
  check "${e}: apply-monitoring.sh exits 0, prints the commit, finds both charts equal to their pins and ends with RESULT ok" bash -c "[ '${RC}' = 0 ] && grep -q '^COMMIT ${HEAD_NOW}' '${OUT}' && [ \"\$(grep -c 'matches the pin' '${OUT}')\" = 2 ] && grep -q '^RESULT ok env=${e}' '${OUT}'"
  helm --kubeconfig "$(kcfg "${e}")" list -A -o json | jq -r --arg e "${e}" '.[] | select(.name == "kube-prometheus-stack" or .name == "metrics-server") | [$e, .name, .chart, .app_version, .status, .revision] | @csv' >>"${DATA}/monitoring.csv"
  check "${e}: Helm reports kube-prometheus-stack and metrics-server deployed" bash -c "[ \"\$(grep '^\"${e}\"' '${DATA}/monitoring.csv' | grep -c deployed)\" = 2 ]"
  check "${e}: the ServiceMonitor CRD is the real one of the chart (its schema types the interval of an endpoint: a stub does not)" crd_is_real "${e}"
}
crd_is_real() { # ENV
  [ "$(kk "$1" get crd servicemonitors.monitoring.coreos.com -o jsonpath='{.spec.versions[0].schema.openAPIV3Schema.properties.spec.properties.endpoints.items.properties.interval.type}')" = string ]
}
mon_crd() { # ENV: only the ServiceMonitor CRD of the chart, taken from the download that was checked against its pin: the applications need it before their stack exists (the platform, the monitoring, the applications)
  local e="$1" w
  w="$(mktemp -d)"
  ( . "${CD}/lib.sh"; . "${REPO}/versions.env"; helm_private "${w}"; verify_chart "${w}" kube-prometheus-stack >/dev/null
    tar -xzOf "${w}/charts/kube-prometheus-stack-${KUBE_PROMETHEUS_STACK_CHART_VERSION}.tgz" kube-prometheus-stack/charts/crds/crds/crd-servicemonitors.yaml >"${w}/crd.yaml" )
  kk "${e}" apply --server-side --force-conflicts -f "${w}/crd.yaml" >/dev/null
  rm -rf "${w}"
  check "${e}: the ServiceMonitor CRD of the pinned chart is installed (the stack follows in step 8b)" crd_is_real "${e}"
}
mon_repeat() { # ENV: a second run succeeds and changes nothing
  local e="$1" ST
  ST="$(mon_state "${e}")"
  timed bash "${CD}/apply-monitoring.sh" --env "${e}" --kubeconfig "$(kcfg "${e}")" --timeout 900
  seq_row "monitoring-repeat" "${e}"
  printf '%s,%s,%s,%s,%s\n' monitoring "${e}" "${ST:0:12}" "$(mon_state "${e}" | cut -c1-12)" "${SECS}" >>"${DATA}/idempotence.csv"
  check "${e}: the repeat exits 0 and the pods of the monitoring namespace and the Grafana Secret are the same objects (the password was not regenerated)" bash -c "[ '${RC}' = 0 ] && [ '$(mon_state "${e}")' = '${ST}' ]"
}
mon_release() { # ENV: remove the stack to give its memory back (the CRDs stay, as Helm leaves them)
  local e="$1"
  helm --kubeconfig "$(kcfg "${e}")" uninstall kube-prometheus-stack --namespace monitoring --wait >/dev/null
  helm --kubeconfig "$(kcfg "${e}")" uninstall metrics-server --namespace kube-system --wait >/dev/null
  kk "${e}" delete namespace monitoring --wait=true --timeout=180s >/dev/null
  check "${e}: the stack is released (no pod in the namespace monitoring) before the next one starts" bash -c "[ \"\$(kubectl --kubeconfig '$(kcfg "${e}")' get namespace monitoring 2>&1 | grep -c NotFound)\" = 1 ]"
}
observe_env() { # ENV: what Prometheus and Grafana show about the applications of the environment, and the footprint of the stack
  local e="$1" a SPT WANT TUP SER REQ RULES GH GL GW GD DS DASH TOPN
  WANT="$(kk "${e}" get deployments -A -o json | jq -r '[.items[] | select(.metadata.namespace | test("^(app1|app2)-")) | .spec.replicas] | add')"
  read -r _ SPT <<<"$(gw_ports "${e}")"
  kk "${e}" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 -d >"${TMP}/ca-${e}.crt"
  for a in app1 app2; do
    for _ in 1 2 3 4 5 6 7 8; do curl -s --max-time 10 --resolve "$(app_host "${e}" "${a}"):${SPT}:127.0.0.1" --cacert "${TMP}/ca-${e}.crt" -o /dev/null "https://$(app_host "${e}" "${a}"):${SPT}/" || echo "note: a request for traffic failed"; done
  done
  TUP=0 SER=0 REQ=0 RULES=0
  for _ in $(seq 1 30); do
    TUP="$(prom_value "${e}" 'count(up{job=~"app1|app2"} == 1)')"
    SER="$(prom_value "${e}" 'count(app_request_count_total)')"
    REQ="$(prom_value "${e}" 'sum(app_request_count_total)')"
    RULES="$(prom "${e}" '/api/v1/rules' | jq -r '[.data.groups[] | select(.name == "gitops-apps") | .rules[] | select(.health == "ok")] | length' 2>/dev/null)" || RULES=0
    [ "${TUP}" = "${WANT}" ] && [ "${SER}" -gt 0 ] && [ "${RULES}" = 5 ] && break
    sleep 4
  done
  GH="000"
  for _ in $(seq 1 20); do GH="$(grafana_curl "${e}" none /api/health)" || GH=000; [ "${GH}" = 200 ] && break; sleep 3; done
  GL="$(grafana_curl "${e}" yes '/api/search?type=dash-db')" || GL=000
  DASH="$(jq -r '[.[] | .uid] | sort | join("+")' "${TMP}/grafana-body" 2>/dev/null)" || DASH=none
  GW="$(grafana_curl "${e}" wrong /api/search)" || GW=000
  GD="$(grafana_curl "${e}" yes /api/datasources)" || GD=000
  DS="$(jq -r '[.[] | .name] | sort | join("+")' "${TMP}/grafana-body" 2>/dev/null)" || DS=none
  TOPN=no
  if kk "${e}" top nodes >/dev/null 2>&1 && kk "${e}" top pods -A >/dev/null 2>&1; then TOPN=yes; fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${WANT}" "${TUP}" "${SER}" "${REQ}" "${RULES}" "${GH}" "${GL}" "${GW}" "${DASH}" "${DS}" "${TOPN}" >>"${DATA}/observe.csv"
  check "${e}: Prometheus scrapes app1 and app2 through their ServiceMonitors (${TUP} of ${WANT} targets up, one per replica) and holds the application metrics (${SER} series, ${REQ} requests counted)" bash -c "[ '${TUP}' = '${WANT}' ] && [ '${WANT}' -gt 0 ] && [ '${SER}' -gt 0 ] && [ '${REQ}' -gt 0 ]"
  check "${e}: the rule group gitops-apps holds its five rules, all healthy (${RULES})" same "${RULES}" 5
  check "${e}: Grafana over HTTPS through the Gateway: health ${GH}; the Secret's password is accepted (${GL}) and another is refused (${GW})" bash -c "[ '${GH}' = 200 ] && [ '${GL}' = 200 ] && [ '${GW}' = 401 ]"
  check "${e}: the dashboards of Git are loaded (${DASH}) and the only datasource is Prometheus (${DS}, status ${GD}): none for the Alertmanager that is not installed" bash -c "[ '${DASH}' = 'gitops-apps+gitops-resources' ] && [ '${DS}' = Prometheus ] && [ '${GD}' = 200 ]"
  check "${e}: kubectl top nodes and kubectl top pods work (metrics-server)" same "${TOPN}" yes
  check "${e}: the Grafana password is in no file of the repository clone and in no evidence file" pw_absent "${e}"
  kk "${e}" -n monitoring top pods --no-headers 2>/dev/null | awk -v e="${e}" '{gsub(/m/, "", $2); gsub(/Mi/, "", $3); printf "%s,%s,%s,%s\n", e, $1, $2, $3}' >>"${DATA}/footprint.csv"
}

echo "== push CD acceptance test (${ENVS[*]}), ArgoCD-free, $(git -C "${REPO}" rev-parse --short HEAD) ($(date -u +%Y-%m-%dT%H:%MZ))"

step "1. three throw-away clusters (spec 002), the pinned Gateway API CRDs (spec 006a), a local origin with a baseline: dev runs the current tags, qa and prod an older real release of app2 (${OLD_TAG})"
for e in "${ENVS[@]}"; do
  if cluster_exists "${e}-cluster"; then
    if [ "${USE_EXISTING}" = 0 ]; then echo "ERROR: ${e}-cluster already exists; use --use-existing or kind/teardown-kind.sh ${e}" >&2; exit 2; fi
    kind get kubeconfig --name "${e}-cluster" >"$(kcfg "${e}")"
    chmod 600 "$(kcfg "${e}")"
  else
    RC=0
    (cd "${REPO}" && kind/setup-kind.sh --timeout 420 "${e}") >"${TMP}/setup-${e}.log" 2>&1 || RC=$?
    check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${RC}" 0
    OWNED+=("${e}")
  fi
  RC=0
  bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "$(kcfg "${e}")" >"${TMP}/gateway-api-crds-${e}.log" 2>&1 || RC=$?
  check "${e}: scripts/platform/gateway-api-crds.sh --apply installs the pinned, verified Gateway API bundle (exit 0)" same "${RC}" 0
done
git init -q --bare -b main "${ORIGIN}"
mkdir -p "${CLONE}"
(cd "${REPO}" && git archive HEAD apps infrastructure versions.env scripts/images/images.tsv scripts/promote) | tar -x -C "${CLONE}"
git -C "${CLONE}" init -q -b main
gc remote add origin "${ORIGIN}"
gc add -A
gc -c user.name=acceptance -c user.email=acceptance@users.noreply.github.com commit -q -m "baseline: the manifests of main"
gc push -q origin main
gc fetch -q origin main
CURRENT_TAG="$(overlay_tag dev app2)"
check "the current tag of app2 in dev (${CURRENT_TAG}) is an immutable tag and differs from the baseline ${OLD_TAG}" bash -c "[[ '${CURRENT_TAG}' =~ ^sha-[0-9a-f]{7}\$ ]] && [ '${CURRENT_TAG}' != '${OLD_TAG}' ]"
if [ "${ALL}" = 1 ]; then
  for e in qa prod; do set_tag app2 "${e}" "${OLD_TAG}"; done
  commit_push "test baseline: qa and prod run an older real release of app2"
fi
BASE_SHA="$(gc rev-parse HEAD)"

step "1b. the platform of every environment (spec 006): scripts/cd/apply-platform.sh from the published commit; both charts are checked against their pins before anything is installed"
for e in "${ENVS[@]}"; do
  timed bash "${CD}/apply-platform.sh" --env "${e}" --kubeconfig "$(kcfg "${e}")" --timeout 300
  seq_row "platform" "${e}"
  keep "${DATA}/raw/platform-${e}.log"
  check "${e}: apply-platform.sh exits 0, prints the commit, finds both charts equal to their pins and ends with RESULT ok" bash -c "[ '${RC}' = 0 ] && grep -q '^COMMIT ${BASE_SHA}' '${OUT}' && [ \"\$(grep -c 'matches the pin' '${OUT}')\" = 2 ] && grep -q '^RESULT ok env=${e}' '${OUT}'"
  helm --kubeconfig "$(kcfg "${e}")" list -A -o json | jq -r --arg e "${e}" '.[] | [$e, .name, .chart, .app_version, .status, .revision] | @csv' >>"${DATA}/platform.csv"
  check "${e}: Helm reports cert-manager and traefik deployed" bash -c "grep -c 'deployed' <(grep '^\"${e}\"' '${DATA}/platform.csv') | grep -qx 2"
  check "${e}: the Gateway is Programmed, the wildcard certificate Ready and its issuer the local CA" bash -c "[ \"\$(kubectl --kubeconfig '$(kcfg "${e}")' -n traefik get gateway gitops-gateway -o jsonpath='{.status.conditions[?(@.type==\"Programmed\")].status}')\" = True ] && [ \"\$(kubectl --kubeconfig '$(kcfg "${e}")' -n traefik get certificate gitops-gateway-tls -o jsonpath='{.status.conditions[?(@.type==\"Ready\")].status}')\" = True ] && [ \"\$(kubectl --kubeconfig '$(kcfg "${e}")' -n traefik get certificate gitops-gateway-tls -o jsonpath='{.spec.issuerRef.name}')\" = gitops-local-ca ]"
done

step "1c. the monitoring (spec 007): scripts/cd/apply-monitoring.sh from the published commit on dev (both charts checked against their pins); qa and prod get the real ServiceMonitor CRD of the pinned chart now and their whole stack in step 8b, one stack at a time"
mon_install dev
if [ "${ALL}" = 1 ]; then
  for e in qa prod; do mon_crd "${e}"; done
fi

step "2. apply dev from the published commit: rollout finished, every running image is the registry's digest of the tag Git says"
for e in "${ENVS[@]}"; do
  timed bash "${CD}/apply-env.sh" --env "${e}" --all --kubeconfig "$(kcfg "${e}")" --rollout-timeout 240 --verify-registry
  seq_row "apply-baseline" "${e}"
  keep "${DATA}/raw/apply-baseline-${e}.log"
  check "${e}: apply-env.sh exits 0 and prints the commit it applied" bash -c "[ '${RC}' = 0 ] && grep -q '^COMMIT ${BASE_SHA}' '${OUT}' && grep -q '^RESULT ok env=${e}' '${OUT}'"
done
record baseline
for e in "${ENVS[@]}"; do
  for a in app1 app2; do
    check "baseline ${e}/${a}: the running digest is the registry digest of ${a}:$(overlay_tag "${e}" "${a}")" bash -c "[ -n '$(registry_digest "${a}" "$(overlay_tag "${e}" "${a}")")' ] && [ '$(run_digest "${e}" "${a}")' = '$(registry_digest "${a}" "$(overlay_tag "${e}" "${a}")")' ]"
  done
done

step "3. idempotence: a second apply changes no specification and still succeeds"
for e in "${ENVS[@]}"; do
  FP="$(spec_fp "${e}")"
  timed bash "${CD}/apply-env.sh" --env "${e}" --all --kubeconfig "$(kcfg "${e}")" --rollout-timeout 120
  seq_row "apply-repeat" "${e}"
  check "${e}: the repeat exits 0 and the specification fingerprint is unchanged" bash -c "[ '${RC}' = 0 ] && [ '$(spec_fp "${e}")' = '${FP}' ]"
done

step "3b. platform idempotence: a second run succeeds and changes nothing (the same pods, the same CA)"
for e in "${ENVS[@]}"; do
  ST="$(plat_state "${e}")"
  timed bash "${CD}/apply-platform.sh" --env "${e}" --kubeconfig "$(kcfg "${e}")" --timeout 300
  seq_row "platform-repeat" "${e}"
  printf '%s,%s,%s,%s,%s\n' platform "${e}" "${ST:0:12}" "$(plat_state "${e}" | cut -c1-12)" "${SECS}" >>"${DATA}/idempotence.csv"
  check "${e}: the repeat exits 0 and the pods of cert-manager and Traefik and the CA secret are the same objects" bash -c "[ '${RC}' = 0 ] && [ '$(plat_state "${e}")' = '${ST}' ]"
done

step "3b2. monitoring idempotence on dev: a second run succeeds and changes nothing (the same pods, the same Grafana Secret)"
mon_repeat dev

step "3c. HTTPS through the Gateway (spec 006): every application, name resolved to loopback, certificate verified against the CA of the cluster; the plain port redirects; an unknown host is a 404; every route is accepted by the controller"
for e in "${ENVS[@]}"; do
  for a in app1 app2 php-web-app; do probe "${e}" "${a}"; done
  read -r hp sp <<<"$(gw_ports "${e}")"
  UNKNOWN="$(curl -sk --max-time 10 --resolve "nope.gitops.local:${sp}:127.0.0.1" -o /dev/null -w '%{http_code}' "https://nope.gitops.local:${sp}/")" || UNKNOWN=000
  echo "${e},unknown-host,nope.gitops.local,${sp},${UNKNOWN},-,-,-,-" >>"${DATA}/https.csv"
  check "${e}: a request for an unknown host name is answered 404 (nothing else is exposed)" same "${UNKNOWN}" 404
done
echo 'environment,namespace,route,hostname,parent,backend,accepted,resolved_refs' >"${DATA}/routes.csv"
for e in "${ENVS[@]}"; do
  kk "${e}" get httproute -A -o json | jq -r --arg e "${e}" '.items[] | select(.metadata.namespace | test("^(app1|app2|php-web-app)-")) | [$e, .metadata.namespace, .metadata.name, (.spec.hostnames | join(" ")), (.spec.parentRefs[0] | "\(.namespace)/\(.name):\(.sectionName)"), (.spec.rules[0].backendRefs[0] | "\(.name):\(.port)"), ((.status.parents[0].conditions // []) | map(select(.type == "Accepted")) | (.[0].status // "none")), ((.status.parents[0].conditions // []) | map(select(.type == "ResolvedRefs")) | (.[0].status // "none"))] | @csv' >>"${DATA}/routes.csv"
done
check "every cluster holds the three HTTPRoutes of the applications (app1, app2, php-web-app): $((3 * ${#ENVS[@]})) in all" bash -c "[ \"\$(tail -n +2 '${DATA}/routes.csv' | wc -l)\" = $((3 * ${#ENVS[@]})) ]"
check "every route attaches to traefik/gitops-gateway:https and is Accepted and ResolvedRefs by the controller (in spec 006a, before the platform, none had a status)" bash -c "! tail -n +2 '${DATA}/routes.csv' | grep -v '\"traefik/gitops-gateway:https\",\"[a-z0-9-]*:80\",\"True\",\"True\"\$'"

step "3d. the applications are observed on dev (spec 007): ServiceMonitor targets up, application metrics and rules in Prometheus, Grafana over HTTPS with the Secret's password, the dashboards from Git, kubectl top"
observe_env dev

step "4. negative tests on dev: each fails with its exit code and leaves the cluster specification unchanged"
FP="$(spec_fp dev)"
DK="$(kcfg dev)"
# invalid manifest: a field the API server rejects (published, so only the manifest is at fault)
sed -i 's/^\( *replicas:\).*/\1 "many"/' "${CLONE}/apps/app1/overlays/dev/patches.yaml"
grep -q 'replicas: "many"' "${CLONE}/apps/app1/overlays/dev/patches.yaml" || { echo "test setup: the patch has no replicas line" >&2; exit 2; }
commit_push "test: invalid manifest"
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${DK}" --rollout-timeout 60
negative "an invalid manifest fails before anything is applied" 1 dev "${FP}"
reset_to "${BASE_SHA}"
set_tag app1 dev latest
commit_push "test: mutable tag"
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${DK}" --rollout-timeout 60
negative "a mutable tag (latest) is refused before any cluster call" 2 dev "${FP}"
reset_to "${BASE_SHA}"
set_tag app1 dev sha-0000000
commit_push "test: a tag that does not exist"
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${DK}" --rollout-timeout 60 --verify-registry
negative "a tag that is not in the registry is refused (--verify-registry) before anything is applied" 1 dev "${FP}"
reset_to "${BASE_SHA}"
timed bash "${CD}/apply-env.sh" --env qa --all --kubeconfig "${DK}" --rollout-timeout 60
negative "the kubeconfig of dev used for qa is refused" 2 dev "${FP}"
if [ "${ALL}" = 1 ]; then
  python3 - "${DK}" "$(kcfg qa)" "${TMP}/stale.kubeconfig" <<'PYEOF'
import re, sys
dev, qa, out = sys.argv[1:4]
ca = re.search(r"certificate-authority-data: (\S+)", open(qa).read()).group(1)
open(out, "w").write(re.sub(r"certificate-authority-data: \S+", "certificate-authority-data: " + ca, open(dev).read()))
PYEOF
else
  python3 - "${DK}" "${TMP}/stale.kubeconfig" <<'PYEOF'
import re, sys
t = open(sys.argv[1]).read()
open(sys.argv[2], "w").write(re.sub(r"certificate-authority-data: \S+", "certificate-authority-data: " + "A" * 8, t))
PYEOF
fi
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${TMP}/stale.kubeconfig" --rollout-timeout 60
negative "a kubeconfig whose certificate does not match the cluster (a re-created cluster) fails loudly" 1 dev "${FP}"
echo "# dirty" >>"${CLONE}/apps/app1/base/service.yaml"
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${DK}" --rollout-timeout 60
negative "a dirty working tree is refused" 2 dev "${FP}"
gc checkout -q -- apps/app1/base/service.yaml
set_tag app1 dev sha-1234567
gc -c user.name=acceptance -c user.email=acceptance@users.noreply.github.com commit -q -am "test: unpublished"
timed bash "${CD}/apply-env.sh" --env dev --all --kubeconfig "${DK}" --rollout-timeout 60
negative "a commit that is not on origin/main is refused" 2 dev "${FP}"
reset_to "${BASE_SHA}"
# a nonexistent tag without the registry check: the API accepts it, the pods cannot start, the rollout times out and the job fails
FP2="$(spec_fp dev)"
set_tag app1 dev sha-0000000
commit_push "test: nonexistent tag, no registry check"
timed bash "${CD}/apply-env.sh" --env dev --app app1 --kubeconfig "${DK}" --rollout-timeout 30
seq_row "apply-bad-tag" dev
keep "${DATA}/raw/apply-bad-tag.log"
printf '%s,%s,%s,"%s",%s\n' "a nonexistent tag without the registry check ends in ImagePullBackOff: the rollout times out and the job fails" 1 "${RC}" "$(first_line | tr '"' "'")" "no (the Deployment was applied and never became ready)" >>"${DATA}/negative.csv"
check "a nonexistent tag: the rollout times out and the job fails (exit ${RC}, expected 1); the Deployment spec did change, the pods cannot start" bash -c "[ '${RC}' = 1 ] && [ '$(spec_fp dev)' != '${FP2}' ] && grep -q 'did not finish its rollout' '${OUT}'"
reset_to "${BASE_SHA}"
timed bash "${CD}/apply-env.sh" --env dev --app app1 --kubeconfig "${DK}" --rollout-timeout 120
seq_row "apply-recover" dev
check "the next apply of the good commit recovers the environment (exit 0, app1 ready)" bash -c "[ '${RC}' = 0 ] && [ '$(ready_of dev app1)' = '1/1' ]"

step "4b. negative tests of the platform on dev: each fails with its exit code and the platform stays as it was"
PF="$(plat_fp dev)"
sed -i 's/^TRAEFIK_CHART_SHA256=.*/TRAEFIK_CHART_SHA256=0000000000000000000000000000000000000000000000000000000000000000/' "${CLONE}/versions.env"
commit_push "test: a wrong chart pin"
timed bash "${CD}/apply-platform.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_p "a chart whose SHA-256 differs from the pin is refused and nothing is installed" 1 dev "${PF}"
check "the refusal names the chart, the downloaded digest and the pin" bash -c "grep -q 'traefik' '${OUT}' && grep -q 'the pin in versions.env is 0000' '${OUT}'"
reset_to "${BASE_SHA}"
echo "# dirty" >>"${CLONE}/infrastructure/traefik/values.yaml"
timed bash "${CD}/apply-platform.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_p "a dirty working tree is refused" 2 dev "${PF}"
gc checkout -q -- infrastructure/traefik/values.yaml
echo "# local" >>"${CLONE}/infrastructure/traefik/values.yaml"
gc -c user.name=acceptance -c user.email=acceptance@users.noreply.github.com commit -q -am "test: unpublished platform change"
timed bash "${CD}/apply-platform.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_p "a commit that is not on origin/main is refused" 2 dev "${PF}"
reset_to "${BASE_SHA}"
timed bash "${CD}/apply-platform.sh" --env qa --kubeconfig "${DK}" --timeout 60
negative_p "the kubeconfig of dev used for qa is refused" 2 dev "${PF}"

step "4c. negative tests of the monitoring on dev: each fails with its exit code and the monitoring stays as it was"
MF="$(mon_fp dev)"
sed -i 's/^METRICS_SERVER_CHART_SHA256=.*/METRICS_SERVER_CHART_SHA256=0000000000000000000000000000000000000000000000000000000000000000/' "${CLONE}/versions.env"
commit_push "test: a wrong metrics-server chart pin"
timed bash "${CD}/apply-monitoring.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_m "a chart whose SHA-256 differs from the pin is refused and nothing is installed" 1 dev "${MF}"
check "the refusal names the chart, the downloaded digest and the pin" bash -c "grep -q 'metrics-server' '${OUT}' && grep -q 'the pin in versions.env is 0000' '${OUT}'"
reset_to "${BASE_SHA}"
echo "# dirty" >>"${CLONE}/infrastructure/monitoring/values.yaml"
timed bash "${CD}/apply-monitoring.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_m "a dirty working tree is refused" 2 dev "${MF}"
gc checkout -q -- infrastructure/monitoring/values.yaml
echo "# local" >>"${CLONE}/infrastructure/monitoring/values.yaml"
gc -c user.name=acceptance -c user.email=acceptance@users.noreply.github.com commit -q -am "test: unpublished monitoring change"
timed bash "${CD}/apply-monitoring.sh" --env dev --kubeconfig "${DK}" --timeout 60
negative_m "a commit that is not on origin/main is refused" 2 dev "${MF}"
reset_to "${BASE_SHA}"
timed bash "${CD}/apply-monitoring.sh" --env qa --kubeconfig "${DK}" --timeout 60
negative_m "the kubeconfig of dev used for qa is refused" 2 dev "${MF}"

if [ "${ALL}" = 1 ]; then
  step "4d. the monitoring of dev is released: from here on at most one stack runs beside the three clusters"
  mon_release dev
fi

if [ "${ALL}" = 1 ]; then
  step "5. promote dev to qa: commit the tags of dev to origin/main, push, apply the qa overlays of THAT commit; only qa moves"
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  FP_DEV="$(spec_fp dev)"
  FP_PROD="$(spec_fp prod)"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "$(kcfg qa)" --rollout-timeout 240 --verify-registry
  seq_row "promote-dev-to-qa" qa
  keep "${DATA}/raw/promote-dev-to-qa.log"
  ORIGIN_AFTER="$(git -C "${ORIGIN}" rev-parse main)"
  check "promote-apply.sh exits 0 and prints PUSHED before the COMMIT it applies" bash -c "[ '${RC}' = 0 ] && grep -q '^PUSHED ${ORIGIN_AFTER}' '${OUT}' && grep -q '^COMMIT ${ORIGIN_AFTER}' '${OUT}'"
  check "the promotion commit changes exactly the qa overlay of app2, one line, without [skip ci]" bash -c "[ \"\$(git -C '${ORIGIN}' diff --name-only ${ORIGIN_BEFORE} ${ORIGIN_AFTER})\" = 'apps/app2/overlays/qa/kustomization.yaml' ] && [ \"\$(git -C '${ORIGIN}' diff -U0 ${ORIGIN_BEFORE} ${ORIGIN_AFTER} | grep -c '^[-+] ')\" = 2 ] && ! git -C '${ORIGIN}' log -1 --format=%B ${ORIGIN_AFTER} | grep -q 'skip ci'"
  record after-dev-to-qa
  check "qa runs the registry digest of app2:${CURRENT_TAG}" bash -c "[ '$(run_digest qa app2)' = '$(registry_digest app2 "${CURRENT_TAG}")' ]"
  check "dev and prod did not move" bash -c "[ '$(spec_fp dev)' = '${FP_DEV}' ] && [ '$(spec_fp prod)' = '${FP_PROD}' ]"
  gc fetch -q origin main && gc merge -q --ff-only origin/main

  step "6. promote qa to prod, then the repeat: nothing to promote, still applies"
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  timed bash "${CD}/promote-apply.sh" --from qa --to prod --all --kubeconfig "$(kcfg prod)" --rollout-timeout 240 --verify-registry
  seq_row "promote-qa-to-prod" prod
  keep "${DATA}/raw/promote-qa-to-prod.log"
  ORIGIN_AFTER="$(git -C "${ORIGIN}" rev-parse main)"
  check "promote-apply.sh exits 0 and the commit changes exactly the prod overlay of app2" bash -c "[ '${RC}' = 0 ] && [ \"\$(git -C '${ORIGIN}' diff --name-only ${ORIGIN_BEFORE} ${ORIGIN_AFTER})\" = 'apps/app2/overlays/prod/kustomization.yaml' ]"
  record after-qa-to-prod
  check "prod runs the registry digest of app2:${CURRENT_TAG}" bash -c "[ '$(run_digest prod app2)' = '$(registry_digest app2 "${CURRENT_TAG}")' ]"
  check "after both promotions the three overlays and the three running digests of app2 agree" bash -c "[ '$(overlay_tag dev app2)' = '$(overlay_tag qa app2)' ] && [ '$(overlay_tag qa app2)' = '$(overlay_tag prod app2)' ] && [ '$(run_digest dev app2)' = '$(run_digest qa app2)' ] && [ '$(run_digest qa app2)' = '$(run_digest prod app2)' ]"
  gc fetch -q origin main && gc merge -q --ff-only origin/main
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  FP_QA="$(spec_fp qa)"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "$(kcfg qa)" --rollout-timeout 120
  seq_row "promote-repeat" qa
  check "a second dev to qa: exit 0, no new commit, nothing to promote, the apply still ran, the specification is unchanged" bash -c "[ '${RC}' = 0 ] && [ \"\$(git -C '${ORIGIN}' rev-parse main)\" = '${ORIGIN_BEFORE}' ] && grep -q 'nothing to promote' '${OUT}' && grep -q '^RESULT ok env=qa' '${OUT}' && [ '$(spec_fp qa)' = '${FP_QA}' ]"

  step "7. refused promotions change nothing"
  timed bash "${CD}/promote-apply.sh" --from dev --to prod --all --kubeconfig "$(kcfg prod)"
  check "dev straight to prod: exit 2" bash -c "[ '${RC}' = 2 ] && grep -q 'not allowed' '${OUT}'"
  GOOD_SHA="$(git -C "${ORIGIN}" rev-parse main)"
  set_tag app1 dev latest
  commit_push "test: mutable tag in dev"
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  FP_QA="$(spec_fp qa)"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "$(kcfg qa)"
  check "a mutable tag in the source overlay: exit 2, no commit, qa unchanged" bash -c "[ '${RC}' = 2 ] && [ \"\$(git -C '${ORIGIN}' rev-parse main)\" = '${ORIGIN_BEFORE}' ] && [ '$(spec_fp qa)' = '${FP_QA}' ]"
  reset_to "${GOOD_SHA}"
  ORIGIN_BEFORE="${GOOD_SHA}"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "$(kcfg prod)"
  check "the kubeconfig of prod used for a promotion to qa: exit 2 before any commit" bash -c "[ '${RC}' = 2 ] && [ \"\$(git -C '${ORIGIN}' rev-parse main)\" = '${ORIGIN_BEFORE}' ]"

  step "8. Git ahead of the cluster: the commit is pushed, the apply cannot reach the cluster, a re-run converges"
  RECOVERY_BASE="$(gc rev-parse HEAD)"
  set_tag app2 qa "${OLD_TAG}"
  commit_push "test baseline: qa back to an older release of app2"
  timed bash "${CD}/apply-env.sh" --env qa --app app2 --kubeconfig "$(kcfg qa)" --rollout-timeout 240
  check "qa runs ${OLD_TAG} again (baseline of the recovery test)" bash -c "[ '${RC}' = 0 ] && [ '$(dep_tag qa app2)' = '${OLD_TAG}' ]"
  python3 - "$(kcfg qa)" "$(kcfg prod)" "${TMP}/stale-qa.kubeconfig" <<'PYEOF'
import re, sys
qa, prod, out = sys.argv[1:4]
ca = re.search(r"certificate-authority-data: (\S+)", open(prod).read()).group(1)
open(out, "w").write(re.sub(r"certificate-authority-data: \S+", "certificate-authority-data: " + ca, open(qa).read()))
PYEOF
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "${TMP}/stale-qa.kubeconfig" --rollout-timeout 60
  keep "${DATA}/raw/recovery-failed-apply.log"
  MOVED=no
  [ "$(git -C "${ORIGIN}" rev-parse main)" = "${ORIGIN_BEFORE}" ] || MOVED=yes
  printf '%s,%s,%s,%s,%s,%s\n' "promote with a kubeconfig that cannot reach the cluster" "${RC}" "${MOVED}" "$(dep_tag qa app2)" "$(git -C "${ORIGIN}" show main:apps/app2/overlays/qa/kustomization.yaml | sed -n 's/^ *newTag: *\([^ #]*\).*/\1/p' | head -1)" "Git ahead of the cluster" >>"${DATA}/recovery.csv"
  check "the apply fails (exit 1), the promotion commit is already on origin/main, qa still runs ${OLD_TAG}, and the job says Git is ahead of the cluster" bash -c "[ '${RC}' = 1 ] && [ '${MOVED}' = yes ] && [ '$(dep_tag qa app2)' = '${OLD_TAG}' ] && grep -q 'Git is ahead of the cluster' '${OUT}'"
  gc fetch -q origin main && gc reset -q --hard origin/main
  ORIGIN_BEFORE="$(git -C "${ORIGIN}" rev-parse main)"
  timed bash "${CD}/promote-apply.sh" --from dev --to qa --all --kubeconfig "$(kcfg qa)" --rollout-timeout 240
  seq_row "recovery-rerun" qa
  keep "${DATA}/raw/recovery-rerun.log"
  printf '%s,%s,%s,%s,%s,%s\n' "re-run with the good kubeconfig" "${RC}" "$([ "$(git -C "${ORIGIN}" rev-parse main)" = "${ORIGIN_BEFORE}" ] && echo no || echo yes)" "$(dep_tag qa app2)" "$(overlay_tag qa app2)" "nothing to promote, apply converges" >>"${DATA}/recovery.csv"
  check "the re-run finds nothing to promote, makes no commit, applies origin/main and qa runs ${CURRENT_TAG} again" bash -c "[ '${RC}' = 0 ] && grep -q 'nothing to promote' '${OUT}' && [ \"\$(git -C '${ORIGIN}' rev-parse main)\" = '${ORIGIN_BEFORE}' ] && [ '$(dep_tag qa app2)' = '${CURRENT_TAG}' ] && [ '$(run_digest qa app2)' = '$(registry_digest app2 "${CURRENT_TAG}")' ]"
  : "${RECOVERY_BASE}"
fi

if [ "${ALL}" = 1 ]; then
  step "8b. the monitoring of qa and prod, one stack at a time (spec 007), now that every application runs its current release: the same script and the same checks as dev, then the stack is released before the next starts"
  for e in qa prod; do
    mon_install "${e}"
    mon_repeat "${e}"
    observe_env "${e}"
    mon_release "${e}"
  done
fi

step "9. nothing left behind"
if [ "${KEEP}" = 0 ]; then
  for e in "${OWNED[@]}"; do
    if ! bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1; then echo "WARNING: could not remove ${e}-cluster" >&2; fi
  done
  none_left() { local e; for e in "${OWNED[@]}"; do if cluster_exists "${e}-cluster"; then return 1; fi; done; return 0; }
  check "the clusters created by the test are removed" none_left
  OWNED=()
fi
check "the sandbox kubeconfig is byte-identical" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the user's real ~/.kube/config is byte-identical" same "$(HOME="${REAL_HOME}" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi')" "${REAL_SHA_BEFORE}"
echo "== push CD acceptance test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
