# Feature Specification: Self-hosted runner and credentials (push scenario)

**Feature Branch**: `004-runner-and-credentials`

**Created**: 2026-12-10

**Status**: Implemented, merged and verified on the host (2026-12-10)

**Input**: Issue triplom/infrastructure-repo#6; baseline findings P-03, P-06, P-14; owner decisions of 2026-12-09 and 2026-12-10 (dedicated unprivileged user and kubeconfigs as files, not GitHub secrets: 12-09; stop and remove the old runner, read-only workflow token defaults: 12-10); owner rule: every bootstrap needs evidence (`docs/evidence.md`).

**Milestone**: M1 Artefacts | **Depends on**: 002 (KIND clusters) | **Counterpart**: the pull scenario never reaches a cluster from CI (its spec 004 is the ArgoCD bootstrap)

## Why this is urgent
When this spec started, a runner was already installed on the host as a systemd service **under the owner's own account** (member of the `docker` group, able to read `~/.kube/config` with real AKS contexts), registered to this **public** repository with the label `kind-infra`, and referenced by no workflow. Its credentials (`actions-runner/.credentials*`) and a `.env` with a token lived inside the repository directory. It was found on 2026-12-09; on 2026-12-10 the owner approved stopping it, and it was stopped, disabled, deregistered and its files deleted (record: `evidence/decommission.md`). This spec builds the replacement and the rules that keep such a runner harmless.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The runner cannot reach anything but the experiment (Priority: P1)

As the repository owner, I want the runner to be a dedicated user that cannot read my home directory, my real kubeconfig, or the Docker socket, and cannot become root, so that a malicious or buggy workflow can do no more than reach the throw-away KIND clusters.

**Independent Test**: as the runner user, `cat /home/<owner>/.kube/config`, `docker ps`, `sudo -n true` and a write outside its own directories all fail; the service unit carries the hardening options.

**Acceptance Scenarios**:
1. **Given** the installed service, **When** the isolation test runs as the runner user, **Then** every forbidden action is denied and the allowed one (reading `/srv/gh-runner/kubeconfig/`) succeeds.
2. **Given** the unit file, **Then** it sets `User`, `NoNewPrivileges`, `ProtectHome`, `ProtectSystem=strict`, `PrivateTmp`, an empty capability set and write access to the runner directory only.
3. **Given** a workflow that targets the runner from a `pull_request` or `pull_request_target` trigger, **Then** the static check fails (a fork must never run code on the host).

### User Story 2 - Each environment's cluster is reachable by its own kubeconfig (Priority: P1)

As the experimenter, I want the kubeconfig of each KIND cluster published to the runner after the cluster is created, so that a job can address exactly one cluster per environment, and production waits for the owner's approval.

**Acceptance Scenarios**:
1. **Given** three KIND clusters, **When** `runner/publish-kubeconfigs.sh` runs, **Then** `/srv/gh-runner/kubeconfig/<env>-cluster.kubeconfig` exists for each (owner-writable, runner-readable only, mode 0640); a kubeconfig whose API server is not loopback is refused.
2. **Given** the runner smoke workflow, **When** it runs for `dev`, **Then** the job (`environment: dev`, labels `[self-hosted, linux, kind]`) lists the three nodes of `dev-cluster`; for `qa` and `prod` the same, `qa` and `prod` only from `main`, `prod` after the owner approves.
3. **Given** GitHub Environments `dev`, `qa`, `prod`, **Then** `prod` has the owner as required reviewer and `qa` and `prod` accept deployments from `main` only.

### User Story 3 - Hosted-runner jobs never see cluster credentials (Priority: P1)

As the author, I want proof that a job on a GitHub-hosted runner has no kubeconfig and cannot reach a cluster, so that the "push" claim "the pipeline reaches the cluster" is true only on the runner.

**Acceptance Scenarios**:
1. **Given** the smoke workflow, **When** its hosted negative job runs, **Then** it finds no kubeconfig and no `KUBECONFIG`, cannot connect to `127.0.0.1:6443`, and fails the job if either is not the case.
2. **Given** any workflow, **Then** a job on a hosted runner that mentions `KUBECONFIG`, a kubeconfig secret or the kubeconfig directory fails the static check.

### User Story 4 - Setup and removal are scripted, pinned and tested (Priority: P2)

As the author, I want `runner/setup-runner.sh` and `runner/teardown-runner.sh` (run as root by the owner), a pinned runner version with its SHA-256, a registration token that never touches a file or log, and a test that exercises everything except the registration in a throw-away container.

### User Story 5 - The repository holds no runner or credential files (Priority: P2)

As the author, I want no `actions-runner/`, `.env` or kubeconfig inside the repository tree, the documentation (`AGENTS.md`, `docs/`) updated, and a check that keeps it that way.

