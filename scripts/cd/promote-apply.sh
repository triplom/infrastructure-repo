#!/usr/bin/env bash
# promote-apply.sh - promote one environment to the next and apply it: promote.py -> commit -> push to origin/<branch> -> apply from the pushed commit (spec 005, D-1).
#
#   scripts/cd/promote-apply.sh --from dev|qa --to qa|prod (--all | --app NAME [--app NAME ...] | --applications all|a,b) [--kubeconfig FILE]
#                               [--rollout-timeout SECONDS] [--branch main] [--verify-registry]
#
# Run by the workflow promote-apps.yaml AFTER the Environment gate (qa from main; prod needs the owner), in a checkout of origin/<branch>. The tags of the source
# overlays are copied to the target overlays by the shared scripts/promote/promote.py (only dev to qa and qa to prod, only immutable tags, --verify-registry
# checks GHCR); exactly the target overlays are committed (no [skip ci]) and pushed (rebase and retry, never forced); then scripts/cd/apply-env.sh applies the
# overlays of THAT commit to the target cluster and waits for the rollouts. Nothing to promote still applies (the re-run after a failed apply converges).
# If the apply fails after the push, Git is ahead of the cluster: the job is red and says so; re-running it applies the commit that is already on <branch>.
# The push credential (GH_TOKEN) reaches git through the environment (GIT_CONFIG_*), never through an argument, and is not stored in the checkout.
# Exit codes: 0 promoted (or nothing to promote) and applied | 1 a step failed | 2 usage or refusal (nothing was committed or applied).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib.sh
. "${HERE}/lib.sh"

SRC="" DST="" ALL=0 APPS=() KUBECONFIG_FILE="" ROLLOUT_TIMEOUT=180 BRANCH=main VERIFY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --from) SRC="${2:-}"; shift 2 ;;
    --to) DST="${2:-}"; shift 2 ;;
    --all) ALL=1; shift ;;
    --app) APPS+=("${2:-}"); shift 2 ;;
    --applications)
      if [ "${2:-}" = all ]; then ALL=1
      else
        [[ "${2:-}" =~ ^[a-z0-9][a-z0-9-]*(,[a-z0-9][a-z0-9-]*)*$ ]] || die 2 "--applications '${2:-}' is not 'all' or a comma-separated list of application names"
        IFS=',' read -ra listed <<<"$2"
        APPS+=("${listed[@]}")
      fi
      shift 2 ;;
    --kubeconfig) KUBECONFIG_FILE="${2:-}"; shift 2 ;;
    --rollout-timeout) ROLLOUT_TIMEOUT="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    --verify-registry) VERIFY=1; shift ;;
    -h | --help) sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done
