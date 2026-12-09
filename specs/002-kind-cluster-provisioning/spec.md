# Feature Specification: KIND cluster provisioning (infrastructure-repo, push scenario)

**Feature Branch**: `002-kind-cluster-provisioning`

**Created**: 2026-12-08

**Status**: Draft (awaiting owner review)

**Input**: User description: "Reproducible creation and teardown of the dev/qa/prod KIND clusters with pinned kind and node
image, one kubeconfig per cluster, a documented port plan, and no change to the user's kubectl context"

**Issue**: triplom/infrastructure-repo#4 | **Counterpart**: triplom/infrastructure-repo-argocd#4 | **Milestone**: M1 Artefacts | **Depends on**: 001

**Baseline findings**: P-06, P-08, P-10, P-20 (kind scripts only) and the new P-21 (see `specs/000-sdd-bootstrap/baseline.md`)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Create the three clusters from nothing with one command (Priority: P1)

As the repository owner, I want one command that creates `dev-cluster`, `qa-cluster` and `prod-cluster` (one control-plane
and two workers each) from the pinned node image and only returns when every node is Ready, so that every measurement
run starts from the same topology.

**Why this priority**: every later spec (platform, ArgoCD, workflows, experiments) needs these clusters; the thesis
reports one topology and one Kubernetes version, and v13 mixed 1.29, 1.30 and 1.32.

**Independent Test**: on a host with Docker and no kind clusters, run `kind/setup-kind.sh`; three clusters with three
Ready nodes each exist, every kubelet reports the pinned version, and the SHA-256 of `~/.kube/config` is the same before
and after.

**Acceptance Scenarios**:

1. **Given** no clusters and free ports, **When** `kind/setup-kind.sh` runs, **Then** it exits 0 after all nine nodes are
   Ready and CoreDNS is available, and prints one summary line per cluster.
2. **Given** the run finished, **Then** each cluster has its own kubeconfig file (mode 600) in a gitignored directory, and its
   API server is `https://127.0.0.1:<port>` (6443, 6444, 6445).
3. **Given** a port of the plan is already in use, **When** setup starts, **Then** it fails before creating anything and
   names the port.
4. **Given** Docker is not reachable or the Docker endpoint is not a local socket, **When** setup starts, **Then** it
   exits 2 with an actionable message and changes nothing.
5. **Given** a pull request, **When** CI runs, **Then** a hosted-runner job creates `dev-cluster`, verifies it, re-runs setup,
   tears it down, re-creates it and tears it down again.

---

### User Story 2 - Running setup again is safe (Priority: P1)

As the repository owner, I want setup to be idempotent, so that I can run it at any time (for example after a reboot or
a half-finished attempt) without destroying a working cluster and without silently accepting a broken one.

**Why this priority**: v13's script printed "already exists, skipping" for any cluster of that name, healthy or not.

**Independent Test**: run setup twice; the second run reports "unchanged" for each cluster and the node container IDs are
identical before and after.

**Acceptance Scenarios**:

1. **Given** healthy clusters, **When** setup runs again, **Then** it exits 0, reports each cluster as unchanged and does
   not create, restart or delete any container.
2. **Given** a cluster whose node is not Ready, or whose node image or Kubernetes version differs from the pin, **When**
   setup runs without `--force`, **Then** it exits 1, names the difference and changes nothing.
3. **Given** the same cluster, **When** setup runs with `--force` for that environment, **Then** only that cluster is deleted
   and re-created.
4. **Given** a healthy cluster whose kubeconfig file was deleted, **When** setup runs, **Then** the file is re-exported
   (mode 600) and the cluster is not re-created.
5. **Given** a creation that fails (for example a node never becomes Ready within the timeout), **When** setup ends, **Then** it
   exits 1, the half-created cluster is deleted (unless `KIND_KEEP_ON_FAILURE=1`) and the log says which check failed.

---

### User Story 3 - Teardown removes only what this project created (Priority: P1)

As the repository owner, I want a teardown command that deletes the three experiment clusters and their kubeconfig
files and nothing else, so that other kind clusters and my own kubectl contexts (including AKS) are never touched.

**Why this priority**: the host also runs other kind clusters and holds AKS contexts; the constitution (principle IX)
forbids this project from touching them.

**Independent Test**: create a decoy kind cluster, run setup and teardown; the decoy is still running afterwards and
`~/.kube/config` is byte-identical.

**Acceptance Scenarios**:

1. **Given** the three clusters, **When** `kind/teardown-kind.sh` runs, **Then** no container, kubeconfig file or cluster of
   these names remains and an unrelated kind cluster is still running.
2. **Given** an argument that is not `dev`, `qa` or `prod` (for example `girus`), **When** teardown runs, **Then** it exits 2 and
   deletes nothing.
3. **Given** nothing to delete, **When** teardown runs, **Then** it exits 0.
4. **Given** any run of setup or teardown, **Then** `~/.kube/config` and the current kubectl context are unchanged.

