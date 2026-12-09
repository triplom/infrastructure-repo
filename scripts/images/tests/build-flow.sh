#!/usr/bin/env bash
# Acceptance test of scripts/images/build.sh against a throw-away local registry (spec 003, user stories 2 and 3).
#
#   scripts/images/tests/build-flow.sh
#
# Uses a temporary Git repository holding a copy of src/app1 (so tree hashes and tags behave like the real ones) and a local
# registry container. Nothing is pushed to GHCR; ~/.kube/config is not touched. Needs Docker and curl.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
# shellcheck source=/dev/null
. "${REPO}/versions.env"

for t in docker curl git python3; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found" >&2; exit 2; }; done

TMP="$(mktemp -d)"
REG="bf-registry-$$"
CHECKS=0
FAILED=0
RC=0
OUT=""
LOGN=0

cleanup() {
  local rc=$?
  docker rm -f "${REG}" >/dev/null 2>&1 || echo "WARNING: could not remove ${REG}" >&2
  rm -rf "${TMP}"
  exit "${rc}"
}
trap cleanup EXIT

check() { # DESCRIPTION CMD...
  local desc="$1"; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
}
same() { [ "$1" = "$2" ]; }
differs() { [ "$1" != "$2" ]; }
out_has() { grep -qE "$1" "${OUT}"; }
out_lacks() { ! grep -qE "$1" "${OUT}"; }

docker run -d --name "${REG}" -p 127.0.0.1::5000 "${TEST_REGISTRY_IMAGE}" >/dev/null
PORT="$(docker port "${REG}" 5000/tcp | sed -n 's/^127\.0\.0\.1:\([0-9]*\)$/\1/p' | head -1)"
for _ in $(seq 1 30); do curl -fsS "http://127.0.0.1:${PORT}/v2/" >/dev/null 2>&1 && break; sleep 1; done
export IMAGE_REGISTRY="localhost:${PORT}/triplom"

R="${TMP}/repo"
mkdir -p "${R}/scripts/images" "${R}/src"
cp -a "${REPO}/src/app1" "${R}/src/app1"
printf 'app1\tsrc/app1\tapp\n' >"${R}/scripts/images/images.tsv"
git -C "${R}" init -q
commit() { git -C "${R}" add -A && git -C "${R}" -c user.email=t@t -c user.name=t commit -q -m "$1"; }
commit base
export IMAGES_ROOT="${R}"

tags() { curl -fsS "http://127.0.0.1:${PORT}/v2/triplom/app1/tags/list" 2>/dev/null | python3 -c 'import sys,json; print(" ".join(sorted(json.load(sys.stdin).get("tags") or [])))' || echo none; }
digest_of() {
  curl -fsSI -H 'Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json' \
    "http://127.0.0.1:${PORT}/v2/triplom/app1/manifests/$1" 2>/dev/null | tr -d '\r' | awk -F': ' 'tolower($1)=="docker-content-digest"{print $2}'
}
tag_now() { bash "${REPO}/scripts/images/image-tag.sh" app1; }
json_field() { python3 -c "import json,sys; d=json.load(open('$1')); print([i for i in d if i['name']=='app1'][0]['$2'])"; }
build() { # ARGS...
  LOGN=$((LOGN + 1)); RC=0
  bash "${REPO}/scripts/images/build.sh" --out "${TMP}/out${LOGN}" "$@" >"${TMP}/run-${LOGN}.log" 2>&1 || RC=$?
  OUT="${TMP}/run-${LOGN}.log"
}

echo "== build-flow test (local registry on port ${PORT})"

echo "-- 1. first run builds and publishes"
TAG1="$(tag_now)"
check "tag derived from the tree hash: ${TAG1}" bash -c "[ \"${TAG1}\" = \"sha-\$(git -C '${R}' rev-parse HEAD:src/app1 | cut -c1-7)\" ]"
build --publish
check "exit 0" same "${RC}" 0
check "IMAGE line says built" out_has "^IMAGE app1 ${TAG1} built"
check "the tag exists in the registry" same "$(tags)" "${TAG1}"
D1="$(digest_of "${TAG1}")"
check "images.json digest equals the registry digest" same "$(json_field "${TMP}/out${LOGN}/images.json" digest)" "${D1}"
check "images.json state is built" same "$(json_field "${TMP}/out${LOGN}/images.json" state)" built

echo "-- 2. second run reuses and pushes nothing"
build --publish
check "exit 0" same "${RC}" 0
check "IMAGE line says reused" out_has "^IMAGE app1 ${TAG1} reused"
check "nothing was built" out_lacks "^BUILD "
check "registry digest unchanged" same "$(digest_of "${TAG1}")" "${D1}"
check "images.json state is reused" same "$(json_field "${TMP}/out${LOGN}/images.json" state)" reused

