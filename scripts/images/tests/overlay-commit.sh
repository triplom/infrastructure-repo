#!/usr/bin/env bash
# Rehearsal of the dev overlay commit against a throw-away bare repository (spec 003, user story 5; the real job only runs on main).
#
#   scripts/images/tests/overlay-commit.sh
#
# Checks: one commit touching only dev overlays with "[skip ci]"; a second run changes nothing; a competing push in between is
# rebased over (no lost commit); a change outside the dev overlays is refused; qa and prod overlays stay untouched.
# Needs git and the pinned kustomize (scripts/ci/install-tools.sh gates). No Docker, no network, ~/.kube/config untouched.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
[ -x "${REPO}/.tools/bin/kustomize" ] || { echo "ERROR: pinned kustomize missing (scripts/ci/install-tools.sh gates)" >&2; exit 2; }

TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT
CHECKS=0
FAILED=0
check() { local desc="$1"; shift; CHECKS=$((CHECKS + 1)); if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi; }
same() { [ "$1" = "$2" ]; }
g() { git -c user.email=t@t -c user.name=t "$@"; }

git init -q --bare -b main "${TMP}/origin.git"
git clone -q "${TMP}/origin.git" "${TMP}/work" 2>/dev/null
mkdir -p "${TMP}/work/.tools" "${TMP}/work/scripts"
cp -a "${REPO}/apps" "${TMP}/work/apps"
cp -a "${REPO}/scripts/images" "${TMP}/work/scripts/images"
ln -s "${REPO}/.tools/bin" "${TMP}/work/.tools/bin"
printf '.tools/\n' >"${TMP}/work/.gitignore"
(cd "${TMP}/work" && g checkout -q -b main && g add -A && g commit -q -m base && g push -q origin main)
export IMAGES_ROOT="${TMP}/work"
export IMAGES_TSV="${TMP}/work/scripts/images/images.tsv"
export GITHUB_SHA=0123456789abcdef0123456789abcdef01234567
S="${REPO}/scripts/images/update-dev-overlay.sh"

cat >"${TMP}/images1.json" <<'EOF'
[{"name": "app1", "tag": "sha-aaaaaaa"}, {"name": "app2", "tag": "sha-bbbbbbb"},
 {"name": "php-web-app-fpm", "tag": "sha-ccccccc"}, {"name": "php-web-app-nginx", "tag": "sha-ddddddd"}]
EOF
tag_in() { grep -A1 "name: ghcr.io/triplom/$2\$" "${TMP}/work/apps/$1/overlays/$3/kustomization.yaml" | sed -n 's/.*newTag: //p'; }
commits() { git -C "${TMP}/origin.git" rev-list --count main; }
have_php=true
[ -d "${TMP}/work/apps/php-web-app" ] || have_php=false

echo "== overlay-commit rehearsal"
echo "-- 1. one commit, dev overlays only, [skip ci]"
BEFORE="$(commits)"
(cd "${TMP}/work" && bash "${S}" "${TMP}/images1.json" --push) >"${TMP}/run1.log" 2>&1 && R1=0 || R1=$?
check "exit 0" same "${R1}" 0
check "exactly one new commit on the remote" same "$(commits)" "$((BEFORE + 1))"
check "the commit message carries [skip ci]" bash -c "git -C '${TMP}/origin.git' log -1 --format=%s main | grep -q '\[skip ci\]'"
check "the author is the bot" bash -c "git -C '${TMP}/origin.git' log -1 --format=%an main | grep -q 'github-actions\[bot\]'"
check "only dev overlay files changed" bash -c "[ -z \"\$(git -C '${TMP}/origin.git' diff --name-only HEAD~1 HEAD | awk '!/^apps\/[^\/]+\/overlays\/dev\/kustomization\.yaml\$/')\" ]"
check "app1 dev has the new tag" same "$(tag_in app1 app1 dev)" sha-aaaaaaa
check "app2 dev has the new tag" same "$(tag_in app2 app2 dev)" sha-bbbbbbb
if "${have_php}"; then check "php-web-app dev has both new tags" same "$(tag_in php-web-app php-web-app-fpm dev)/$(tag_in php-web-app php-web-app-nginx dev)" sha-ccccccc/sha-ddddddd; fi
check "qa and prod overlays still hold the initial tag" bash -c "[ \"$(tag_in app1 app1 qa)\" != sha-aaaaaaa ] && [ \"$(tag_in app1 app1 prod)\" != sha-aaaaaaa ]"

echo "-- 2. the same build again changes nothing"
BEFORE="$(commits)"
(cd "${TMP}/work" && bash "${S}" "${TMP}/images1.json" --push) >"${TMP}/run2.log" 2>&1 && R2=0 || R2=$?
check "exit 0" same "${R2}" 0
check "no new commit" same "$(commits)" "${BEFORE}"
check "the log says up to date" grep -q "already up to date" "${TMP}/run2.log"

echo "-- 3. a competing push between the check and the push is rebased over"
git clone -q "${TMP}/origin.git" "${TMP}/other" 2>/dev/null
echo "x" >"${TMP}/other/UNRELATED.txt"
(cd "${TMP}/other" && g add -A && g commit -q -m "unrelated change" && g push -q origin main)
sed 's/sha-aaaaaaa/sha-eeeeeee/' "${TMP}/images1.json" >"${TMP}/images2.json"
BEFORE="$(commits)"
(cd "${TMP}/work" && bash "${S}" "${TMP}/images2.json" --push) >"${TMP}/run3.log" 2>&1 && R3=0 || R3=$?
check "exit 0 although the local branch was behind" same "${R3}" 0
check "the competing commit and the overlay commit are both on the remote" same "$(commits)" "$((BEFORE + 1))"
check "the unrelated file is still there" bash -c "git -C '${TMP}/origin.git' cat-file -e main:UNRELATED.txt"
check "app1 dev has the newest tag" same "$(tag_in app1 app1 dev)" sha-eeeeeee

echo "-- 4. a change outside the dev overlays is refused and nothing is pushed"
echo "# tampered" >>"${TMP}/work/apps/app1/base/deployment.yaml"
BEFORE="$(commits)"
sed 's/sha-eeeeeee/sha-fffffff/' "${TMP}/images2.json" >"${TMP}/images3.json"
(cd "${TMP}/work" && bash "${S}" "${TMP}/images3.json" --push) >"${TMP}/run4.log" 2>&1 && R4=0 || R4=$?
check "exit 1" same "${R4}" 1
check "the guard names the file" grep -q "apps/app1/base/deployment.yaml" "${TMP}/run4.log"
check "nothing was pushed" same "$(commits)" "${BEFORE}"

echo "== overlay-commit: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
