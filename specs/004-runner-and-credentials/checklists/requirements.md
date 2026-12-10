# Specification quality checklist: Self-hosted runner and credentials

**Created**: 2026-12-10 | **Spec**: [spec.md](../spec.md) | **Repository**: infrastructure-repo

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers (the design questions were answered by the owner on 2026-12-09 and 2026-12-10)
- [x] All mandatory sections completed
- [~] Technology-agnostic: systemd, GitHub Actions and KIND are the subject of the feature; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (coverage list below), except the parts that need root and the real runner (stated as open)
- [x] Success criteria are measurable (SC-001 to SC-005)
- [x] Edge cases identified (cluster re-creation, runner version refusal, reboot, the pull repository's other runner, forks)
- [x] Scope bounded (the deploying workflows are spec 005; the pull scenario's runner needs do not exist)
- [x] Dependencies and assumptions identified (spec 002 clusters; WSL2 with systemd as PID 1, verified; root needed to install)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `runner/tests/static-checks.sh` (+ `--self-test`, 27 drifts), `runner/tests/container-test.sh` (68 checks), `runner/tests/isolation.sh` (host and service sandbox), `runner-smoke.yaml`, `runner-checks.yaml` (CI)
- [x] Constitution check in plan.md: one principle (V) amended with the owner's approval (v1.3.0)

## Analysis (/speckit.analyze equivalent, 2026-12-10)
Coverage, requirement to executable check:
- FR-001 pins and checksum: static checks (format, URL, repository) and the container test (a wrong checksum is refused before anything is created). FR-002 setup: container test (user, groups, modes, idempotence, registration flags, the token only as a hash and in no file) and static rules (`--disableupdate`, no apt, no sudoers, no docker group, system user).
- FR-003 teardown: container test (removal, marker refusal, no-token refusal, idempotence, owner untouched). FR-004 publish and environments: container test (loopback only, 0640, readable by the runner and not by others; dry-run calls of environments and settings).
- FR-005 smoke workflow: static rules (dispatch only, permissions, pinned actions, hosted negative job, runner labels, environment). FR-006: the static checks and their self-test. FR-007: the container test and `isolation.sh` (host part open). FR-008: `settings.sh` (applied for the token defaults on 2026-12-10; the fork policy with the install). FR-009: docs, AGENTS.md, constitution. FR-010: this directory.
- SC-001, SC-002, SC-003 need the host install (open); SC-004 and SC-005 are met by the checks above and the settings records.

Findings that changed the work (all fixed, each with a check):
1. **A runner already existed**, which turned "install a runner" into "decommission an unsafe one and build a safe one": it ran under the owner's account with Docker and AKS credentials in reach, on a public repository, with credentials in the repository tree. Recorded in `decommission.md`; the isolation test run as that account fails 11 of 19 checks.
2. **The legacy-workflow ratchet of my first checker could not fail** (a condition ending in `and False` and a `check(True, ...)`); found on review before any run, rewritten so a stale list entry fails.
3. **The self-test found two weak spots in the checker**: a mutation whose pattern did not exist in the file (the URL uses a variable), and a `--disableupdate` check that a comment satisfied. The checks now read code, not comments.
4. **My own forbidden-pattern rules caught my own code three times**: a `|| true` in `teardown-runner.sh`, another in `environments.sh`, and the word `sudo` inside an error message. All rewritten (the first by removing a confusing block).
5. **A real API bug found on review before any live call**: the reviewer id of the `prod` environment was sent as a string; the API wants a number.
6. **The first container run: 57 of 67.** The registration step failed because the setup refuses to continue without `git` and `curl` (the jobs of a real runner need them) and the bare test image has neither; the test container now installs them. Everything else passed first time, including the systemd verification; the unit's `systemd-analyze security` exposure is 2.9 (rated OK).
7. **Dates.** The spec and the issue dated the owner's approval of the removal 2026-12-09; it was given on 2026-12-10. Corrected.
8. **A claim I could not support** ("the Actions history shows no run that used the runner") was checked job by job before it was kept: 108 runs, none on the runner.
9. **The `lib/` trap again.** `.gitignore` hides every `lib/` directory; `runner/lib/` got its negation up front and a check that every script is visible to git (the same trap hid `kind/lib` and `argocd/lib`).

Residual risks and open work, not closable without the host:
- **Everything that needs root and the real runner is untested**: the registration with a real token, GitHub accepting `--disableupdate`, the systemd service starting as `gh-runner` inside its sandbox (the .NET runtime and `ProtectSystem=strict` may need an adjustment, which the first smoke run would reveal), the real isolation test as `gh-runner`, and the environments' approval behaviour. The PR therefore stays open until that evidence exists.
- The registration token is visible in the process list for the moment of the `config.sh` call (two local users on this host): accepted, documented.
- The runner version is a pin with `--disableupdate`: GitHub refusing it stops the pipeline until the pin is refreshed (maintenance cost, accepted for a reproducible environment).
- The kubeconfigs must be published again after every cluster re-creation (the harness of spec 010 does it); a stale file fails loudly.
- The pull repository's `triplom-linux` runner is another machine's; two legacy workflows there still name it.
