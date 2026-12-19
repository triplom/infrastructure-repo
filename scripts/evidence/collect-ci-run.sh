#!/usr/bin/env bash
# Collect one GitHub Actions run as thesis evidence (docs/evidence.md, "CI evidence").
#
#   scripts/evidence/collect-ci-run.sh <owner/repo> <run-id> <label> <dest-dir> [--log <job name>] [--images]
#
# Writes <dest-dir>/<label>/run.json (commit, event, conclusion, jobs and steps with times; no actor), optionally the job log
# (read through the API; an empty log is an error; secrets are masked by GitHub; the log is scanned for token-like strings before it is kept) and the images.json artifact of
# build-images.yaml. Needs the GitHub CLI, authenticated. Exit 0 | 1 failure | 2 usage.
set -euo pipefail

[ $# -ge 4 ] || { echo "usage: $0 <owner/repo> <run-id> <label> <dest-dir> [--log <job name>] [--images]" >&2; exit 2; }
repo="$1"; run="$2"; label="$3"; dest="$4"
shift 4
logjob=""
images=false
while [ $# -gt 0 ]; do
  case "$1" in
    --log) logjob="${2:?--log needs a job name}"; shift 2 ;;
    --images) images=true; shift ;;
    *) echo "unknown argument '$1'" >&2; exit 2 ;;
  esac
done

out="${dest}/${label}"
mkdir -p "${out}"
gh run view "${run}" --repo "${repo}" --json databaseId,headSha,headBranch,event,status,conclusion,createdAt,updatedAt,url,jobs \
  --jq '{run_id: .databaseId, commit: .headSha, branch: .headBranch, event: .event, status: .status, conclusion: .conclusion,
         created_utc: .createdAt, updated_utc: .updatedAt, url: .url,
         jobs: [.jobs[] | {name: .name, conclusion: .conclusion, started_utc: .startedAt, completed_utc: .completedAt, url: .url,
                steps: [.steps[] | {name: .name, conclusion: .conclusion, started_utc: .startedAt, completed_utc: .completedAt}]}]}' |
  python3 -m json.tool >"${out}/run.json"

if [ -n "${logjob}" ]; then
  job_id="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print([j["url"].rsplit("/",1)[1] for j in d["jobs"] if j["name"]==sys.argv[2]][0])' "${out}/run.json" "${logjob}")"
  # through the API: `gh run view --job --log` of GitHub CLI 2.45 writes an empty file (spec 008, PR #73)
  if ! gh api "repos/${repo}/actions/jobs/${job_id}/logs" >"${out}/job.log"; then
    rm -f "${out}/job.log"
    echo "ERROR: the log of the job '${logjob}' (${job_id}) could not be read" >&2
    exit 1
  fi
  if [ ! -s "${out}/job.log" ]; then
    rm -f "${out}/job.log"
    echo "ERROR: the log of the job '${logjob}' (${job_id}) is empty" >&2
    exit 1
  fi
  sed -i '1s/^\xEF\xBB\xBF//' "${out}/job.log"
  # a self-hosted runner prints the machine's host name in "Set up job": evidence never carries it (docs/evidence.md, rule 3)
  sed -i -E "s/(Machine name: ')[^']*(')/\\1<redacted>\\2/" "${out}/job.log"
  if grep -qE 'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY' "${out}/job.log"; then
    rm -f "${out}/job.log"
    echo "REFUSING to keep the job log: it contains a token-like string" >&2
    exit 1
  fi
fi

if "${images}"; then
  tmp="$(mktemp -d)"
  trap 'rm -rf "${tmp}"' EXIT
  gh run download "${run}" --repo "${repo}" --name images-out --dir "${tmp}"
  cp "${tmp}/images.json" "${out}/images.json"
fi
echo "collected ${repo} run ${run} as ${out}"