### User Story 6 - Evidence for the thesis (Priority: P2)

As the author, I want isolation, reach, environment, hosted-negative, setup-test and settings evidence in the evidence format for Chapter 6 (test environment), Appendix A.3, B.11 and the threats to validity.

## Edge Cases
- The kind clusters are re-created (new certificates): the kubeconfigs must be published again; a stale file fails the job loudly (`x509`), never silently.
- GitHub refuses a runner version that is too old: the runner runs with `--disableupdate` so the version is the pinned one; the pin is refreshed by a recorded change when GitHub refuses it.
- The runner host reboots: the service starts at boot; a job that was running is failed by GitHub.
- The pull repository's `triplom-linux` runner (a different machine, legacy) is out of scope and untouched.
- Fork pull requests: the repository setting requires approval for all external contributors, and no workflow with a self-hosted job has a pull-request trigger.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `runner/versions.env` MUST pin the runner version, tarball URL and SHA-256; `runner/setup-runner.sh` MUST verify the checksum before extracting and refuse a mismatch.
- **FR-002**: `runner/setup-runner.sh` (root; idempotent) MUST create the system user `gh-runner` without login shell, without sudo and without Docker group membership, with the directories `/srv/gh-runner/{runner,kubeconfig}` and the modes of the design; install the runner with `--disableupdate`; register it to this repository only, with the labels `self-hosted,linux,kind`, using a registration token from the environment; install a hardened systemd unit and start it. It MUST NOT install packages, use `curl | sh`, write the token to a file, or put it in a log.
- **FR-003**: `runner/teardown-runner.sh` MUST stop and disable the service, remove the registration (with a removal token, or by API when none is given), the unit, the directories and the user.
- **FR-004**: `runner/publish-kubeconfigs.sh [env...]` MUST copy `.kube/<env>-cluster.kubeconfig` of loopback clusters to `/srv/gh-runner/kubeconfig/` with mode 0640 and refuse anything else; `runner/environments.sh` MUST create GitHub Environments `dev`, `qa`, `prod` idempotently (prod reviewer = the owner; qa and prod from `main` only).
- **FR-005**: `.github/workflows/runner-smoke.yaml` MUST be `workflow_dispatch` only, with a hosted negative job and one runner job per selected environment (`runs-on: [self-hosted, linux, kind]`, `environment:`), minimal permissions, actions pinned by SHA.
- **FR-006**: `runner/tests/static-checks.sh` (+ `--self-test`) MUST fail on: a self-hosted job with a pull-request trigger; a hosted job that uses a kubeconfig; a missing hardening option; an unpinned or malformed runner pin; a forbidden pattern in the scripts; a runner or credential file tracked in the repository; a script hidden by `.gitignore`.
- **FR-007**: `runner/tests/container-test.sh` MUST run the setup and teardown logic in a throw-away container (no registration, no service) and prove the checksum refusal, the user and directory modes, idempotence and the removal; `runner/tests/isolation.sh` MUST prove User Story 1 on the real host.
- **FR-008**: The repository settings MUST be: default workflow token `read`, workflows may not approve pull requests, fork pull-request workflows require approval for all external contributors; before and after recorded.
- **FR-009**: `docs/runner.md`, `AGENTS.md` and the constitution (principle V, version 1.3.0, both repositories) MUST describe the design; the old runner's removal is recorded.
- **FR-010**: Evidence per `docs/evidence.md` in `specs/004-runner-and-credentials/evidence/`.

## Success Criteria *(mandatory)*
- **SC-001**: The isolation test passes on the host: five denied actions, one allowed.
- **SC-002**: The smoke workflow reaches `dev` (and `qa`, `prod` from `main`) from the runner; `prod` waits for the owner.
- **SC-003**: The hosted negative job passes (no kubeconfig, no route to the API).
- **SC-004**: The static checks pass and each of their drifts is detected by the self-test; the container test passes.
- **SC-005**: Settings before and after are in the evidence; the repository tree holds no runner or credential file.

## Assumptions
- Applications, workflows that deploy and the push CD logic are spec 005; this spec provides the runner, the credentials model and the smoke workflow they use.
- The host is the owner's WSL2 Ubuntu 24.04 with systemd as PID 1; creating a user and a service needs root, so the owner (or an agent on the owner's explicit say-so) runs the setup script.
- KIND publishes the API server ports on loopback, which every local user can connect to; the kubeconfig (client certificate) is what grants access.
- GitHub Environments carry the approval gate, not credentials: KIND client certificates change on every cluster re-creation (30 or more per experiment), so a stored secret would be stale each time and would leave the machine for no benefit (the clusters are reachable on loopback only).
