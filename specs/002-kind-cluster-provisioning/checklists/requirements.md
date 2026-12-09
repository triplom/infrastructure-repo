# Specification quality checklist: KIND cluster provisioning

**Created**: 2026-12-08 | **Spec**: [spec.md](../spec.md)

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers (assumptions documented instead)
- [x] All mandatory sections completed
- [~] Technology-agnostic: kind, kubectl and Docker are the subject of the feature, so the requirements name them; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (FR-001..FR-015 map to tasks T001..T023)
- [x] Success criteria are measurable (SC-001..SC-009)
- [x] Edge cases identified (missing tool, other version, v13 cluster of the same name, foreign clusters, unwritable directory, remote Docker)
- [x] Scope bounded (platform components, runner credentials, workflows and monitoring scripts are other specs)
- [x] Dependencies and assumptions identified (spec 001 gates; Docker; Linux x86-64; Kubernetes 1.32 kept on purpose)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `kind/tests/static-checks.sh` (with `--self-test`), `kind/tests/lifecycle.sh`, `scripts/parity-check.sh --self-test`
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-08)
- Coverage: every FR and SC maps to code, a task and an executable check.
- Gaps found and closed (T023): US1.4 (remote Docker endpoint), the unwritable kubeconfig directory, a kind version other than the pin
  and US2.5 (cleanup of a cluster that fails verification right after creation, with and without `KIND_KEEP_ON_FAILURE`) had no test.
- Defects found by the gates in the new files themselves: `|| true` and grep-in-pipe races (SC2337) in the new scripts and tests;
  forbidden patterns quoted in the checker itself (moved to `kind/tests/forbidden-patterns.txt`); the self-test strings tripped the
  pin-drift check (the checker file is excluded from that one scan).
- Defect found by running the work: `.gitignore` contained `lib/`, which hid `kind/lib/common.sh` from git (CI would have failed);
  fixed with `!kind/lib/` and a static check that fails when a toolkit file is ignored.
- Incident: the first red run of the lifecycle test executed the legacy setup script and modified the owner's `~/.kube/config`
  (repaired, checksum identical to the original). The test now refuses to start unless the static safety checks pass and runs the
  scripts in a sandbox `HOME`.
- Open: the constitution does not yet name the evidence step (docs/evidence.md); proposed as an amendment, owner approval needed.

## Convergence (/speckit.converge equivalent, 2026-12-09)
- Code, scripts, docs and tests satisfy FR-001..FR-015 and SC-001..SC-009; no `missing`, `partial`, `contradicts` or `unrequested` finding remains, so no task was appended.
- SC-006: `scripts/parity-check.sh` reports 0 differences from both sides. SC-007: the `kind-lifecycle` job passes on a GitHub-hosted runner
  in about 5 minutes (`evidence/ci/run.json`, Table 7). SC-009: the evidence directory holds every file of FR-015 and its SHA-256 sums verify.
- Evidence run: from a clean committed tree (`tracked_files_modified=false`), all three clusters, 100 checks, 0 failed, in both repositories, one after the other.
- Defect found by checking the evidence itself: the evidence wrapper deleted the committed `screenshots/` files and recorded a dirty tree
  in the manifest; fixed (the wrapper now refuses a dirty tree, writes the manifest first and replaces only the files it generates) and re-run.
- Observation: nine idle nodes use about 3 GB on the 16 GB host and about 0.66 GB for three nodes on the hosted runner; footprints are not comparable across hosts.
- Open for later specs: scripts that still expect contexts in `~/.kube/config` (plan.md, "Impact on other scripts"); Node 20 actions (P-22 / L-25).