case "${SRC}:${DST}" in dev:qa | qa:prod) ;; *) die 2 "promotion ${SRC} -> ${DST} is not allowed: only dev -> qa and qa -> prod" ;; esac
if [ "${ALL}" = 1 ] && [ "${#APPS[@]}" -gt 0 ]; then die 2 "select the applications with --app NAME or --all, not both"; fi
if [ "${ALL}" = 0 ] && [ "${#APPS[@]}" -eq 0 ]; then die 2 "select the applications with --app NAME (repeatable) or --all"; fi
for a in "${APPS[@]}"; do [[ "${a}" =~ ^[a-z0-9][a-z0-9-]*$ ]] || die 2 "--app '${a}' is not an application name"; done
[[ "${ROLLOUT_TIMEOUT}" =~ ^[0-9]+$ ]] || die 2 "--rollout-timeout must be a number of seconds"
[[ "${BRANCH}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die 2 "--branch '${BRANCH}' is not a plain branch name"
for t in kubectl kustomize git python3; do command -v "${t}" >/dev/null || die 2 "${t} not found (scripts/ci/install-tools.sh smoke)"; done

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die 2 "run inside a git checkout of the repository"
cd "${REPO_ROOT}"
check_published "${BRANCH}"
# the cluster of the target is checked BEFORE anything is committed: a promotion is never committed for a cluster that cannot receive it
check_kubeconfig "${DST}" "${KUBECONFIG_FILE}"

SEL=(--all)
if [ "${ALL}" = 0 ]; then SEL=(); for n in "${APPS[@]}"; do SEL+=(--app "${n}"); done; fi
PROMOTE_ARGS=(--from "${SRC}" --to "${DST}" "${SEL[@]}")
if [ "${VERIFY}" = 1 ]; then PROMOTE_ARGS+=(--verify-registry); fi

# start from the tip of the branch (HEAD is an ancestor of it: check_published)
git merge -q --ff-only "origin/${BRANCH}" || die 2 "cannot fast-forward to origin/${BRANCH}"
rc=0
PLAN="$(python3 scripts/promote/promote.py "${PROMOTE_ARGS[@]}" --dry-run)" || rc=$?
[ "${rc}" = 0 ] || exit "${rc}"

if grep -q '^RESULT nothing to promote' <<<"${PLAN}"; then
  log "nothing to promote: ${DST} already has the tags of ${SRC}; the apply still runs (re-run convergence)"
else
  python3 scripts/promote/promote.py "${PROMOTE_ARGS[@]}"
  mapfile -t FILES < <(sed -n 's/^CHANGE \([^ ]*\) .*/apps\/\1\/overlays\/'"${DST}"'\/kustomization.yaml/p' <<<"${PLAN}" | sort -u)
  [ "${#FILES[@]}" -gt 0 ] || die 1 "the promotion reported changes but no file"
  git add -- "${FILES[@]}"
  [ "$(git diff --cached --name-only | sort)" = "$(printf '%s\n' "${FILES[@]}")" ] || die 1 "the staged files are not exactly the promoted overlays"
  [ -z "$(git diff --name-only)" ] || die 1 "unstaged changes remain after the promotion"
  TAGS="$(sed -n 's/^CHANGE [^ ]* [^ ]* [^ ]* -> \(.*\)$/\1/p' <<<"${PLAN}" | sort -u | paste -sd' ' -)"
  MSG="$(printf 'promote(%s): %s -> %s (%s)\n\nPromotion committed by the push pipeline after the Environment gate (spec 005). Only the newTag lines of the %s overlays change.\n\n%s\n' \
    "${APPS[*]:-all}" "${SRC}" "${DST}" "${TAGS}" "${DST}" "$(sed -n 's/^CHANGE \(.*\)$/\1/p' <<<"${PLAN}")")"
  git -c "user.name=${PROMOTE_GIT_NAME:-github-actions[bot]}" -c "user.email=${PROMOTE_GIT_EMAIL:-41898282+github-actions[bot]@users.noreply.github.com}" -c commit.gpgsign=false commit -q -m "${MSG}"
  pushed=0
  for attempt in 1 2 3; do
    if [ -n "${GH_TOKEN:-}" ] && [[ "$(git remote get-url origin)" == https://github.com/* ]]; then
      # the token travels in the environment of this one git process, never in an argument (printf is a builtin: no process shows it)
      auth="AUTHORIZATION: basic $(printf 'x-access-token:%s' "${GH_TOKEN}" | base64 -w0)"
      if (export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="http.https://github.com/.extraheader" GIT_CONFIG_VALUE_0="${auth}"; git push -q origin "HEAD:refs/heads/${BRANCH}"); then pushed=1; break; fi
    elif git push -q origin "HEAD:refs/heads/${BRANCH}"; then pushed=1; break; fi
    warn "push attempt ${attempt} failed: rebasing over origin/${BRANCH}"
    git pull -q --rebase origin "${BRANCH}" || die 1 "cannot rebase the promotion over origin/${BRANCH}"
    sleep $((attempt * 2))
  done
  [ "${pushed}" = 1 ] || die 1 "could not push the promotion commit to origin/${BRANCH}"
  log "PUSHED $(git rev-parse HEAD) origin/${BRANCH} ${SRC}->${DST} ${TAGS}"
fi

# apply from the commit that is now on origin/<branch>
APPLY_ARGS=(--env "${DST}" "${SEL[@]}" --kubeconfig "${KUBECONFIG_FILE}" --rollout-timeout "${ROLLOUT_TIMEOUT}" --branch "${BRANCH}")
if ! bash "${HERE}/apply-env.sh" "${APPLY_ARGS[@]}"; then
  echo "ERROR: the apply to ${DST} failed. Git is ahead of the cluster: $(git rev-parse --short HEAD) is on origin/${BRANCH} but ${DST}-cluster does not run it. Re-run this workflow: it finds nothing to promote and applies origin/${BRANCH}." >&2
  exit 1
fi
