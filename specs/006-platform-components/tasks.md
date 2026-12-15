# Tasks: Platform components for the push scenario

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [x] T001 [US1] Static checks (pins, values, issuers, Gateway and overlays, the workflow, the removed legacy) with deliberate drifts; run and see them FAIL
- [x] T002 [US1] `platform_stub_test.py` (order of calls, refusals, failures) with its self-test; run and see it FAIL
- [x] T003 [US2] The platform and HTTPS steps of the acceptance test (written, not yet passing)
## Phase 2: Implementation
- [x] T004 [US1] `versions.env` pins (charts + digests), `docs/versions.md`
- [x] T005 [US1] Values, issuers, Gateway and overlays; parity list
- [x] T006 [US1] `scripts/cd/apply-platform.sh`
- [x] T007 [US3] `deploy-infrastructure.yaml` rebuilt; legacy removed from the runner list and the baseline; legacy directories removed
- [x] T008 [US2] Run the acceptance test on three real clusters; fix what it finds
- [x] T009 Docs: `docs/platform.md`, the decision record, `docs/cd.md`, `docs/runner.md`
## Phase 3: Verification and delivery
- [x] T010 Local: every CI step, parity, evidence tables, figure map
- [x] T011 Pull counterpart PR (the shared files); PRs (not merged); hosted CI; owner's go-ahead
- [x] T012 After the merge: the real `deploy-infrastructure` runs from `main` (the owner approves prod) in an evidence PR
