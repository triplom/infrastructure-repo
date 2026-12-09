#!/usr/bin/env bash
# Smoke test of freshly built images against the app contract (docs/app-contract.md). Needs Docker and curl.
#
#   scripts/images/smoke.sh app <name> <image-ref>         app1 / app2: /, /health, /metrics, non-root
#   scripts/images/smoke.sh php <fpm-ref> <nginx-ref>      PHP pair through nginx and php-fpm: HTML page /, /api/info, /health, /healthz, 404, non-root
#
# Output: one line "SMOKE <image> <check> <ok|FAIL> <http status or detail>" per check. Exit 0 when all pass, 1 otherwise, 2 on usage errors.
# Containers listen on 127.0.0.1 only and are always removed.
set -euo pipefail

command -v docker >/dev/null || { echo "ERROR: docker not found" >&2; exit 2; }
command -v curl >/dev/null || { echo "ERROR: curl not found" >&2; exit 2; }

FAILS=0
CONTAINERS=()
NETWORKS=()

cleanup() {
  local c n
  for c in "${CONTAINERS[@]}"; do docker rm -f "${c}" >/dev/null 2>&1 || echo "WARNING: could not remove container ${c}" >&2; done
  for n in "${NETWORKS[@]}"; do docker network rm "${n}" >/dev/null 2>&1 || echo "WARNING: could not remove network ${n}" >&2; done
}
trap cleanup EXIT

report() { # IMAGE CHECK RESULT DETAIL
  printf 'SMOKE %s %s %s %s\n' "$1" "$2" "$3" "$4"
  if [ "$3" != ok ]; then FAILS=$((FAILS + 1)); fi
}

host_port() { docker port "$1" "$2/tcp" | sed -n 's/^127\.0\.0\.1:\([0-9][0-9]*\)$/\1/p' | head -1; }

wait_http() { # URL SECONDS
  local end=$((SECONDS + $2))
  while [ "${SECONDS}" -lt "${end}" ]; do
    if curl -fsS -o /dev/null --max-time 2 "$1" 2>/dev/null; then return 0; fi
    sleep 1
  done
  return 1
}

http_get() { # URL -> sets BODY, CODE and CTYPE (content type)
  local out file hdr
  file="$(mktemp)"
  hdr="$(mktemp)"
  out="$(curl -sS -D "${hdr}" -o "${file}" -w '%{http_code}' --max-time 5 "$1" 2>/dev/null)" || out=000
  CODE="${out}"
  BODY="$(cat "${file}")"
  CTYPE="$(tr -d '\r' <"${hdr}" | awk -F': ' 'tolower($1) == "content-type" {print tolower($2); exit}')"
  rm -f "${file}" "${hdr}"
}

json_has() { # BODY key=value ...
  python3 - "$@" <<'PY'
import json, sys
try:
    d = json.loads(sys.argv[1])
except ValueError:
    sys.exit(1)
for kv in sys.argv[2:]:
    k, _, v = kv.partition("=")
    if k not in d or (v and str(d[k]) != v):
        sys.exit(1)
PY
}

non_root() { # NAME CONTAINER
  local configured uid
  configured="$(docker inspect --format '{{.Config.User}}' "$2")"
  uid="$(docker exec "$2" id -u 2>/dev/null)" || uid=""
  if [ -n "${configured}" ] && [ "${configured%%:*}" != 0 ] && [ "${configured%%:*}" != root ] && [ -n "${uid}" ] && [ "${uid}" != 0 ]; then
    report "$1" non-root ok "uid=${uid}"
  else
    report "$1" non-root FAIL "configured user '${configured}', running uid '${uid}'"
  fi
}

smoke_app() { # NAME REF
  local name="$1" ref="$2" c port base
  c="smoke-${name}-$$"
  CONTAINERS+=("${c}")
  docker run -d --name "${c}" -e APP_NAME="${name}" -e ENVIRONMENT=smoke -p 127.0.0.1::8080 "${ref}" >/dev/null
  port="$(host_port "${c}" 8080)"
  base="http://127.0.0.1:${port}"
  if ! wait_http "${base}/health" 40; then
    report "${name}" start FAIL "/health did not return 200 within 40 s"
    docker logs "${c}" 2>&1 | tail -5 | sed 's/^/    /'
    return
  fi
  report "${name}" start ok "port ${port}"
  http_get "${base}/"
  if [ "${CODE}" = 200 ] && json_has "${BODY}" "app=${name}" version "environment=smoke"; then report "${name}" "GET /" ok "${CODE}"; else report "${name}" "GET /" FAIL "${CODE} ${BODY:0:120}"; fi
  http_get "${base}/health"
  if [ "${CODE}" = 200 ] && json_has "${BODY}" status=ok; then report "${name}" "GET /health" ok "${CODE}"; else report "${name}" "GET /health" FAIL "${CODE} ${BODY:0:120}"; fi
  http_get "${base}/metrics"
  if [ "${CODE}" = 200 ] && grep -q '^app_request_count_total' <<<"${BODY}" && grep -q '^app_request_latency_seconds_count' <<<"${BODY}"; then report "${name}" "GET /metrics" ok "${CODE}"; else report "${name}" "GET /metrics" FAIL "${CODE} ${BODY:0:120}"; fi
  non_root "${name}" "${c}"
}

