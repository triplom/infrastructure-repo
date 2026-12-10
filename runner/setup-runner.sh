#!/usr/bin/env bash
# setup-runner.sh - install the hardened self-hosted runner of the push scenario (spec 004). Run as root by the owner.
#
#   RUNNER_REGISTRATION_TOKEN=<token> sudo --preserve-env=RUNNER_REGISTRATION_TOKEN runner/setup-runner.sh --owner <unix user>
#
# Creates the system user gh-runner (no login shell, no sudo, no docker group), /srv/gh-runner/{runner,kubeconfig}, installs the pinned runner after
# verifying its SHA-256, registers it to RUNNER_REPO only (labels kind, --disableupdate) and installs a hardened systemd unit. Idempotent. It installs no
# package, uses no `curl | sh` and never writes or prints the registration token (get one with: gh api -X POST repos/<repo>/actions/runners/registration-token).
#
#   --owner USER   the unix user who creates the KIND clusters and publishes kubeconfigs (default: $SUDO_USER); it gets write access to the kubeconfig directory
#   --no-register  do not register the runner (tests, or register later)
#   --no-service   render the unit but do not install or start it
#   --unit-dir DIR where the unit is written (default /etc/systemd/system)
# Environment: RUNNER_REGISTRATION_TOKEN (needed unless --no-register), RUNNER_NAME (default kind-runner), RUNNER_VERSIONS_FILE and RUNNER_TARBALL_FILE (tests only)
# Exit codes: 0 ok | 1 checksum, download, registration or service failure | 2 usage or pre-flight failure (nothing was changed)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

OWNER="${SUDO_USER:-}"
REGISTER=1
SERVICE=1
UNIT_DIR=/etc/systemd/system
while [ $# -gt 0 ]; do
  case "$1" in
    --owner) OWNER="${2:-}"; shift 2 ;;
    --no-register) REGISTER=0; shift ;;
    --no-service) SERVICE=0; shift ;;
    --unit-dir) UNIT_DIR="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,17p' "$0"; exit 0 ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done

# 1. pre-flight: everything that can be refused is refused before anything is created
require_root
[ -n "${OWNER}" ] && [ "${OWNER}" != root ] && [ "${OWNER}" != "${RUNNER_USER}" ] || die 2 "--owner must name the unix user who creates the clusters (not root, not ${RUNNER_USER})"
getent passwd "${OWNER}" >/dev/null || die 2 "--owner: no such user '${OWNER}'"
if [ "${REGISTER}" -eq 1 ]; then
  [ -n "${RUNNER_REGISTRATION_TOKEN:-}" ] || die 2 "RUNNER_REGISTRATION_TOKEN is not set (gh api -X POST repos/${RUNNER_REPO}/actions/runners/registration-token --jq .token), or use --no-register"
fi
for t in groupadd useradd install tar sha256sum getent runuser; do
  command -v "${t}" >/dev/null || die 2 "${t} not found"
done
if [ -z "${RUNNER_TARBALL_FILE:-}" ]; then command -v curl >/dev/null || die 2 "curl not found"; fi
if [ "${REGISTER}" -eq 1 ] || [ "${SERVICE}" -eq 1 ]; then
  for t in git curl; do command -v "${t}" >/dev/null || die 2 "${t} not found: the jobs of the runner need it (install it first; this script installs nothing)"; done
fi
if [ "${SERVICE}" -eq 1 ]; then command -v systemctl >/dev/null || die 2 "systemctl not found (use --no-service)"; fi

RUNNER_DIR="${RUNNER_BASE_DIR}/runner"
PIN="${RUNNER_VERSION} ${RUNNER_SHA256}"
installed=no
if [ -f "${RUNNER_DIR}/.pinned-version" ] && [ "$(cat "${RUNNER_DIR}/.pinned-version")" = "${PIN}" ]; then installed=yes; fi

# 2. the pinned tarball, verified before anything is created
TARBALL=""
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
if [ "${installed}" = no ]; then
  if [ -n "${RUNNER_TARBALL_FILE:-}" ]; then
    TARBALL="${RUNNER_TARBALL_FILE}"
  else
    TARBALL="${WORK}/runner.tar.gz"
    curl -fsSL --retry 3 --max-time 900 -o "${TARBALL}" "${RUNNER_URL}" || die 1 "cannot download ${RUNNER_URL}"
  fi
  got="$(sha256sum "${TARBALL}" | cut -d' ' -f1)"
  [ "${got}" = "${RUNNER_SHA256}" ] || die 1 "checksum of the runner tarball (${got}) differs from runner/versions.env (${RUNNER_SHA256}); refusing to install"
  log "runner v${RUNNER_VERSION} tarball verified: sha256 ${RUNNER_SHA256:0:12}..."
