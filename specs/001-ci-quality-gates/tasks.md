# Tasks: CI quality gates (push repo)

**Input**: `specs/001-ci-quality-gates/spec.md`, `plan.md`
**Rule**: acceptance checks (fixtures + self-test) are written before the implementation they check (constitution VI).
`[P]` = can run in parallel (different files). `[US#]` = user story.

## Phase 1: Setup
- [x] T001 Create `versions.env` with pinned versions, download URLs pattern and SHA-256 (all 9 tools, CRD catalog commit, kubeconform Kubernetes version)
- [x] T002 [P] Add `.tools/` to `.gitignore`
- [x] T003 [P] Create `.yamllint.yaml` (relaxed, 120 columns, ignores) and `.gitleaks.toml` (default rules + fixture/spec allowlist)

## Phase 2: Acceptance checks first (US5)
- [x] T004 [P] [US5] Fixtures `scripts/ci/tests/fixtures/good/` and `bad/` per gate: shell (SC2086), workflow (bad expression), YAML (syntax), kustomization (missing resource), kubeconform (invalid field), Helm chart (broken template), one bad file per `constitution-lint` rule
- [x] T005 [US5] Self-test table (expected outcome per gate x fixture) in `scripts/ci/quality_gates.py`; run it and see it FAIL (runner gates not yet implemented)

## Phase 3: Installer (US2)
- [x] T006 [US2] `scripts/ci/install-tools.sh`: read `versions.env`, download, verify SHA-256, extract into `.tools/bin`, venv for yamllint, idempotent, no sudo, refuses to write outside the repo
- [x] T007 [US2] Negative test: tampered artefact (wrong hash) fails and leaves no binary; positive test: install all tools and print versions
- [x] T008 [US2] Runner version check: every tool's `--version` equals the pin; global tools are never used

## Phase 4: Runner and gates (US1, US3)
- [x] T009 [US1] Runner core: target enumeration from `git ls-files`, exclusions in one place, per-gate summary, JSON report, exit codes
- [x] T010 [P] [US1] Gates `shellcheck`, `actionlint`, `yamllint`
- [x] T011 [P] [US1] Gates `kustomize`, `kubeconform` (CRD catalog at pinned commit), `helm`
- [x] T012 [P] [US1] Gate `gitleaks` (history + worktree) with fingerprint baseline
- [x] T013 [US1] Gate `constitution-lint` with rules IV-masked-failure, IV-simulation, IV-validate-false, I-mutable-reference, IX-use-context
- [x] T014 [US3] Ratchet over (gate, target, rule), `known-failures.txt`, `--update-baseline`; run on current `main`; triage every failure to a finding ID (P-xx or NEW-n); record results and commands in `plan.md` "Baseline results"
- [x] T015 [US5] Self-test green (every gate fails on bad, passes on good)

## Phase 5: Workflow (US1)
- [x] T016 [US1] `.github/workflows/quality-gates.yaml` (pull_request, push main, workflow_dispatch; `permissions: contents: read`; `concurrency`; timeout; cache `.tools` keyed by `versions.env`; upload JSON report)
- [x] T017 [US1] Makefile: `gates` runs the runner; `test` no longer masks failures (P-11)

## Phase 6: Smoke test (US4)
- [x] T018 [US4] `scripts/ci/kind-smoke.sh`: isolated kubeconfig, loopback guard, create 1-node cluster from pinned image, create namespaces, server-side dry-run of every `apps/*/overlays/*`, cleanup trap
- [x] T019 [US4] Local run: SHA-256 of `~/.kube/config` before = after; no KIND cluster/container left; negative test with an invalid overlay
- [x] T020 [US4] Workflow job `kind-smoke` (hosted runner, needs `gates`)

## Phase 7: Documentation, verification, delivery
- [x] T021 [P] `docs/ci-gates.md` (install, run, ratchet, exclusions, adding a gate)
- [x] T022 `/speckit.analyze` consistency check + `checklists/requirements.md`
- [ ] T023 Open PR (`Closes #3`); verify the workflow is green on GitHub; negative proof on a scratch branch (one deliberate violation per gate fails the check; branch deleted afterwards)
- [ ] T024 Replicate to `infrastructure-repo-argocd` (issue #3 there): identical files, repo-specific baseline/charts; record SHA-256 equality of the shared files

## Dependencies
T001 -> T006 -> T007 -> T008 -> T009 -> {T010, T011, T012} -> T013 -> T014 -> T015 -> T016/T017 -> T018 -> T019 -> T020 -> T021 -> T022 -> T023 -> T024.
T004/T005 precede T009 (tests first).