smoke_php() { # FPM_REF NGINX_REF
  local fpm_ref="$1" nginx_ref="$2" net fpm web port base
  net="smoke-net-$$"
  fpm="smoke-fpm-$$"
  web="smoke-nginx-$$"
  docker network create "${net}" >/dev/null
  NETWORKS+=("${net}")
  CONTAINERS+=("${fpm}" "${web}")
  docker run -d --name "${fpm}" --network "${net}" --network-alias fpm -e APP_NAME=php-web-app -e ENVIRONMENT=smoke "${fpm_ref}" >/dev/null
  docker run -d --name "${web}" --network "${net}" -e FPM_UPSTREAM=fpm:9000 -p 127.0.0.1::8080 "${nginx_ref}" >/dev/null
  port="$(host_port "${web}" 8080)"
  base="http://127.0.0.1:${port}"
  if ! wait_http "${base}/healthz" 40; then
    report php-web-app start FAIL "/healthz did not return 200 within 40 s"
    docker logs "${web}" 2>&1 | tail -5 | sed 's/^/    /'
    return
  fi
  report php-web-app start ok "port ${port}"
  http_get "${base}/healthz"
  if [ "${CODE}" = 200 ]; then report php-web-app "GET /healthz" ok "${CODE}"; else report php-web-app "GET /healthz" FAIL "${CODE}"; fi
  if wait_http "${base}/health" 30; then :; fi
  http_get "${base}/health"
  if [ "${CODE}" = 200 ] && json_has "${BODY}" status=ok; then report php-web-app "GET /health (nginx -> php-fpm)" ok "${CODE}"; else report php-web-app "GET /health (nginx -> php-fpm)" FAIL "${CODE} ${BODY:0:120}"; fi
  local ver
  ver="$(docker exec "${fpm}" printenv APP_VERSION)"
  http_get "${base}/"
  if [ "${CODE}" = 200 ] && [[ "${CTYPE}" == text/html* ]] && grep -q 'php-web-app' <<<"${BODY}" && grep -q "${ver}" <<<"${BODY}" && grep -q 'smoke' <<<"${BODY}"; then
    report php-web-app "GET / (HTML page shows name, version ${ver}, environment)" ok "${CODE} ${CTYPE%%;*}"
  else
    report php-web-app "GET / (HTML page shows name, version ${ver}, environment)" FAIL "${CODE} ${CTYPE} ${BODY:0:80}"
  fi
  if grep -q '<meta http-equiv="refresh" content="5">' <<<"${BODY}"; then report php-web-app "GET / refreshes itself every 5 s" ok "${CODE}"; else report php-web-app "GET / refreshes itself every 5 s" FAIL "no refresh meta tag"; fi
  if ! grep -qiE '<script|<link|<img|<iframe|src=|href=|https?://' <<<"${BODY}"; then report php-web-app "GET / needs no script and no external file" ok "${CODE}"; else report php-web-app "GET / needs no script and no external file" FAIL "script, link or URL found"; fi
  local hostile
  hostile="$(docker run --rm -e 'APP_NAME=<b>n&"x"</b>' -e 'ENVIRONMENT=<i>e</i>' -e 'APP_VERSION=<u>v</u>' --entrypoint php "${fpm_ref}" -r '$_SERVER["REQUEST_URI"] = "/"; include "/srv/app/public/index.php";' 2>&1)"
  if grep -q '&lt;b&gt;n&amp;&quot;x&quot;&lt;/b&gt;' <<<"${hostile}" && grep -q '&lt;i&gt;e&lt;/i&gt;' <<<"${hostile}" && ! grep -qE '<b>|<i>|<u>' <<<"${hostile}"; then report php-web-app "GET / escapes HTML in every value" ok "checked"; else report php-web-app "GET / escapes HTML in every value" FAIL "${hostile:0:100}"; fi
  http_get "${base}/api/info"
  if [ "${CODE}" = 200 ] && json_has "${BODY}" app=php-web-app "version=${ver}" environment=smoke php hostname; then report php-web-app "GET /api/info (JSON)" ok "${CODE}"; else report php-web-app "GET /api/info (JSON)" FAIL "${CODE} ${BODY:0:120}"; fi
  http_get "${base}/no-such-page"
  if [ "${CODE}" = 404 ]; then report php-web-app "GET /no-such-page is 404" ok "${CODE}"; else report php-web-app "GET /no-such-page is 404" FAIL "${CODE}"; fi
  non_root php-web-app-fpm "${fpm}"
  non_root php-web-app-nginx "${web}"
}

case "${1:-}" in
  app) [ $# -eq 3 ] || { echo "usage: $0 app <name> <ref>" >&2; exit 2; }; smoke_app "$2" "$3" ;;
  php) [ $# -eq 3 ] || { echo "usage: $0 php <fpm-ref> <nginx-ref>" >&2; exit 2; }; smoke_php "$2" "$3" ;;
  *) echo "usage: $0 app <name> <ref> | php <fpm-ref> <nginx-ref>" >&2; exit 2 ;;
esac

[ "${FAILS}" -eq 0 ]
