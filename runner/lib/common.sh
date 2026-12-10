#!/usr/bin/env bash
# Shared helpers for the scripts of runner/ (spec 004). Sourced, never executed.

if [ -n "${RUNNER_COMMON_LOADED:-}" ]; then
  return 0
fi
RUNNER_COMMON_LOADED=1

RUNNER_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# RUNNER_VERSIONS_FILE exists for the container test (it simulates a different checksum); normal use never sets it.
RUNNER_VERSIONS_FILE="${RUNNER_VERSIONS_FILE:-${RUNNER_ROOT}/versions.env}"
# shellcheck source=/dev/null
. "${RUNNER_VERSIONS_FILE}"
# shellcheck disable=SC2034  # used by the scripts that source this file
MARKER="${RUNNER_BASE_DIR}/.managed-by-runner-spec-004"
# shellcheck disable=SC2034
KUBECONFIG_PUBLISH_DIR="${RUNNER_BASE_DIR}/kubeconfig"

log() { printf '%s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

require_root() { [ "$(id -u)" -eq 0 ] || die 2 "this script must run as root (it creates a user and a service); the owner runs it with elevated rights"; }
