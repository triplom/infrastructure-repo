# Specification quality checklist: GHCR image pipeline

**Created**: 2026-12-09 | **Spec**: [spec.md](../spec.md)

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers (the two design decisions to confirm are in the Clarifications section)
- [x] All mandatory sections completed
- [~] Technology-agnostic: Docker, GHCR and Git are the subject of the feature, so the requirements name them; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (FR-001..FR-016 map to tasks T001..T030)
- [x] Success criteria are measurable (SC-001..SC-009)
- [x] Edge cases identified (base image unavailable, tag race between repositories, fork pull requests, context hygiene, legacy tags, external apps)
- [x] Scope bounded (overlay contents other than tags, promotion, deploy mechanics, PHP manifests in the push repository belong to specs 005 and 007)
- [x] Dependencies and assumptions identified (spec 001 gates, spec 002 clusters; GHCR package settings are an owner step; PHP stand-in to confirm)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `scripts/images/static-checks.sh` (+ `--self-test`), `scripts/images/tests/build-flow.sh`, `scripts/images/smoke.sh`, `scripts/images/tests/cluster-pull.sh`, `scripts/parity-check.sh`
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-09)
- Coverage: every FR and SC maps to code, a task and an executable check (static checks with self-test, build-flow test, smoke test, cluster-pull test, parity, CI jobs).
- Findings that changed the design (all fixed, each with a check): (1) the `build.sh | tee` step of the workflow masked a failing build (the default shell has no pipefail); found by the first publish attempt that was denied by GHCR, fixed with
  `defaults.run.shell: bash` and a static check plus self-test drift; (2) the spec 002 static-check self-test copied only part of the repository and broke when `docs/versions.md` started to depend on `src/` (found by hosted CI, not locally: every
  CI step is now run locally in order before pushing); (3) the pod manifest of the cluster-pull test was mis-indented (found by the first hosted `verify-published` run); (4) the static checker crashed with a traceback on invalid YAML instead of reporting
  a failure; (5) the smoke message for a failing `/health` said "no answer"; (6) the SHA-pin rule for actions was too broad (scoped to the workflows of this spec); (7) the tag of an image is derived from the committed tree, so tags set before committing
  the new sources were wrong in the pull repository; (8) a self-test drift pattern did not match the contract table.
- Observed GHCR behaviour (2026-12-09), recorded in plan D14: missing tag of a public package 404; private or non-existent package 403 anonymously; authenticated with push scope, a non-existent package 404, an unreadable one 403. New packages
  published from a public repository are public at once (no UI step for them); the legacy private package `app2` needed the owner to grant Actions access and visibility. Legacy tags of `app1` and `app2` (`latest`, `main`, old `sha-*`) remain and are never referenced.
- Open for later specs: `promote-apps.yaml` (pull) listened to the deleted workflow, so automatic promotion no longer fires (spec 007); README text on `KUBECONFIG` and `setup-registry` (spec 004); on pull requests the push repository runs the build twice
  (once directly, once through `deploy-apps.yaml`), which is harmless because the second run reuses; `external-app1`/`external-app2` are outside the standard set; the constitution does not yet name the evidence step.

## Convergence (/speckit.converge equivalent, 2026-12-09)
- One gap found and closed: the pull job `update-dev-overlay` (user story 5, SC-007) holds the only write to `main` and had never executed (it runs on `main` only) while its logic lived inline in the workflow. It is now
  `scripts/images/update-dev-overlay.sh`, rehearsed against a throw-away bare repository by `scripts/images/tests/overlay-commit.sh` (one `[skip ci]` commit touching only dev overlays, a repeat changes nothing, a competing push is
  rebased over, a foreign change is refused, qa and prod untouched), run in CI (`image-build-flow`) and in the evidence run. `set-overlay-tag.sh` returns 3 when a repository has no `apps/<app>` (the PHP app in the push
  repository until spec 005) and the script logs a `SKIP`.
- Still to observe after the merge (cannot be done before): the first real run of the job on `main` (SC-007: exactly one build run and one overlay commit). The owner should watch that run and the commit it makes.
- All other FR and SC are verified by executable checks and recorded in the evidence (`evidence/tables.md`, `figure-map.md`); no `missing`, `partial`, `contradicts` or `unrequested` finding remains.
