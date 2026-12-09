# Feature Specification: Automated dependency updates (infrastructure-repo, push scenario)

**Feature Branch**: `003b-dependency-updates`

**Created**: 2026-12-09

**Status**: Draft (awaiting owner review)

**Input**: Owner, 2026-12-09, on the tag strategy: "what is best practice and easier to maintain?" Answer given: keep content-addressed tags, and automate the pins instead.

**Issue**: triplom/infrastructure-repo#20 | **Counterpart**: triplom/infrastructure-repo-argocd#38 | **Milestone**: M1 Artefacts | **Depends on**: 003

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Pins are kept current by reviewable pull requests (Priority: P1)

As the repository owner, I want one pull request per update of a pinned input (base image digest, Python pin, GitHub Action SHA), checked by the existing gates, so that I keep the artefacts current by merging, not by hunting versions.

**Independent Test**: after the configuration is on `main`, Dependabot opens an update pull request; the quality gates and the image build (pull request mode: build and smoke test, no publish) run on it.

**Acceptance Scenarios**:
1. **Given** `.github/dependabot.yml` on `main`, **When** a base image, a Python pin or an Action has a newer version older than the cooldown, **Then** a pull request labelled `deps` with a Conventional Commit title is opened, grouped per ecosystem and directory.
2. **Given** such a pull request, **Then** CI runs (quality gates, image build and smoke test) and nothing is published or deployed.

### User Story 2 - A pin source cannot silently escape the automation (Priority: P1)

As the author, I want a check that fails when a Dockerfile, a `requirements.txt` or the workflows exist without a matching update entry, or when an entry names a directory that does not exist, so that the list of automated pins cannot drift from the repository.

**Acceptance Scenarios**:
1. **Given** the repository, **When** the static checks run, **Then** every `src/**/Dockerfile` is covered by a `docker` entry, every `src/**/requirements.txt` by a `pip` entry and the workflows by a `github-actions` entry, and each entry has a schedule, the label `deps`, a cooldown and a commit prefix.
2. **Given** a new Dockerfile without an entry, a misspelled directory, a missing ecosystem or a missing schedule, **Then** the check fails (proved by the self-test).

### User Story 3 - The policy is written down (Priority: P2)

As the author, I want the maintenance policy in `docs/images.md`: what is automated, what is deliberately manual (`versions.env`: kind, Kubernetes, kubectl, kustomize, gitleaks), why an update creates a new tag, why experiments run from frozen commits, and how a base image PR is completed (regenerate `docs/versions.md`), so that the thesis can describe it and a reader can follow it.

### User Story 4 - Evidence for the thesis (Priority: P2)

As the author, I want the coverage table, the check logs, the repository security settings (before and after) and, once Dependabot has run, one real update pull request with its CI result, so that Appendix A.4 and the threats to validity can cite them.

### Edge Cases
- A Dependabot base-image PR changes `src/<image>/Dockerfile`: the generated `docs/versions.md` is then out of date and the gate fails; the fix is one command (`scripts/gen-versions-doc.sh`), documented.
- An update is merged in one repository only: the sources are no longer identical (principle II). Policy: merge the same update in both repositories or in neither; `scripts/parity-check.sh` shows the divergence.
- `apps/external-app1`, `apps/external-app2` have a Dockerfile and requirements but are outside the standard app set (not built): not covered, named in the docs.
- Dependabot pull requests run with a read-only token and no secrets: the workflows use none for pull request builds.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `.github/dependabot.yml` (version 2) MUST define `docker` (every `src/**/Dockerfile` directory), `pip` (every `src/**/requirements.txt` directory) and `github-actions` (`/`) updates; weekly schedule; labels `deps`; cooldown of at least 7 days; commit prefix `chore(deps)` (`ci(deps)` for Actions); grouped updates.
- **FR-002**: `scripts/images/static_checks.py` MUST check FR-001 against the repository and print the coverage table (`--coverage`); `--self-test` MUST show that each kind of drift is detected.
- **FR-003**: Dependabot alerts and security updates MUST be enabled on both repositories; the settings before and after are recorded (API output).
- **FR-004**: `docs/images.md` MUST describe the policy of User Story 3; the file is identical in both repositories.
- **FR-005**: `.github/dependabot.yml`, the checker and the docs MUST be byte-identical in both repositories (parity).
- **FR-006**: Evidence per `docs/evidence.md` in `specs/003b-dependency-updates/evidence/`; the real Dependabot pull request is added after the merge.

## Success Criteria *(mandatory)*
- **SC-001**: The static checks pass on `main` and fail for each drift of the self-test.
- **SC-002**: Alerts and security updates report `enabled` on both repositories.
- **SC-003**: Within one weekly cycle after the merge (or at once, because Dependabot checks when the file changes), a Dependabot pull request exists and CI ran on it (evidence follow-up).
- **SC-004**: The evidence directory verifies against its checksums.

## Assumptions
- Content-addressed tags (spec 003) stay: an update changes the source tree and therefore creates a new tag automatically.
- Experiments run from frozen commits (tag `thesis-data-v1.0`), never from a moving `main`; the freeze belongs to the harness spec (010).
