# Feature Specification: CI quality gates (infrastructure-repo, push scenario)

**Feature Branch**: `001-ci-quality-gates`

**Created**: 2026-12-07

**Status**: Draft (awaiting owner review)

**Input**: User description: "Mandatory CI quality gates for infrastructure code (constitution principle VI)"

**Issue**: triplom/infrastructure-repo#3 | **Milestone**: M1 Artefacts | **Baseline finding**: P-11 (and the enforcement
side of P-04, P-05, P-08)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Every pull request is checked automatically (Priority: P1)

As the repository owner, I want every pull request and every push to `main` to run the mandatory gates of
constitution principle VI, so that no shell warning, broken workflow, invalid manifest, leaked secret, mutable
image reference or masked failure reaches `main` unnoticed.

**Why this priority**: every later spec (002-008) is verified by these gates; without them the constitution is not enforceable.

**Independent Test**: open a pull request that adds one deliberate violation per gate; the check named
"quality-gates" fails and its log names the file and rule.

**Acceptance Scenarios**:

1. **Given** a pull request that adds a `run:` step ending in `|| true`, **When** the gates run, **Then** the
   `constitution-lint` gate fails and names the file, the line and rule `IV-masked-failure`.
2. **Given** a pull request that introduces a manifest with `image: nginx:latest`, **When** the gates run,
   **Then** the `constitution-lint` gate fails with rule `I-mutable-reference`.
3. **Given** a pull request that only changes documentation, **When** the gates run, **Then** all gates pass.
4. **Given** a push to `main`, **When** the gates run, **Then** the same gates run on the merged result.

---

### User Story 2 - Run the same gates locally with pinned tools (Priority: P1)

As a developer, I want one command that installs the exact pinned tool versions into the repository
(without `sudo` and without touching global tools or `~/.kube/config`) and runs all gates, so that "works on my
machine" equals "works in CI".

**Why this priority**: the experiment host is a shared workstation with other tooling and AKS contexts (principle IX
proposal); hermetic, verified tools are required for reproducibility (principle I).

**Independent Test**: on a clean checkout with only `git`, `python3` and `curl`, run the installer and the runner;
all tools are verified against pinned SHA-256 values and the runner prints a per-gate summary.

**Acceptance Scenarios**:

1. **Given** a clean checkout, **When** the installer runs, **Then** each tool is placed in `.tools/bin`, its
   SHA-256 is verified against `versions.env`, and nothing outside the repository directory is modified.
2. **Given** a tampered download (checksum mismatch), **When** the installer runs, **Then** it fails and removes the file.
3. **Given** installed tools, **When** the runner is started with `--gate shellcheck`, **Then** only that gate runs.

---

### User Story 3 - Legacy defects are recorded and cannot grow (Priority: P2)

As the repository owner, I want today's known defects recorded in a baseline file with their finding IDs, so that
the gates are green now, new defects fail immediately, and every fixed defect must be removed from the baseline
(a ratchet).

**Why this priority**: the repository has known defects (`baseline.md`); blocking every PR until all are fixed would
stall the work, while ignoring them would hide regressions.

**Independent Test**: remove a known defect from the code without editing the baseline -> the gate fails asking to
shrink the baseline; add a new defect -> the gate fails.

**Acceptance Scenarios**:

1. **Given** the current `main`, **When** the gates run, **Then** they pass and report N known failures, each with a finding ID.
2. **Given** a baseline entry whose target now passes, **When** the gates run, **Then** the run fails with
   "fixed; remove from known-failures".
3. **Given** a failing target that is not in the baseline, **When** the gates run, **Then** the run fails.

---

### User Story 4 - A real cluster accepts the rendered application manifests (Priority: P2)

As the repository owner, I want a smoke test that creates a throwaway KIND cluster on a GitHub-hosted runner and
validates every rendered application overlay against a real API server, so that schema-valid but cluster-invalid
manifests are caught.

**Why this priority**: static validation does not prove the API server accepts the objects.

**Independent Test**: run the smoke script locally (needs Docker): a one-node cluster is created with an isolated
kubeconfig, overlays are server-side dry-run applied, the cluster is deleted, and `~/.kube/config` is byte-identical
before and after.

**Acceptance Scenarios**:

1. **Given** valid overlays, **When** the smoke test runs, **Then** every overlay is accepted and the cluster is removed.
2. **Given** an overlay with an invalid field, **When** the smoke test runs, **Then** it fails naming the overlay.
3. **Given** the smoke test is aborted, **When** the process exits, **Then** the cluster is still deleted (cleanup trap).

---

### User Story 5 - The gates are themselves tested (Priority: P3)

As the repository owner, I want each gate to be proven to fail on a known-bad input and pass on a known-good input,
so that a misconfigured gate cannot silently pass everything.

**Why this priority**: a gate that never fails is worse than no gate.

**Independent Test**: `quality_gates.py --self-test` runs every gate against fixtures and asserts the expected outcome.

**Acceptance Scenarios**:

1. **Given** the fixtures, **When** the self-test runs, **Then** every gate fails on its bad fixture and passes on its good fixture.
2. **Given** a gate that is disabled by mistake, **When** the self-test runs, **Then** the self-test fails.

---

### Edge Cases