echo "-- 3. a source change gets a new tag, the old tag stays"
echo "# change" >>"${R}/src/app1/app.py"; commit change
TAG2="$(tag_now)"
check "the tag changed" differs "${TAG1}" "${TAG2}"
build --publish
check "exit 0" same "${RC}" 0
check "IMAGE line says built for the new tag" out_has "^IMAGE app1 ${TAG2} built"
check "both tags exist" same "$(tags)" "$(printf '%s\n' "${TAG1}" "${TAG2}" | sort | tr '\n' ' ' | sed 's/ $//')"
check "the old tag still has its digest" same "$(digest_of "${TAG1}")" "${D1}"

echo "-- 4. a broken endpoint blocks the publish"
python3 - "${R}/src/app1/app.py" <<'PY'
import re, sys
p = sys.argv[1]; t = open(p).read()
n = re.sub(r"(def health\(\):\n)", r"\1    return jsonify({'status': 'broken'}), 500\n", t, count=1)
assert n != t
open(p, "w").write(n)
PY
commit broken
TAG3="$(tag_now)"
build --publish
check "exit 1" same "${RC}" 1
check "the smoke test failure is reported" out_has "SMOKE app1 start FAIL /health did not return 200"
check "the broken tag was not published" bash -c "! grep -q '${TAG3}' <<<\"$(tags)\""
check "the registry still holds exactly the two good tags" same "$(tags)" "$(printf '%s\n' "${TAG1}" "${TAG2}" | sort | tr '\n' ' ' | sed 's/ $//')"
git -C "${R}" revert --no-edit -q HEAD >/dev/null 2>&1 || git -C "${R}" -c user.email=t@t -c user.name=t revert --no-edit HEAD >/dev/null

echo "-- 5. pull request mode builds and tests but never pushes"
echo "# pr" >>"${R}/src/app1/app.py"; commit pr
TAG4="$(tag_now)"
build
check "exit 0" same "${RC}" 0
check "IMAGE line says built" out_has "^IMAGE app1 ${TAG4} built"
check "the tag was not published" bash -c "! grep -q '${TAG4}' <<<\"$(tags)\""

echo "-- 6. an existing tag is never overwritten (race between check and push)"
HOOK="${TMP}/hook.sh"
cat >"${HOOK}" <<EOF
#!/usr/bin/env bash
docker pull -q "localhost:${PORT}/triplom/app1:${TAG1}" >/dev/null
docker tag "localhost:${PORT}/triplom/app1:${TAG1}" "localhost:${PORT}/triplom/app1:${TAG4}"
docker push -q "localhost:${PORT}/triplom/app1:${TAG4}" >/dev/null
EOF
chmod +x "${HOOK}"
IMAGES_TEST_BEFORE_PUSH="${HOOK}" build --publish
check "exit 1" same "${RC}" 1
check "the refusal is reported" out_has "refusing to overwrite"
check "the competing image is still there (digest of the first tag)" same "$(digest_of "${TAG4}")" "${D1}"
check "no other tag appeared" same "$(tags | tr ' ' '\n' | grep -vc "${TAG4}")" 2

echo "-- 7. --rebuild-local builds again without pushing"
build --rebuild-local
check "exit 0" same "${RC}" 0
check "state rebuilt-local" same "$(json_field "${TMP}/out${LOGN}/images.json" state)" rebuilt-local

echo "-- 8. an unreachable registry is an error, never 'missing'"
IMAGE_REGISTRY="localhost:1/triplom" build --publish
check "exit 2" same "${RC}" 2
check "the message names the registry" out_has "registry"

echo "-- 9. a broken demo page (no HTML escaping) blocks the publish of the PHP pair"
mkdir -p "${R}/src/php-web-app"
cp -a "${REPO}/src/php-web-app/fpm" "${REPO}/src/php-web-app/nginx" "${R}/src/php-web-app/"
printf 'app1\tsrc/app1\tapp\nphp-web-app-fpm\tsrc/php-web-app/fpm\tfpm\nphp-web-app-nginx\tsrc/php-web-app/nginx\tnginx\n' >"${R}/scripts/images/images.tsv"
commit php
build --publish
check "the intact page pair is published (exit 0)" same "${RC}" 0
check "the page checks passed" out_has "SMOKE php-web-app GET / escapes HTML in every value ok"
sed -i "s/htmlspecialchars(\$value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8')/\$value/" "${R}/src/php-web-app/fpm/public/index.php"
commit php-unescaped
FPM_BAD="$(bash "${REPO}/scripts/images/image-tag.sh" php-web-app-fpm)"
build --publish
check "exit 1" same "${RC}" 1
check "the missing escaping is reported" out_has "SMOKE php-web-app GET / escapes HTML in every value FAIL"
check "the broken fpm tag was not published" bash -c "! curl -fsS http://127.0.0.1:${PORT}/v2/triplom/php-web-app-fpm/tags/list | grep -q '${FPM_BAD}'"

echo "== build-flow: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
