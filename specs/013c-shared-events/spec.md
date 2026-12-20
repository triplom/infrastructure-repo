# Specification: The shared event schema, extended for the faults, and the report of a failed run (013c, push side)

**Feature Branch**: `013c-part1-faults-events` | **Issue**: triplom/infrastructure-repo#56 | **Pull counterpart**: triplom/infrastructure-repo-argocd#82, `specs/013c-faults/` (spec, plan with the decisions c1 to c14, tasks)

**Status**: Draft (the design is reviewed at the pull request of the pull repository)

## What changes here
- The shared files `scripts/events/events.py`, `scripts/events/tests/events_test.py` and `docs/events.md`, byte-identical to the pull repository's (`scripts/parity-check.sh --other`): three events (`fault_reported`, `outage_started`, `outage_ended`) and the chains of `bad-image`, `invalid-manifest` and `api-outage` as data.
- `scripts/events/push_events.py`: `github --failed` (reads a run whose conclusion is `failure` and writes the events that exist: an apply refused before it applied has no `APPLIED` line, so no `apply_finished`), `github --events A,B` (only those events) and `fault` (`fault_reported` from the end of the first failed step of the run; exit 3 when the run succeeded). Its tests are written first (`FailedRunTest`).
- `scripts/cd/tests/events_checks.py` names the new flags, the field read (`completed_at`), the words of the document and the rollout timeout of 300 s of `deploy-apps.yaml`; `scripts/cd/tests/events_tables.py` explains the new intervals.
- The pipeline is **not** changed: no workflow and no script of the apply is touched.

## Acceptance
- [ ] The three shared files are identical to the pull repository's after both merges
- [ ] The tests, their deliberate defects and the static checks (with their self-test) pass; the three real events files of spec 008 are still accepted
- [ ] Hosted CI green; the owner approves the merge together with the pull request

## Evidence (docs/evidence.md)
`evidence/`: the cases and deliberate defects of this repository's events tests, the vocabulary and chain tables, the static checks with their self-test, from a clean committed tree (`scripts/cd/tests/events_evidence.sh`), and the hosted CI runs (`evidence/ci/`).