fi

# 3. the user, the directories
user_state=unchanged
if ! getent group "${RUNNER_USER}" >/dev/null; then groupadd --system "${RUNNER_USER}"; fi
if ! getent passwd "${RUNNER_USER}" >/dev/null; then
  useradd --system --gid "${RUNNER_USER}" --home-dir "${RUNNER_DIR}/_home" --no-create-home --shell /usr/sbin/nologin "${RUNNER_USER}"
  user_state=created
fi
log "RESULT user ${RUNNER_USER} ${user_state}"
install -d -m 0755 -o root -g root "${RUNNER_BASE_DIR}"
install -d -m 0750 -o "${RUNNER_USER}" -g "${RUNNER_USER}" "${RUNNER_DIR}"
install -d -m 0750 -o "${RUNNER_USER}" -g "${RUNNER_USER}" "${RUNNER_DIR}/_home"
install -d -m 0750 -o "${OWNER}" -g "${RUNNER_USER}" "${KUBECONFIG_PUBLISH_DIR}"
chmod 2750 "${KUBECONFIG_PUBLISH_DIR}"
chown "${OWNER}:${RUNNER_USER}" "${KUBECONFIG_PUBLISH_DIR}"
printf 'created by runner/setup-runner.sh (spec 004); runner/teardown-runner.sh removes this directory only while this file exists\n' >"${MARKER}"
chmod 0644 "${MARKER}"
log "RESULT kubeconfig-dir ${KUBECONFIG_PUBLISH_DIR} ready (owner ${OWNER}, group ${RUNNER_USER}, setgid)"

# 4. the runner
if [ "${installed}" = no ]; then
  tar xzf "${TARBALL}" -C "${RUNNER_DIR}" --no-same-owner
  chown -R "${RUNNER_USER}:${RUNNER_USER}" "${RUNNER_DIR}"
  chmod 0750 "${RUNNER_DIR}"
  printf '%s\n' "${PIN}" >"${RUNNER_DIR}/.pinned-version"
  chown "${RUNNER_USER}:${RUNNER_USER}" "${RUNNER_DIR}/.pinned-version"
  log "RESULT runner v${RUNNER_VERSION} installed"
else
  log "RESULT runner v${RUNNER_VERSION} unchanged"
fi

# 5. registration: repository level, one label, no self-update; the token goes only into the argument list of config.sh for the moment of the call
if [ "${REGISTER}" -eq 1 ] && [ ! -f "${RUNNER_DIR}/.runner" ]; then
  (cd "${RUNNER_DIR}" && runuser -u "${RUNNER_USER}" -- env HOME="${RUNNER_DIR}/_home" ./config.sh --unattended --url "https://github.com/${RUNNER_REPO}" \
    --token "${RUNNER_REGISTRATION_TOKEN}" --name "${RUNNER_NAME:-kind-runner}" --labels "${RUNNER_EXTRA_LABELS}" --disableupdate --replace --work _work >/dev/null) \
    || die 1 "registration failed (config.sh)"
  log "RESULT registered ${RUNNER_NAME:-kind-runner} to ${RUNNER_REPO} (labels ${RUNNER_EXTRA_LABELS})"
fi

# 6. the hardened unit
mkdir -p "${UNIT_DIR}"
sed -e "s/@RUNNER_VERSION@/${RUNNER_VERSION}/" "${SCRIPT_DIR}/gh-runner.service.tmpl" >"${UNIT_DIR}/gh-runner.service"
chmod 0644 "${UNIT_DIR}/gh-runner.service"
if [ "${SERVICE}" -eq 1 ]; then
  [ -f "${RUNNER_DIR}/.runner" ] || die 2 "the runner is not registered yet (no ${RUNNER_DIR}/.runner): run again with RUNNER_REGISTRATION_TOKEN"
  systemctl daemon-reload
  systemctl enable --now gh-runner.service
  for _ in $(seq 1 30); do systemctl is-active --quiet gh-runner.service && break; sleep 1; done
  systemctl is-active --quiet gh-runner.service || die 1 "gh-runner.service is not active after 30s (journalctl -u gh-runner.service)"
  log "RESULT service installed and active (gh-runner.service)"
else
  log "RESULT service rendered (${UNIT_DIR}/gh-runner.service, not started)"
fi
