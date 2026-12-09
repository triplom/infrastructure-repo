#!/usr/bin/env bash
# Does a tag exist in the registry? Never guesses.
#
#   scripts/images/registry-exists.sh [--auth] <image> <tag>
#
# Exit codes: 0 exists (prints the digest) | 1 not found | 2 error (unreachable registry, unexpected answer)
#             3 denied: the package is private or the caller has no access (anonymously also: no such package)
# --auth uses REGISTRY_TOKEN (and REGISTRY_USER, default $GITHUB_ACTOR) with push scope, so that a package that does not exist yet
# answers "not found" instead of "denied". Without --auth the check is anonymous (public packages only).
set -euo pipefail
# shellcheck source=lib.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

AUTH=false
if [ "${1:-}" = "--auth" ]; then AUTH=true; shift; fi
[ $# -eq 2 ] || die 2 "usage: registry-exists.sh [--auth] <image> <tag>"
image="$1"
tag="$2"

host="$(registry_host)"
scheme="$(registry_scheme)"
repo="$(registry_repo "${image}")"
url="${scheme}://${host}/v2/${repo}/manifests/${tag}"
accept='application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json'
tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT

head_request() { # [bearer token] -> prints the HTTP code, headers in ${tmp}/hdr
  local code
  if [ -n "${1:-}" ]; then
    code="$(curl -sS -I -o /dev/null -D "${tmp}/hdr" -w '%{http_code}' --max-time 20 --retry 2 --retry-delay 2 -H "Accept: ${accept}" -H "Authorization: Bearer $1" "${url}" 2>"${tmp}/err")" || code=000
  else
    code="$(curl -sS -I -o /dev/null -D "${tmp}/hdr" -w '%{http_code}' --max-time 20 --retry 2 --retry-delay 2 -H "Accept: ${accept}" "${url}" 2>"${tmp}/err")" || code=000
  fi
  printf '%s' "${code}"
}

code="$(head_request)"
if [ "${code}" = 000 ]; then
  die 2 "registry ${host} is unreachable: $(tr '\n' ' ' <"${tmp}/err" | cut -c1-160)"
fi
if [ "${code}" = 401 ]; then
  challenge="$(tr -d '\r' <"${tmp}/hdr" | sed -n 's/^[Ww][Ww][Ww]-[Aa]uthenticate: *//p' | head -1)"
  realm="$(sed -n 's/.*realm="\([^"]*\)".*/\1/p' <<<"${challenge}")"
  service="$(sed -n 's/.*service="\([^"]*\)".*/\1/p' <<<"${challenge}")"
  [ -n "${realm}" ] || die 2 "registry ${host} answered 401 without a Bearer challenge"
  scope="repository:${repo}:pull"
  if "${AUTH}"; then scope="repository:${repo}:pull,push"; fi
  if "${AUTH}" && [ -n "${REGISTRY_TOKEN:-}" ]; then
    resp="$(curl -sS --max-time 20 --retry 2 --retry-delay 2 -u "${REGISTRY_USER:-${GITHUB_ACTOR:-token}}:${REGISTRY_TOKEN}" "${realm}?service=${service}&scope=${scope}" 2>"${tmp}/err")" || die 2 "token request to ${realm} failed"
  else
    resp="$(curl -sS --max-time 20 --retry 2 --retry-delay 2 "${realm}?service=${service}&scope=${scope}" 2>"${tmp}/err")" || die 2 "token request to ${realm} failed"
  fi
  token="$(python3 -c 'import sys, json; print(json.load(sys.stdin).get("token", ""))' <<<"${resp}" 2>/dev/null)" || token=""
  if [ -z "${token}" ]; then
    if grep -qE '"(DENIED|UNAUTHORIZED)"' <<<"${resp}"; then printf 'denied by the token service for %s:%s\n' "${repo}" "${tag}" >&2; exit 3; fi
    die 2 "no token from ${realm}: ${resp:0:120}"
  fi
  code="$(head_request "${token}")"
  [ "${code}" != 000 ] || die 2 "registry ${host} is unreachable after the token request"
fi

case "${code}" in
  200) tr -d '\r' <"${tmp}/hdr" | awk -F': ' 'tolower($1) == "docker-content-digest" {print $2; exit}'; exit 0 ;;
  404) exit 1 ;;
  401 | 403) printf 'denied (HTTP %s) for %s:%s\n' "${code}" "${repo}" "${tag}" >&2; exit 3 ;;
  *) die 2 "unexpected answer HTTP ${code} from ${host} for ${repo}:${tag}" ;;
esac
