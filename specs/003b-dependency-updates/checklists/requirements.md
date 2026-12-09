# Specification quality checklist: Automated dependency updates

**Created**: 2026-12-09 | **Spec**: [spec.md](../spec.md) | **Repository**: infrastructure-repo

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers
- [x] All mandatory sections completed
- [~] Technology-agnostic: Dependabot, Docker, pip and GitHub Actions are the subject of the feature; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (coverage list below)
- [x] Success criteria are measurable (SC-001 to SC-004)
- [x] Edge cases identified (versions.md out of date after a base image update, update merged in one repository only, external apps, read-only token)
- [x] Scope bounded (no change to images, tags or workflows; `versions.env` stays manual by design; the experiment freeze belongs to spec 010)
- [x] Dependencies and assumptions identified (spec 003 content-addressed tags)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `scripts/images/static-checks.sh` (+ `--self-test`, 8 new drifts), `scripts/images/tests/deps-evidence.sh` (coverage, fix-up rehearsal, schema validation, repository settings), `scripts/parity-check.sh`
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-09)
Coverage, requirement to executable check:
- FR-001 configuration: static checks (schedule, label, cooldown, commit prefix for every entry) and the validation against the published schema (`schema-validation.json`).
- FR-002 drift check: `static_checks.py` with eight deliberate drifts in the self-test (uncovered Dockerfile, uncovered requirements file, misspelled directory, missing ecosystem, missing schedule, missing label, cooldown too short, missing commit prefix); `--coverage` feeds the coverage table.
- FR-003 security settings: `repo-settings-before.json` and `repo-settings.json`; the evidence run fails when alerts or security updates are not enabled.
- FR-004 policy: `docs/images.md`; the fix-up it prescribes is rehearsed by `deps-evidence.sh` (`fixup-rehearsal.log`).
- FR-005 parity: `scripts/parity-files.txt` lists `.github/dependabot.yml`; `parity.txt`. FR-006 evidence: this directory.
- SC-001 to SC-002, SC-004: checks of the evidence run. SC-003 (a real Dependabot pull request) cannot exist before the configuration is on `main`: collected after the merge (`dependabot-prs.json`, screenshots).

Findings that changed the work:
1. A Dockerfile digest bump changes the generated `docs/versions.md`, so every base image pull request would fail the documentation check. Decision D6 (documented one-command fix-up instead of a privileged workflow) and a rehearsal that proves the check fails and the fix-up repairs it.
2. A mistake in `dependabot.yml` (typo in a directory, wrong key) is silent for days. Two defences: the directory/ecosystem check of the drift check, and the validation against the published schema (0 errors).
3. The self-test copy of the repository did not contain `.github/dependabot.yml` (only `.github/workflows`); the copy was extended before the check was written, otherwise every self-test mutation would have failed for the wrong reason.

Residual risks, not closable before the merge:
- Dependabot has so far opened one pull request per repository, for the Actions (evidence E4: the four CI jobs passed). Whether it updates a digest-pinned `FROM image:tag@sha256:...` exactly as the documentation says is **still unproven**: no base image had a newer digest past the cooldown yet; it is observed in the weekly cycle, not before the thesis freeze.
- CI cannot exercise the legacy deploy workflows that the Actions pull request changes (their jobs are skipped on pull requests), so a green check on such a pull request says little about the bump.
- An update merged in one repository only breaks parity; the policy and `scripts/parity-check.sh` detect it, nothing prevents it.