- A tool is missing or the wrong version -> the runner fails loudly (never skips a gate silently).
- A gate has no targets (for example no Helm chart in this repository) -> reported as "0 targets", passes explicitly.
- Network unavailable for schema download -> the gate fails with a clear message (no silent skip).
- A file matches both a gate rule and the baseline with a different rule -> only the exact (gate, target, rule) is known.
- Pull request from a fork: no secrets are required by any gate.
- Files that are not meant to be linted (generated, vendored, spec-kit, tool cache, fixtures) are excluded explicitly
  and the exclusion list is documented.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The repository MUST provide these gates: `shellcheck`, `actionlint`, `yamllint`, `gitleaks`, `kustomize`
  (build every overlay), `kubeconform` (rendered manifests), `helm` (lint and template every chart),
  `constitution-lint` (rules below).
- **FR-002**: All tool versions MUST be pinned in one file (`versions.env`) with SHA-256 of each downloaded artefact.
- **FR-003**: The installer MUST verify every download against the pinned SHA-256, MUST NOT use `sudo`, and MUST NOT
  write outside the repository directory.
- **FR-004**: One runner command MUST run all gates, support selecting gates, return non-zero on any unexpected
  failure, and print a per-gate summary (targets, passed, known, failed). It MUST also write a machine-readable JSON report.
- **FR-005**: The runner MUST implement a ratchet over `(gate, target, rule)` units using
  `.quality-gates/known-failures.txt`: unknown failure -> fail; known entry that now passes -> fail.
- **FR-006**: The baseline MUST record, for every known failure, the finding ID from `specs/000-sdd-bootstrap/baseline.md`
  (or `NEW-<n>` if the finding is not yet catalogued) and a short note.
- **FR-007**: `constitution-lint` MUST detect at least: masked failures (`|| true`, `continue-on-error: true`) [IV];
  simulation paths (`simulation mode`, exit 0 on missing secret) [IV]; mutable references (`:latest`, `releases/latest`,
  `/stable/`, `@latest`) [I]; `kubectl config use-context` / `set-context` [IX]; `--validate=false` [IV].
- **FR-008**: A workflow `quality-gates` MUST run on `pull_request`, on `push` to `main` and on `workflow_dispatch`,
  with `permissions: contents: read`, a `concurrency` group, and a timeout; it MUST NOT require repository secrets.
- **FR-009**: A smoke script MUST create a single-node KIND cluster with an isolated kubeconfig, refuse non-loopback
  API servers, server-side dry-run every kustomization directory under `apps/` and `templates/` (bases and overlays), apply the same ratchet as the static gates (gate `kind-smoke`), and always delete the cluster.
- **FR-010**: A self-test MUST prove each gate fails on a bad fixture and passes on a good one; fixtures MUST NOT
  contain real or secret-like strings committed to Git (the secret fixture is generated at run time).
- **FR-011**: `make test` MUST NOT mask failures; `make gates` runs the runner.
- **FR-012**: Documentation `docs/ci-gates.md` MUST describe installation, running, the ratchet, exclusions, and how to
  add a gate; the exclusion list MUST be in one place.
- **FR-013**: The runner, installer, smoke script, workflow and `versions.env` structure MUST be identical to the
  counterpart repository (`infrastructure-repo-argocd`), differing only in repository-specific baseline/config files.

### Key Entities

- **Gate**: a named check with a target enumerator and a pass/fail result per target.
- **Target**: a file or directory evaluated by a gate (for example a workflow file, an overlay directory).
- **Rule**: a sub-check within a gate (relevant for `constitution-lint`).
- **Known failure**: a `(gate, target, rule)` triple with finding ID and note, stored in the baseline.
- **Pinned tool**: a tool with version, URL pattern and SHA-256 in `versions.env`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A pull request that adds any one of the seven deliberate violations (shell warning, bad workflow,
  invalid YAML, invalid kustomization, mutable image reference, `|| true`, generated secret) fails the
  `quality-gates` check, and the log names the file and rule.
- **SC-002**: On the current `main`, the full gate run passes (ratchet) and reports 0 unexplained failures; every
  known failure has a finding ID.
- **SC-003**: `quality_gates.py --self-test` passes and covers every gate with at least one failing and one passing fixture.
- **SC-004**: On a clean checkout the installer plus a full gate run finish in under 10 minutes on a GitHub-hosted
  runner, and the repository directory is the only location written.
- **SC-005**: Running the smoke test locally leaves `~/.kube/config` byte-identical (SHA-256 before = after) and leaves
  no KIND cluster or container behind.
- **SC-006**: The gate files that must be identical across the two repositories have identical SHA-256 (checked by
  the parity gate in spec 013).

## Assumptions

- Gates run on Linux x86-64 (GitHub-hosted `ubuntu-latest` and the WSL2 experiment host); other platforms are out of scope.
- Network access to GitHub releases, `dl.k8s.io`, `get.helm.sh`, PyPI and the pinned CRD schema catalog is available.
- Pinned kind version and node image used by the smoke test are initial values owned by spec 002.
- `shellcheck` severity threshold is `warning`; stricter levels can be adopted later by editing `versions.env`/config.
- The existing `.pre-commit-config.yaml` stays; the yamllint configuration is aligned with it (relaxed, 120 columns).
- Fixing the defects recorded in the baseline is out of scope (specs 002-008); only recording and ratcheting them is in scope.
- No application unit tests exist yet; adding them is out of scope and the gap is documented.
