# Tasks: GHCR image pipeline (infrastructure-repo)

**Input**: `specs/003-ghcr-image-pipeline/spec.md`, `plan.md`
**Rule**: acceptance checks (static checks, smoke contract, build-flow test against a local registry) are written before the code they check (constitution VI).
`[P]` = can run in parallel (different files). `[US#]` = user story.

## Phase 1: Setup
- [x] T001 Record the new findings in `specs/000-sdd-bootstrap/baseline.md` (P-23, P-24, P-25)
- [x] T002 [P] `scripts/images/images.tsv` (the one list of images); `.gitignore` does not hide `src/` or `scripts/images/`

## Phase 2: Acceptance checks first (US1, US2, US3)
- [x] T003 [US1] `scripts/images/static-checks.sh` (+ `--self-test`, six deliberate drifts): base images by digest, no `latest`, non-root user, `.dockerignore`, exact pins, contract versus Dockerfiles and `images.tsv`, overlay tags, no Docker Hub / `latest` / kubeconfig / `docker/login` in build workflows; run it and see it FAIL
- [x] T004 [US3] `scripts/images/smoke.sh` (contract of the endpoints, non-root check, PHP pair through nginx); run it against nothing and see it FAIL
- [x] T005 [US2] `scripts/images/tests/build-flow.sh`: throw-away local registry (`registry:2` by digest) and `IMAGE_REGISTRY` override; first run builds and pushes, second run reuses, a broken endpoint blocks the push, an existing tag is never pushed, an unreachable registry exits 2; run it and see it FAIL

## Phase 3: Sources (US1)
- [x] T006 [US1] Canonical `src/app1`, `src/app2` (full freeze of pins, gunicorn, one port, `/`, `/health`, `/metrics`, non-root); move them out of `apps/` (`git mv`)
- [x] T007 [US1] `src/php-web-app/fpm` and `src/php-web-app/nginx` (stand-in, D-PHP)
- [x] T008 [P] [US1] `docs/app-contract.md`

## Phase 4: Scripts (US2, US3)
- [x] T009 [US2] `image-tag.sh`, `registry-exists.sh` (exit 0/1/2, bearer flow for GHCR and the local registry)
- [x] T010 [US2][US3] `build.sh` (plan, build missing, smoke all, publish, `images.json`, `IMAGE` lines, pre-push re-check, OCI labels)
- [x] T011 [US3] `smoke.sh`
- [x] T012 [P] [US2] `set-overlay-tag.sh` (`kustomize edit set image`), `image-facts.sh`, `verify-public.sh`

## Phase 5: Workflow (US3, US5)
- [x] T013 [US3] `.github/workflows/build-images.yaml` (triggers, permissions, concurrency, SHA-pinned Node 24 actions, output `images`, artifact, job `verify-published` after publish)
- [x] T014 [P] `quality-gates.yaml`: Node 24 actions (P-22 / L-25), static checks and their self-test, build-flow test
- [x] T015 [US5] [US5] `deploy-apps.yaml`: build job = call of `build-images.yaml`, deploy job takes `needs.build.outputs.images` (no Docker Hub, no `latest`, no `github.sha` tag)

## Phase 6: Manifests (US1, US2)
- [x] T016 Base Deployments of `app1` and `app2` without tag, overlays with `images:` entries (real name, `newTag`), (the PHP app manifests of this repository are created by spec 005)

## Phase 7: Documentation, parity, tooling
- [x] T017 [P] `scripts/gen-versions-doc.sh` lists base images and pins; `docs/versions.md` regenerated
- [x] T018 [P] `docs/images.md` (how it works, tag rule, local build, publish, owner checklist for GHCR packages)
- [x] T019 `scripts/parity-files.txt` (`src/`, workflow, scripts, docs) and copy to the other repository; parity check from both sides
- [x] T020 [P] Makefile targets `images-plan`, `images-build`, `images-test`, `images-evidence`
- [x] T021 Update README and CONTRIBUTING sections that mention Docker Hub, `apps/<app>/Dockerfile` or the old pipelines

## Phase 8: Cluster test and evidence tooling (US4, US6)
- [x] T022 [US4] `scripts/images/tests/cluster-pull.sh` (sandboxed clusters, one pod per image, pull events, negative test, evidence files)
- [x] T023 [US6] `scripts/evidence/images_tables.py` and `scripts/images/tests/images-evidence.sh` (tables E1-E6, screenshots, sums, dirty-tree refusal)

## Phase 9: Verification and delivery
- [x] T024 Local: static checks and self-test, build-flow test against the local registry, shellcheck/actionlint/yamllint gates, parity
- [x] T025 CI: pull request run in both repositories (build, no publish) and a deliberately broken branch (fails, registry unchanged)
- [x] T026 First publish from the push repository (`workflow_dispatch`, `publish=true`); owner sets package visibility and access (D9); same run in the pull repository (all `reused`); second run (all `reused`)
- [x] T027 Commit the initial tags (all environments) into the overlays with `set-overlay-tag.sh`
- [x] T028 Evidence: `make images-evidence` from a clean committed tree in both repositories (one after the other), CI run evidence, GHCR page and Actions screenshots, `figure-map.md`
- [x] T029 Ratchet (`--update-baseline`, reviewed diff), `/speckit.analyze`, `/speckit.converge`
- [x] T030 Pull request `Closes #5` (do not merge: the owner approves); issue checklist; CI green
