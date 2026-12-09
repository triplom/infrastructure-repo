#!/usr/bin/env bash
# Security settings of GitHub repositories as JSON (spec 003b evidence). Read-only; needs gh with the repo scope. No token is printed.
#
#   scripts/evidence/repo_settings.sh OWNER/REPO [OWNER/REPO ...] > repo-settings.json
set -euo pipefail

[ $# -ge 1 ] || { echo "usage: repo_settings.sh OWNER/REPO..." >&2; exit 2; }
command -v gh >/dev/null || { echo "ERROR: gh not found" >&2; exit 2; }
python3 - "$@" <<'PYEOF'
import datetime
import json
import subprocess
import sys


def gh(*args):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True)
    return r.returncode, r.stdout


out = {"captured_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "repositories": {}}
for repo in sys.argv[1:]:
    rc, body = gh(f"repos/{repo}")
    if rc:
        sys.exit(f"ERROR: cannot read {repo} (gh api failed)")
    sa = json.loads(body).get("security_and_analysis") or {}
    _, head = gh("-i", f"repos/{repo}/vulnerability-alerts")
    alerts = "enabled" if " 204 " in head.splitlines()[0] else "disabled"
    rc, body = gh(f"repos/{repo}/automated-security-fixes")
    fixes = "disabled"
    if rc == 0:
        d = json.loads(body)
        fixes = "paused" if d.get("paused") else ("enabled" if d.get("enabled") else "disabled")
    out["repositories"][repo] = {
        "dependabot_alerts": alerts,
        "dependabot_security_updates": fixes,
        "secret_scanning": (sa.get("secret_scanning") or {}).get("status", "n/a"),
        "secret_scanning_push_protection": (sa.get("secret_scanning_push_protection") or {}).get("status", "n/a"),
    }
print(json.dumps(out, indent=2))
PYEOF