---

### User Story 4 - Versions are pinned in one place, documented and verified (Priority: P2)

As the repository owner, I want kind, the node image, Kubernetes, kubectl, Helm and kustomize pinned once and listed in
`docs/versions.md`, so that the thesis can cite one table and no file can drift from it.

**Why this priority**: constitution principle I; the v13 text cites three Kubernetes versions.

**Independent Test**: change the node image in a cluster config or in a script; `kind/tests/static-checks.sh` fails and names
the file. Edit `versions.env` without regenerating `docs/versions.md`; the check fails.

**Acceptance Scenarios**:

1. **Given** `versions.env`, **Then** it defines `KIND_VERSION`, `KIND_NODE_IMAGE` (tag and digest), `KUBERNETES_VERSION`,
   `KUBECTL_VERSION`, `HELM_VERSION` and `KUSTOMIZE_VERSION`, and `docs/versions.md` is generated from it.
2. **Given** a tracked file that names `kindest/node:` or a kind version different from the pin, **When** the static check
   runs, **Then** it fails naming the file.
3. **Given** a cluster just created, **Then** setup has verified that every kubelet reports `v<KUBERNETES_VERSION>` and that
   every node container runs the pinned image ID.

---

### User Story 5 - Port plan and topology are documented and checked (Priority: P2)

As the repository owner, I want the host port plan in `docs/kind-clusters.md` and a check that it equals the cluster
configuration files, so that thesis Appendix C.1 can be copied from it without re-checking.

**Why this priority**: finding P-10: the v13 text and the repository disagree on host ports.

**Independent Test**: change one `hostPort` in a config; the static check fails.

**Acceptance Scenarios**:

1. **Given** the three configs, **Then** each defines one control-plane and two workers, an API server on `127.0.0.1`, the
   NodePort range for its environment and its two ingress host ports, and none defines `image:` or host mounts.
2. **Given** `docs/kind-clusters.md`, **Then** its table equals the values parsed from the configs.

---

### User Story 6 - Both scenarios use the same cluster definition (Priority: P2)

As the repository owner, I want to prove that the push and the pull repository provision identical clusters, so that
cluster provisioning is never a difference between treatments.

**Why this priority**: constitution principle II.

**Independent Test**: `scripts/parity-check.sh --other <path to the other repository>` exits 0 on matching repositories and
names the first differing file when one is modified.

**Acceptance Scenarios**:

1. **Given** both repositories on this feature, **When** the parity check runs from either side, **Then** it exits 0 for every
   file in `scripts/parity-files.txt`.
2. **Given** one file modified in one repository, **Then** the check exits 1 and prints that file.

---

### Edge Cases

- Required tool missing or not at the pinned version -> fail with the command that installs it
  (`scripts/ci/install-tools.sh smoke`); setup never installs software and never uses `sudo`.
- A cluster of the same name created by the v13 script exists (different node image) -> treated as a mismatch (US2.2).
- Other kind clusters or containers on the host (for example `girus`) -> never listed, touched or deleted.
- Kubeconfig directory not writable -> fail before creating anything.
- The shared Docker network `kind` stays after teardown (it belongs to kind and may serve other clusters); it is not an error.
- Linux x86-64 only (same scope as `versions.env`); other platforms are out of scope.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Setup MUST create `dev-cluster`, `qa-cluster` and `prod-cluster`, each with one control-plane and two workers,
  from the node image in `KIND_NODE_IMAGE`, with the API server on `127.0.0.1` at ports 6443, 6444 and 6445.
- **FR-002**: Setup and teardown MUST NOT modify `~/.kube/config` or the current kubectl context: every `kind` call uses
  `--kubeconfig <per-cluster file>`, every `kubectl` call uses `--kubeconfig`, and `kubectl config use-context` is never run.
- **FR-003**: Each cluster MUST have its own kubeconfig file `<env>-cluster.kubeconfig` in `KIND_KUBECONFIG_DIR` (default
  `.kube/` in the repository, mode 700, files mode 600, gitignored). Base64 copies MUST NOT be written.
- **FR-004**: Before creating anything, setup MUST check: not root; Docker reachable through a local socket; `kind` and
  `kubectl` present at the pinned versions in `.tools/bin` (never global tools, never installed by the script, no `sudo`);
  all host ports of the clusters to be created are free; the kubeconfig directory is writable.
- **FR-005**: After creation, setup MUST wait (explicit timeout, default 300 s per cluster) until all three nodes are
  Ready and CoreDNS is available, and MUST verify node count, kubelet version, node image ID and loopback API server.
- **FR-006**: Setup MUST be idempotent as in User Story 2, including `--force <env>`, kubeconfig re-export, `--verify`
  (check only, no change) and deletion of a half-created cluster on failure.
- **FR-007**: Teardown MUST accept only `dev`, `qa` or `prod`, delete those clusters and their kubeconfig files, succeed
  when nothing exists, and verify that no node container of these clusters remains.
