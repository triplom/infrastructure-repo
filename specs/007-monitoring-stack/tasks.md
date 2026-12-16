# Tasks: Monitoring stack for the push scenario

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [ ] T001 [US1] Static checks (pins, values, rules, dashboards, route, overlays, workflow, removed legacy) with deliberate drifts; run and see them FAIL
- [ ] T002 [US1] `monitoring_stub_test.py` (order, refusals, failures, the Secret handling) with its self-test; `secret_test.sh` with its self-test; run and see them FAIL
- [ ] T003 [US2] The monitoring, observation and refusal steps of the acceptance test
## Phase 2: Implementation
- [ ] T004 [US1] `versions.env` pins (charts + digests), `docs/versions.md`
- [ ] T005 [US1] Values, rules, dashboards, route, overlays; the shared Secret script; parity list
- [ ] T006 [US1] `lib.sh` (shared chart verification) and `scripts/cd/apply-monitoring.sh`
- [ ] T007 [US3] `deploy-monitoring.yaml` rebuilt; legacy removed (directories, `kind/` scripts, Makefile, runner list, baseline)
- [ ] T008 [US2] Run the acceptance test on three real clusters; fix what it finds
- [ ] T009 Docs: `docs/monitoring.md`, the decision record, `docs/cd.md`, `docs/runner.md`
## Phase 3: Verification and delivery
- [ ] T010 Local: every CI step, parity, evidence tables, figure map
- [ ] T011 Pull counterpart PR (the shared files); PRs (not merged); hosted CI; owner's go-ahead
- [ ] T012 After the merge: the real `deploy-monitoring` runs from `main` (the owner approves prod) in an evidence PR
