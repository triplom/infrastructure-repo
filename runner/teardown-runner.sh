#!/usr/bin/env bash
# teardown-runner.sh - remove the runner of the push scenario completely (spec 004). Run as root by the owner. Idempotent.
#
#   RUNNER_REMOVE_TOKEN=<token> sudo --preserve-env=RUNNER_REMOVE_TOKEN runner/teardown-runner.sh --yes
#   sudo runner/teardown-runner.sh --no-unregister --yes      (then: gh api -X DELETE repos/<repo>/actions/runners/<id>)
#
# Stops and disables the service, removes the registration, the unit, /srv/gh-runner and the user gh-runner. It refuses to delete /srv/gh-runner unless
# the marker file written by setup-runner.sh is there, and it never touches the owner user or any other directory.
#   --yes          required (no interactive question)
#   --no-unregister  skip the registration removal (delete the runner on GitHub yourself)
#   --no-service   do not call systemctl (tests)
#   --unit-dir DIR where the unit was written (default /etc/systemd/system)
# Environment: RUNNER_REMOVE_TOKEN (gh api -X POST repos/<repo>/actions/runners/remove-token --jq .token) unless --no-unregister
# Exit codes: 0 ok | 1 failure | 2 usage or pre-flight failure (nothing was changed)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

YES=0
UNREGISTER=1
SERVICE=1
UNIT_DIR=/etc/systemd/system
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1; shift ;;
    --no-unregister) UNREGISTER=0; shift ;;
    --no-service) SERVICE=0; shift ;;
    --unit-dir) UNIT_DIR="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,15p' "$0"; exit 0 ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done

require_root
[ "${YES}" -eq 1 ] || die 2 "pass --yes: this removes the runner, its directory and its user"
RUNNER_DIR="${RUNNER_BASE_DIR}/runner"
have_dir=no
have_user=no
if [ -e "${RUNNER_BASE_DIR}" ]; then have_dir=yes; fi
if getent passwd "${RUNNER_USER}" >/dev/null; then have_user=yes; fi
if [ "${have_dir}" = no ] && [ "${have_user}" = no ] && [ ! -e "${UNIT_DIR}/gh-runner.service" ]; then
  log "RESULT runner nothing to remove (unchanged)"
  exit 0
fi
if [ "${have_dir}" = yes ] && [ ! -f "${MARKER}" ]; then
  die 2 "${RUNNER_BASE_DIR} exists but ${MARKER} does not: it was not created by runner/setup-runner.sh; refusing to delete it"
fi
# without a removal token the caller must opt out explicitly: a registration may exist even when this host no longer shows it
if [ "${UNREGISTER}" -eq 1 ] && [ -z "${RUNNER_REMOVE_TOKEN:-}" ]; then
  die 2 "RUNNER_REMOVE_TOKEN is not set (gh api -X POST repos/${RUNNER_REPO}/actions/runners/remove-token --jq .token): provide it, or pass --no-unregister and delete the runner on GitHub yourself"
fi

if [ "${SERVICE}" -eq 1 ] && command -v systemctl >/dev/null; then
  systemctl disable --now gh-runner.service >/dev/null 2>&1 || warn "gh-runner.service was not active or not installed"
fi
if [ "${UNREGISTER}" -eq 1 ] && [ -f "${RUNNER_DIR}/.runner" ]; then
  (cd "${RUNNER_DIR}" && runuser -u "${RUNNER_USER}" -- env HOME="${RUNNER_DIR}/_home" ./config.sh remove --token "${RUNNER_REMOVE_TOKEN}" >/dev/null) || die 1 "the registration could not be removed (config.sh remove)"
fi
rm -f "${UNIT_DIR}/gh-runner.service"
if [ "${SERVICE}" -eq 1 ] && command -v systemctl >/dev/null; then systemctl daemon-reload; fi
if [ "${have_dir}" = yes ] && [ "${RUNNER_BASE_DIR}" = /srv/gh-runner ] && [ -f "${MARKER}" ]; then rm -rf -- "${RUNNER_BASE_DIR}"; fi
if [ "${have_user}" = yes ]; then userdel "${RUNNER_USER}" >/dev/null; fi
if getent group "${RUNNER_USER}" >/dev/null; then groupdel "${RUNNER_USER}" >/dev/null; fi
log "RESULT runner removed (service, registration, unit, ${RUNNER_BASE_DIR}, user ${RUNNER_USER})"
