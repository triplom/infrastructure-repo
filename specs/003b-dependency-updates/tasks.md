# Tasks: Automated dependency updates (infrastructure-repo)

**Rule**: the drift check and its self-test are written before the file they check (constitution VI).

## Phase 1: Acceptance checks first
- [x] T001 [US2] `static_checks.py`: `check_dependabot` and `--coverage`; self-test drifts (uncovered Dockerfile, misspelled directory, missing ecosystem, missing schedule, missing label, missing cooldown); run against `main` and see it FAIL (no file yet)
## Phase 2: Implementation
- [x] T002 [US1] `.github/dependabot.yml`; add it to `scripts/parity-files.txt`
- [x] T003 [US3] `docs/images.md`: policy section
- [x] T004 [US4] `scripts/images/tests/deps-evidence.sh` (coverage table, logs, settings JSON, tables, checksums)
## Phase 3: Verification and delivery
- [x] T005 Local: all CI steps, parity between the repositories
- [x] T006 Enable Dependabot alerts and security updates on both repositories (settings recorded before and after)
- [x] T007 Evidence run from a clean tree; figure map; screenshots README
- [x] T008 Pull request (`Refs`, not `Closes`: the issue closes with the Dependabot evidence); CI green; owner go-ahead
- [x] T009 After the merge: Dependabot pull request, CI on it, evidence collected; issue closed
