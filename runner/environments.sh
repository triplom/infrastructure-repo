#!/usr/bin/env bash
# environments.sh - create the GitHub Environments dev, qa and prod of the push scenario (spec 004). Idempotent. They are the approval gate and the
# branch policy; they hold NO credential (the kubeconfigs are files on the runner host, see docs/runner.md).
#
#   runner/environments.sh [--dry-run] [--repo OWNER/REPO]
#
# dev: any branch. qa and prod: deployments from main only. prod: the authenticated user is the required reviewer.
# --dry-run prints the API calls and sends nothing. Needs the GitHub CLI with admin rights on the repository.
# Exit codes: 0 ok | 1 an API call failed | 2 usage or pre-flight failure
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

DRY=0
REPO="${RUNNER_REPO}"
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --repo) REPO="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,10p' "$0"; exit 0 ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done
[[ "${REPO}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die 2 "--repo must look like OWNER/REPO"
if [ "${DRY}" -eq 0 ]; then command -v gh >/dev/null || die 2 "gh not found"; fi

uid="<owner-id>"
if [ "${DRY}" -eq 0 ]; then uid="$(gh api user --jq .id)" || die 1 "cannot read the authenticated user"; fi
BRANCH_POLICY='"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}'

call() { # METHOD PATH [JSON BODY]
  if [ "${DRY}" -eq 1 ]; then printf '%s repos/%s/%s %s\n' "$1" "${REPO}" "$2" "${3:-}"; return 0; fi
  if [ -n "${3:-}" ]; then printf '%s' "$3" | gh api -X "$1" "repos/${REPO}/$2" --input - >/dev/null || die 1 "$1 $2 failed"; else gh api -X "$1" "repos/${REPO}/$2" >/dev/null || die 1 "$1 $2 failed"; fi
}
add_main_policy() { # ENV: the branch policy main, once
  local e="$1" names="" have=no
  if [ "${DRY}" -eq 0 ]; then
    names="$(gh api "repos/${REPO}/environments/${e}/deployment-branch-policies" --jq '.branch_policies[].name')" || die 1 "cannot list the branch policies of ${e}"
    if grep -qx main <<<"${names}"; then have=yes; fi
  fi
  if [ "${have}" = no ]; then call POST "environments/${e}/deployment-branch-policies" '{"name":"main","type":"branch"}'; fi
}

call PUT environments/dev '{}'
call PUT environments/qa "{${BRANCH_POLICY}}"
add_main_policy qa
call PUT environments/prod "{\"reviewers\":[{\"type\":\"User\",\"id\":${uid}}],${BRANCH_POLICY}}"
add_main_policy prod
if [ "${DRY}" -eq 0 ]; then log "RESULT environments dev, qa, prod ready in ${REPO} (prod reviewer, qa and prod from main only)"; fi
