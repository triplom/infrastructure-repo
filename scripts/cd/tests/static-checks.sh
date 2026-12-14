#!/usr/bin/env bash
# Static checks of the push CD (spec 005): the two workflows, the scripts' safety, the documents. No cluster, no Docker, no network.
#
#   scripts/cd/tests/static-checks.sh [--root DIR]   check the repository (or a copy of it)
#   scripts/cd/tests/static-checks.sh --self-test    prove every check fails on a deliberate drift
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
PY="${REPO}/.tools/venv/bin/python"
[ -x "${PY}" ] || PY="$(command -v python3)"
exec "${PY}" "${HERE}/static_checks.py" "$@"
