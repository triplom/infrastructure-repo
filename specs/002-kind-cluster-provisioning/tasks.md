# Tasks: KIND cluster provisioning (infrastructure-repo)

**Input**: `specs/002-kind-cluster-provisioning/spec.md`, `plan.md`
**Rule**: acceptance checks (static checks, lifecycle test) are written before the scripts they check (constitution VI).
`[P]` = can run in parallel (different files). `[US#]` = user story.

## Phase 1: Setup
- [x] T001 Record the new findings in `specs/000-sdd-bootstrap/baseline.md` (P-21)
- [x] T002 [P] Add `KUBERNETES_VERSION` to `versions.env` (`KUBERNETES_SCHEMA_VERSION` derives from it); add `.kube/` to `.gitignore`

## Phase 2: Acceptance checks first (US4, US5)
- [x] T003 [US4][US5] `kind/tests/static-checks.sh`: pin drift (`kindest/node:` and kind version in tracked files), node image tag = `v${KUBERNETES_VERSION}`, `docs/versions.md` in sync, port plan document = configs, configs without `image:`, mounts or non-loopback addresses, scripts without `sudo`, package managers, `use-context`, `|| true`; five deliberate-drift self-tests; run it and see it FAIL
- [x] T004 [US1][US2][US3] `kind/tests/lifecycle.sh [--all]`: create from zero, verify, re-run (container IDs and `~/.kube/config` SHA-256 identical), `--force`, deleted kubeconfig re-exported, decoy cluster survives teardown, teardown leaves nothing, `girus` refused, re-create, teardown; run it and see it FAIL

## Phase 3: Scripts (US1, US2, US3)
- [x] T005 [US1] `kind/lib/common.sh`: logging, `versions.env` loading, env to name/port/config mapping, pre-flight checks (root, Docker endpoint, pinned tools, ports, directory), `verify_cluster`, wait with explicit timeout
- [x] T006 [US1][US2] `kind/setup-kind.sh` (`--force`, `--verify`, `--timeout`, environment selection, kubeconfig export, cleanup of a failed creation)
- [x] T007 [US3] `kind/teardown-kind.sh` (only `dev|qa|prod`, leftovers check)
- [x] T008 [P] [US5] Clean `kind/clusters/*-cluster-config.yaml` (no mounts, loopback `listenAddress`, newline at end of file)

## Phase 4: Documentation (US4, US5)
- [x] T009 [P] [US4] `scripts/gen-versions-doc.sh` and generated `docs/versions.md`
- [x] T010 [P] [US5] `docs/kind-clusters.md` (topology, names, contexts, API ports, NodePorts, ingress host ports, kubeconfig location, usage, safety rules)
- [x] T011 [P] Update the kind sections of `README.md` and `docs/CONTRIBUTING.md` where they quote the old commands

## Phase 5: Parity (US6)
- [x] T012 [US6] `scripts/parity-files.txt` and `scripts/parity-check.sh`; test with an unmodified and a deliberately modified copy of the other repository

## Phase 6: CI and Makefile
- [x] T013 `.github/workflows/quality-gates.yaml`: static checks in the `gates` job; new job `kind-lifecycle` (hosted runner, `install-tools.sh smoke`, `kind/tests/lifecycle.sh`)
- [x] T014 Makefile targets `kind-up`, `kind-down`, `kind-verify`, `kind-test`; `setup` and `clean` delegate to them; `make test` also runs the static checks

## Phase 6b: Thesis evidence (FR-015)
- [x] T020 [P] `docs/evidence.md` (convention for all specs), PR and issue templates ask for evidence, `scripts/evidence/` listed in the parity manifest
- [x] T021 `scripts/evidence/env_manifest.py`, `lifecycle_tables.py`, `term_shot.py`; `lifecycle.sh --evidence/--settle/--other` records transcript, checks, timings, resources, host memory, container IDs
- [x] T022 Makefile target `kind-evidence`

## Phase 6c: Gaps found by the analysis (see `checklists/requirements.md`)
- [x] T023 [US1][US2] Lifecycle tests for the scenarios that had none: remote Docker endpoint (US1.4), unwritable kubeconfig directory, kind at another version than the pin, a cluster that fails verification right after creation is deleted or kept (US2.5)

## Phase 7: Verification and delivery
- [ ] T015 Evidence run from a clean committed tree, one repository after the other: `make kind-evidence OTHER=<other repo>` (all three clusters, 60 s idle sample); review `evidence/` (transcript, CSV/TSV, manifest, `tables.md`, screenshots, `SHA256SUMS`) and write `figure-map.md`
- [ ] T016 Ratchet: run the gates, remove the fixed entries with `--update-baseline` (review the diff by hand), record the new counts in `evidence.md`; `make test` passes
- [ ] T017 Parity check against the other repository: 0 differences from both sides
- [ ] T018 `/speckit.analyze`, then `/speckit.converge`; fix what they find
- [ ] T019 Pull request `Closes #4` (do not merge: the owner approves); update the issue checklist; CI green on the hosted runner
