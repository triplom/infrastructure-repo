# Tasks: Push CD for the applications

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Checks first
- [x] T001 [US1,US3] `scripts/cd/tests/stub_test.py` (fake kubectl/kustomize, local bare repository: order of calls, every refusal, promotion commit, Git-ahead re-run) and its self-test; run it and see it FAIL
- [x] T002 [US2,US3] `scripts/cd/tests/static_checks.py` + `static-checks.sh` (workflows and scripts, deliberate-drift self-test); run and see it FAIL
- [x] T003 [US1,US3] `scripts/cd/tests/acceptance.sh` (three KIND clusters, stub CRD, live sequence, negative tests, recovery) and its tables; run and see it FAIL
## Phase 2: Implementation
- [x] T004 [US1] `scripts/cd/lib.sh`, `scripts/cd/apply-env.sh`
- [x] T005 [US3] `scripts/cd/promote-apply.sh`
- [x] T006 [US2,US3] `deploy-apps.yaml`, `promote-apps.yaml` (legacy replaced), `cd-checks.yaml`, legacy list of `runner/tests/static_checks.py`
- [x] T007 [P] `docs/cd.md`, decision record, Makefile, AGENTS.md, evidence tables
## Phase 3: Verification and delivery
- [x] T008 Local: static checks and self-test, stub test and self-test, all CI steps, parity (nothing shared changes)
- [x] T009 Acceptance test on three clusters from a clean committed tree; evidence run
- [ ] T010 PR (not merged); owner's go-ahead
- [ ] T011 After the merge: the real workflows on the runner (deploy, qa, prod approved by the owner), collected as an evidence PR
