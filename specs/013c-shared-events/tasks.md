# Tasks: The shared event schema, extended for the faults (013c, push side)

- [x] T001 Checks first: the shared tests (`events_test.py`) and the collector's tests (`push_events_test.py`, `FailedRunTest`) are written before the code and seen failing (commit `0db8a5c`)
- [x] T002 The shared files copied from the pull repository once final; the collector, the checks and the interval texts written
- [x] T003 Evidence from a clean committed tree (`scripts/cd/tests/events_evidence.sh --out specs/013c-shared-events/evidence`); the hosted CI runs collected (`evidence/ci/`)
- [ ] T004 The owner's go-ahead to merge (together with the pull request)
- [x] T005 Correction found by the first real `api-outage` cell of the pull repository (infrastructure-repo-argocd#82): `docker pause` of the control-plane container freezes the control plane only, the workers go on, so a pod may be ready before `outage_ended`. The shared files (`events.py`, `events_test.py`, `docs/events.md`) copied again (tests first: commit `7eb1312`, 3 failures), the evidence regenerated from the final code and the hosted CI collected again
