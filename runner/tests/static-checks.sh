#!/usr/bin/env bash
# Static checks of the self-hosted runner and credential model (spec 004). No Docker, no root, no network.
#
#   runner/tests/static-checks.sh [--root DIR]   check the repository (or a copy of it)
#   runner/tests/static-checks.sh --self-test    prove every check fails on a deliberate drift
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
PY="${REPO}/.tools/venv/bin/python"
[ -x "${PY}" ] || PY="$(command -v python3)"
exec "${PY}" "${HERE}/static_checks.py" "$@"
