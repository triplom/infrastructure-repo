# Tasks: Timing events of the push scenario

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [x] T001 [US1] `scripts/events/tests/events_test.py`: validator, order rule, offset arithmetic, GitHub mapping and cluster readiness against a fake `gh` and a fake `kubectl`, refusals; its `--self-test`; run and see it FAIL
- [x] T002 [US2] Static checks (`scripts/events/tests/static_checks.py` shared, the push contract in `scripts/cd/tests/static_checks.py`) with deliberate drifts; run and see them FAIL
## Phase 2: Implementation
- [x] T003 [US1] `scripts/events/events.py` (schema, `emit`, `validate`, `intervals`, `vocabulary`)
- [x] T004 [US2] `events.py clock-offset` and `cluster`; `scripts/events/push_events.py`
- [x] T005 [US1] `docs/events.md`, `docs/decisions/008-events.md`, `docs/cd.md`; parity list
- [x] T006 [US3] `scripts/cd/tests/real-events-run.sh` and `events_tables.py`
## Phase 3: Verification and delivery
- [x] T007 Local: every CI step, parity, tests with their defects; `cd-checks.yaml` runs the new tests
- [ ] T008 Pull counterpart PR (the shared files); PRs (not merged); hosted CI; owner's go-ahead
- [ ] T009 After the merge (or before it, from the clean branch): the real run from `main` (owner's go-ahead for the commits), evidence PR
