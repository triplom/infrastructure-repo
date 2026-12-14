#!/usr/bin/env bash
# Static checks of the platform contract that both scenarios share (spec 006a): the Gateway API pin, the HTTPRoute of every application overlay, the app contract,
# the script, the CI step. No cluster, no network.
#
#   scripts/platform/tests/static-checks.sh [--root DIR]   check the repository (or a copy of it)
#   scripts/platform/tests/static-checks.sh --self-test    prove every check fails on a deliberate drift
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
PY="${REPO}/.tools/venv/bin/python"
[ -x "${PY}" ] || PY="$(command -v python3)"
exec "${PY}" "${HERE}/static_checks.py" "$@"
