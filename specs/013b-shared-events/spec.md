# Specification: The shared event schema, extended for first deploy and drift (013b, push side)

**Feature Branch**: `013b-shared-events` | **Issue**: triplom/infrastructure-repo#52 | **Pull counterpart**: triplom/infrastructure-repo-argocd#79, `specs/013b-scenarios-drift-rollback-first-deploy/` (spec, plan with the decisions b1 to b16, tasks, checklist and the evidence plan are there; this repository takes over the shared files)

**Status**: Draft (the design is reviewed at the pull request of the pull repository)

## What changes here
- The shared files `scripts/events/events.py`, `scripts/events/tests/events_test.py` and `docs/events.md`, byte-identical to the pull repository's (`scripts/parity-check.sh --other`): four events (`manual_action`, `drift_injected`, `drift_detected`, `drift_corrected`), a chain per scenario in the validator (`chain_of`, `events.py chains`), the intervals of each chain.
- `scripts/cd/tests/events_tables.py` reads the chain of the scenario instead of a constant and knows the new intervals; `events_test_tables.py` and `events_evidence.sh` print the chain table; `events_checks.py` checks that the chain table of the document is the one the code prints; `push_events_test.py` tests the generator for a first deploy and a drift.
- `push_events.py` is **not** changed: it already reads a `workflow_dispatch` run (`--event workflow_dispatch`), which is how a person's dispatch of `deploy-apps` is collected.

## Acceptance
- [ ] The three shared files are identical to the pull repository's after both merges
- [ ] The tests, their deliberate defects and the static checks (with their self-test) pass; the three real events files of spec 008 are still accepted
- [ ] Hosted CI green; the owner approves the merge together with the pull request

## Evidence (docs/evidence.md)
`evidence/`: the cases and deliberate defects of this repository's events tests, the vocabulary and chain tables, the static checks with their self-test, from a clean committed tree (`scripts/cd/tests/events_evidence.sh`), and the hosted CI runs (`evidence/ci/`).
