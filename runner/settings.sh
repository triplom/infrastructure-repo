#!/usr/bin/env bash
# settings.sh - the repository settings that keep a self-hosted runner and workflow tokens harmless (spec 004, constitution V).
#
#   runner/settings.sh [--dry-run] [--repo OWNER/REPO] [--capture BASE]
#
# Sets: the default workflow token to read, workflows may not approve pull requests, fork pull-request workflows need approval for ALL external
# contributors. --capture BASE writes the current values (and the registered runners) as JSON to BASE-before.json and BASE-after.json for the evidence; --dry-run prints
# the calls and sends nothing. Needs the GitHub CLI with admin rights on the repository. No token is printed.
# Exit codes: 0 ok | 1 an API call failed | 2 usage or pre-flight failure
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

DRY=0
REPO="${RUNNER_REPO}"
CAPTURE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1; shift ;;
    --repo) REPO="${2:-}"; shift 2 ;;
    --capture) CAPTURE="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,10p' "$0"; exit 0 ;;
    *) die 2 "unknown argument '$1' (see --help)" ;;
  esac
done
[[ "${REPO}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die 2 "--repo must look like OWNER/REPO"
command -v gh >/dev/null || { [ "${DRY}" -eq 1 ] || die 2 "gh not found"; }

capture() { # FILE: the current values as JSON
  local wf fork runners
  wf="$(gh api "repos/${REPO}/actions/permissions/workflow")" || die 1 "cannot read the workflow permissions"
  fork="$(gh api "repos/${REPO}/actions/permissions/fork-pr-contributor-approval")" || die 1 "cannot read the fork approval policy"
  runners="$(gh api "repos/${REPO}/actions/runners" --jq '[.runners[]|{name,status,labels:[.labels[].name]}]')" || die 1 "cannot read the runners"
  printf '{"repo":"%s","captured_at":"%s","workflow_permissions":%s,"fork_pr_contributor_approval":%s,"runners":%s}\n' "${REPO}" "$(date -u +%Y-%m-%dT%H:%MZ)" "${wf}" "${fork}" "${runners}" >"$1"
}

if [ "${DRY}" -eq 1 ]; then
  echo "PUT repos/${REPO}/actions/permissions/workflow default_workflow_permissions=read can_approve_pull_request_reviews=false"
  echo "PUT repos/${REPO}/actions/permissions/fork-pr-contributor-approval approval_policy=all_external_contributors"
  exit 0
fi
if [ -n "${CAPTURE}" ]; then capture "${CAPTURE%.json}-before.json"; fi
gh api -X PUT "repos/${REPO}/actions/permissions/workflow" -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false >/dev/null || die 1 "cannot set the workflow permissions"
gh api -X PUT "repos/${REPO}/actions/permissions/fork-pr-contributor-approval" -f approval_policy=all_external_contributors >/dev/null || die 1 "cannot set the fork approval policy"
if [ -n "${CAPTURE}" ]; then capture "${CAPTURE%.json}-after.json"; fi
log "RESULT settings applied to ${REPO} (token read, no PR approval by workflows, fork approval for all external contributors)"