- **FR-008**: `versions.env` MUST be the single source of the versions listed in User Story 4; `docs/versions.md` MUST be
  generated from it by `scripts/gen-versions-doc.sh`, which also has a `--check` mode.
- **FR-009**: `docs/kind-clusters.md` MUST document topology, names, contexts, API ports, NodePort ranges, ingress host ports,
  kubeconfig location, usage and the safety rules; `kind/tests/static-checks.sh` MUST compare its table with the configs.
- **FR-010**: Cluster configs MUST NOT set `image:`, host mounts or non-loopback addresses; the node image comes only from
  `versions.env`.
- **FR-011**: `scripts/parity-check.sh --other <dir>` MUST compare, by SHA-256, every file listed in
  `scripts/parity-files.txt` between the two repositories and report every difference.
- **FR-012**: A CI job `kind-lifecycle` on a GitHub-hosted runner MUST run the lifecycle test for `dev-cluster`
  (create, verify, re-run, decoy survives teardown, re-create, teardown); the static checks MUST run in the `gates` job.
- **FR-013**: The Makefile MUST provide `kind-up`, `kind-down`, `kind-verify` and `kind-test` targets that call these scripts,
  without `use-context` and without masked failures.
- **FR-014**: The ratchet baseline MUST shrink by every entry this feature fixes (`kind/setup-kind.sh`,
  `kind/clusters/*.yaml`, the kind-related lines of the Makefile) and the gates MUST pass.
- **FR-015**: Every bootstrap, deployment and test of this feature MUST leave thesis evidence in
  `specs/002-kind-cluster-provisioning/evidence/` as defined in `docs/evidence.md`: the full transcript, raw CSV/TSV files (check
  results, timings taken from the scripts' own `elapsed=` output, node CPU and memory, host memory and load, container IDs),
  `env-manifest.json` from a clean committed tree, generated `tables.md`, terminal screenshots, `figure-map.md` and `SHA256SUMS`.
  `kind/tests/lifecycle.sh --evidence DIR` produces them (`make kind-evidence`).

### Key Entities

- **Environment**: `dev`, `qa` or `prod`; maps to cluster name `<env>-cluster`, context `kind-<env>-cluster`, config file,
  API port and host port plan.
- **Pin set**: the version keys in `versions.env`, rendered in `docs/versions.md`.
- **Kubeconfig file**: credentials of one cluster, never committed, never merged into `~/.kube/config`.
- **Parity manifest**: `scripts/parity-files.txt`, the files that must be byte-identical in both repositories.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From zero, `kind/setup-kind.sh` leaves nine Ready nodes whose kubelet version equals `KUBERNETES_VERSION`;
  the elapsed time and memory use are recorded in `evidence.md` (feasibility input for the experiment host).
- **SC-002**: The SHA-256 of `~/.kube/config` and the current context are identical before and after setup, re-run,
  teardown and the full lifecycle test.
- **SC-003**: A second setup run changes nothing: all node container IDs are identical before and after.
- **SC-004**: After teardown no container, kubeconfig file or cluster of the three names remains; a decoy cluster survives.
- **SC-005**: `kind/tests/static-checks.sh` reports 0 drift between `versions.env`, `docs/versions.md`, the scripts, the
  configs and `docs/kind-clusters.md`, and fails on each of five deliberate drifts.
- **SC-006**: `scripts/parity-check.sh` reports 0 differences between the two repositories.
- **SC-007**: The `kind-lifecycle` job passes on a GitHub-hosted runner in under 10 minutes.
- **SC-008**: The known-failure baseline shrinks by the entries listed in FR-014 and the gates pass.
- **SC-009**: The evidence directory of a full three-cluster run (with a 60 s idle sample) contains every file named in FR-015;
  re-running the table generator on the raw files gives an identical `tables.md`; `figure-map.md` assigns every table and
  screenshot to a thesis location (chapter and section, figure, table or appendix).

## Assumptions

- Linux x86-64 with Docker Engine (tested here: 29.10.1, WSL2, 4 CPU, 16 GB); no `sudo` is needed once Docker works.
- The pins stay at the values already used on the host and in spec 001: kind 0.27.0 and `kindest/node:v1.32.2` pinned by
  digest: the node image already in use on the experiment host (the v13 text mixes 1.29, 1.30 and 1.32). Kubernetes 1.32 is past
  upstream end of life; the experiment prefers reproducibility over currency and records this in `docs/versions.md`. Changing the
  pin is a deliberate edit of `versions.env`.
- The ingress host ports (80 and 443 inside the node to 8080/8443, 9080/9443, 10080/10443) are reserved here;
  the ingress controller itself belongs to spec 006.
- How the self-hosted runner receives a kubeconfig belongs to spec 004; the former base64 export is dropped here.
- The `use-context` calls in the workflows and in the monitoring scripts belong to specs 004, 005 and 007.
- The lifecycle test needs Docker; the static checks need only Bash and the Python from `.tools/venv`.
