# Tasks: Self-hosted runner and credentials

**Rule**: acceptance checks are written before what they check (constitution VI). `[P]` = parallel.

## Phase 1: Acceptance checks first
- [x] T001 [US1,US3,US5] `runner/tests/static-checks.sh` (+ `--self-test`): hardening options, pins, forbidden patterns, workflow rules (hosted jobs, self-hosted triggers), no credential file tracked, scripts visible to git; run it and see it FAIL
- [x] T002 [US4] `runner/tests/container-test.sh`: setup and teardown logic in a throw-away container; run it and see it FAIL (no script yet)
- [x] T003 [US1] `runner/tests/isolation.sh` (runs as the runner user on the host)
## Phase 2: Implementation
- [x] T004 [US4] `runner/versions.env`, `runner/lib/common.sh`, `runner/gh-runner.service.tmpl`, `runner/setup-runner.sh`, `runner/teardown-runner.sh`
- [x] T005 [US2] `runner/publish-kubeconfigs.sh`, `runner/environments.sh`, `runner/settings.sh`
- [x] T006 [US2,US3] `.github/workflows/runner-smoke.yaml`
- [x] T007 [US5] `docs/runner.md`, `AGENTS.md`, `.gitignore`; constitution v1.3.0 (both repositories)
- [x] T008 [US6] `evidence/decommission.md` from the recorded session output; settings before and after; evidence tooling
## Phase 3: Verification and delivery
- [x] T009 Local: static checks, self-test, container test, all CI steps, parity
- [x] T010 Repository settings (fork approval policy) and Environments created; recorded
- [x] T011 Owner go-ahead for the host install; install; isolation test; publish kubeconfigs; smoke workflow (dev, then qa and prod from `main`, prod approval); evidence run
- [x] T012 `/speckit.analyze`, `/speckit.converge`; PR (not merged until the evidence from the host exists)
