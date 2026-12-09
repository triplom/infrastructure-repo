#!/usr/bin/env bash
# Compare the files that must be identical in both scenario repositories (constitution principle II).
#
#   scripts/parity-check.sh --other <dir>   compare this repository with the other one (SHA-256, list in scripts/parity-files.txt)
#   scripts/parity-check.sh --self-test     prove the check detects a changed, a missing and an extra file
#
# Exit codes: 0 identical | 1 differences (each printed as "DIFF <path> <reason>") | 2 usage error
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/.." && pwd)"
MANIFEST="${REPO}/scripts/parity-files.txt"

usage() { echo "usage: $0 --other <dir> | --self-test" >&2; exit 2; }

# entries FILE: the manifest entries without comments and blank lines
entries() { grep -vE '^[[:space:]]*(#|$)' "$1"; }

# expand ROOT ENTRY: the files an entry stands for in ROOT, relative to ROOT, sorted
expand() {
  local root="$1" entry="$2"
  case "${entry}" in
    */) if [ -d "${root}/${entry}" ]; then (cd "${root}" && find "${entry%/}" -type f | LC_ALL=C sort); fi ;;
    *) printf '%s\n' "${entry}" ;;
  esac
}

sha() { sha256sum "$1" | cut -d' ' -f1; }

# compare THIS OTHER: print differences, return 1 if there are any
compare() {
  local this="$1" other="$2" entry f diffs=0 files
  [ -d "${other}" ] || { echo "ERROR: ${other} is not a directory" >&2; return 2; }
  while IFS= read -r entry; do
    files="$( { expand "${this}" "${entry}"; expand "${other}" "${entry}"; } | LC_ALL=C sort -u)"
    while IFS= read -r f; do
      [ -n "${f}" ] || continue
      if [ ! -f "${this}/${f}" ]; then echo "DIFF ${f} missing here"; diffs=$((diffs + 1))
      elif [ ! -f "${other}/${f}" ]; then echo "DIFF ${f} missing in the other repository"; diffs=$((diffs + 1))
      elif [ "$(sha "${this}/${f}")" != "$(sha "${other}/${f}")" ]; then echo "DIFF ${f} content differs"; diffs=$((diffs + 1))
      fi
    done <<<"${files}"
  done < <(entries "${this}/scripts/parity-files.txt")
  if [ "${diffs}" -eq 0 ]; then echo "parity: all files of scripts/parity-files.txt are identical"; return 0; fi
  echo "parity: ${diffs} difference(s)"
  return 1
}

self_test() {
  local tmp a b entry f rc out failed=0
  tmp="$(mktemp -d)"
  trap 'rm -rf "${tmp}"' RETURN
  a="${tmp}/a"; b="${tmp}/b"; mkdir -p "${a}" "${b}"
  while IFS= read -r entry; do
    while IFS= read -r f; do
      [ -n "${f}" ] && [ -f "${REPO}/${f}" ] || continue
      mkdir -p "${a}/$(dirname "${f}")" "${b}/$(dirname "${f}")"
      cp "${REPO}/${f}" "${a}/${f}"; cp "${REPO}/${f}" "${b}/${f}"
    done < <(expand "${REPO}" "${entry}")
  done < <(entries "${MANIFEST}")
  check() { # DESCRIPTION EXPECTED_RC EXPECTED_TEXT
    rc=0; out="$(compare "${a}" "${b}" 2>&1)" || rc=$?
    if [ "${rc}" = "$2" ] && grep -q -- "$3" <<<"${out}"; then echo "ok   self-test: $1"; else echo "FAIL self-test: $1 (rc=${rc})"; echo "${out}"; failed=1; fi
  }
  check "identical copies pass" 0 "all files"
  echo "changed" >>"${b}/versions.env"
  check "a changed file is reported" 1 "DIFF versions.env content differs"
  cp "${REPO}/versions.env" "${b}/versions.env"
  rm "${b}/scripts/gen-versions-doc.sh"
  check "a missing file is reported" 1 "DIFF scripts/gen-versions-doc.sh missing in the other repository"
  cp "${REPO}/scripts/gen-versions-doc.sh" "${b}/scripts/gen-versions-doc.sh"
  echo "extra" >"${b}/kind/clusters/extra-cluster-config.yaml"
  check "an extra file in a listed directory is reported" 1 "DIFF kind/clusters/extra-cluster-config.yaml missing here"
  return "${failed}"
}

case "${1:-}" in
  --other) [ -n "${2:-}" ] || usage; compare "${REPO}" "$(cd "$2" && pwd)" ;;
  --self-test) self_test ;;
  *) usage ;;
esac
