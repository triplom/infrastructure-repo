# Implementation Plan: KIND cluster provisioning (infrastructure-repo)

**Branch**: `002-kind-cluster-provisioning` | **Date**: 2026-12-08 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-kind-cluster-provisioning/spec.md`

## Summary
Replace the v13 `kind/setup-kind.sh` (installs software with `sudo`, writes credentials into the repository root, rewrites
`~/.kube/config`, does not pin the node image, returns before the workers are Ready) with a small Bash toolkit:
`kind/lib/common.sh`, `kind/setup-kind.sh`, `kind/teardown-kind.sh`. Versions come only from `versions.env`; each cluster
gets its own kubeconfig in a gitignored directory; creation is verified (nodes, versions, image, loopback); setup is
idempotent and teardown touches nothing but the three experiment clusters. Two test scripts (static, lifecycle), a
generated `docs/versions.md`, a port-plan document, a parity script and a CI job complete it. The scripts and configs are
byte-identical in `infrastructure-repo` and `infrastructure-repo-argocd` (principle II).

## Technical Context

**Language/Version**: Bash 5 (`set -euo pipefail`, shellcheck-clean); Python from `.tools/venv` (PyYAML, installed for yamllint) only for the static checks
**Primary Dependencies** (pinned, from `versions.env`, installed by `scripts/ci/install-tools.sh smoke`): kind 0.27.0, kubectl 1.32.13, `kindest/node:v1.32.2@sha256:f226...3142f`; Docker Engine (host tool, not pinned, recorded in the environment manifest by spec 010)
**Storage**: files only: `.kube/<env>-cluster.kubeconfig` (gitignored, 600)
**Testing**: `kind/tests/static-checks.sh` (no Docker), `kind/tests/lifecycle.sh` (Docker, decoy cluster, container-ID and kubeconfig SHA-256 comparisons)
**Target Platform**: Linux x86-64 (WSL2 host, GitHub `ubuntu-latest`)
**Project Type**: infrastructure repository (shell tooling and YAML)
**Performance Goals**: nine nodes Ready on the experiment host (measured and recorded, SC-001); `kind-lifecycle` job < 10 min (SC-007)
**Constraints**: no `sudo`, no software installation, never touch `~/.kube/config`, loopback API server and loopback host ports, explicit timeouts, no masked failures
**Scale/Scope**: 3 clusters x 3 nodes; 2 scripts + 1 library, 3 configs, 2 tests, 1 generator, 1 parity script, 2 documents

## Constitution Check

| Principle | How this plan complies |
|---|---|
| I Reproducibility by pinning | kind, node image (digest), Kubernetes, kubectl only from `versions.env`; `docs/versions.md` generated; static check finds drift; setup verifies the running version and image |
| II Scenario parity | identical scripts, configs, tests and manifest in both repos; `scripts/parity-check.sh` (FR-011); wired into CI by spec 013 |
| III Git is the source of truth | n/a (cluster provisioning only) |
| IV Fail loudly | explicit timeouts; no `|| true`; failed creation exits 1 and cleans up; no "already exists, skipping" for broken clusters |
| V Least privilege, no secrets in Git | kubeconfigs outside tracked paths, mode 600, no base64 copies (root cause of P-15); no `sudo` |
| VI Verifiable gates | static checks in the `gates` job; `kind-lifecycle` job; acceptance tests written first (T003, T004) |
| VII Measurement integrity | all numbers come from `kind/tests/lifecycle.sh --evidence` (raw CSV, manifest, generated tables, screenshots, checksums); see D13 |
| VIII Brownfield safety | names `dev-cluster|qa-cluster|prod-cluster`, contexts `kind-<env>-cluster` and the host ports unchanged; v13 behaviour recorded in `baseline.md` |
| IX Local-only blast radius | `--kubeconfig` everywhere, no `use-context`, loopback API and host ports, local Docker socket required, teardown limited to three names |

No violations; no complexity exceptions.

## Evidence from probes (2026-12-08, this host)

Two throwaway clusters (1 control-plane, 1 worker, pinned image, isolated kubeconfig, API on 127.0.0.1) were created and
deleted:

| Probe | Result |
|---|---|
| Plain config (no mounts) | created in 40 s; `github.com` and `ghcr.io` resolve from a pod; image pull of `busybox` from Docker Hub works; node `resolv.conf` points to the Docker bridge gateway |
| Config with the pull repo's `/etc/resolv.conf` mount | creation fails: kind "could not find a log line that matches 'Reached target .*Multi-User System.*'"; the node never boots (finding L-22) |
| `kind create/delete --kubeconfig <file>` | `~/.kube/config` SHA-256 and current context (`aks-sca-d-base`) unchanged |
| `kind create --wait 180s` | returned while the worker was still `NotReady`; setup must wait for all nodes itself (finding P-21) |

## Design decisions

- **D1 Hermetic tools**: scripts prepend `<repo>/.tools/bin` to `PATH` and require `kind` and `kubectl` at the pinned
  versions; they never fall back to global tools and never install anything. Missing -> exit 2 and print
  `scripts/ci/install-tools.sh smoke`.
- **D2 Kubeconfig per cluster in `.kube/`**: `KIND_KUBECONFIG_DIR` (default `<repo>/.kube`, mode 700), file
  `<env>-cluster.kubeconfig` (mode 600), created by `kind create cluster --kubeconfig <file>` and re-exported with
  `kind get kubeconfig --name <cluster> > <file>`. `.gitignore` covers `.kube/`. No file is written to the repository
  root and no base64 copy exists; how the self-hosted runner gets a credential is spec 004.
- **D3 One source for the node image**: configs have no `image:`; setup passes `--image "$KIND_NODE_IMAGE"`. The static
  check rejects `image:` in configs and any other `kindest/node:` reference that differs from the pin.
- **D4 Health definition** (used by `--verify`, idempotency and after creation): the cluster exists (`kind get clusters`);
  3 nodes, all Ready; every kubelet `v<KUBERNETES_VERSION>`; every node container's `Config.Image` equals `KIND_NODE_IMAGE`;
  kubeconfig server is loopback; CoreDNS deployment available.
- **D5 Idempotency per environment**: absent -> create + verify; present and healthy -> `unchanged` (re-export the kubeconfig
  if missing); present and unhealthy -> exit 1 naming the failed check, unless `--force` (delete + create). A cluster
  that fails verification right after creation is deleted (unless `KIND_KEEP_ON_FAILURE=1`).
- **D6 Pre-flight before any change**: not root; local Docker endpoint (`DOCKER_HOST` unset or `unix://`, and the active Docker
  context endpoint is `unix://`); pinned tools; ports free (`ss -ltn`, API port and every `hostPort` of the clusters to create);
  kubeconfig directory writable. Failures exit 2.
- **D7 Plain cluster config** (probe above): no `extraMounts`, no `image:`, `apiServerAddress` and every `listenAddress`
  `127.0.0.1` (host ports are not exposed to the LAN). Ports and NodePort ranges stay as in v13 (principle VIII); `docs/kind-clusters.md`
  corrects the thesis text, not the repository (finding P-10).
- **D8 Kubernetes version key**: add `KUBERNETES_VERSION=1.32.2` to `versions.env`; `KUBERNETES_SCHEMA_VERSION` (kubeconform) becomes
  `${KUBERNETES_VERSION}`; the static check requires the node image tag to equal `v${KUBERNETES_VERSION}`.
- **D9 `docs/versions.md` is generated** by `scripts/gen-versions-doc.sh` (`--check` fails on drift). It lists every key of
  `versions.env` with the owner spec and adds the rows still owned by later specs (ArgoCD, charts) as "not yet pinned".
- **D10 Teardown by construction**: it accepts only `dev|qa|prod`, maps them to `<env>-cluster`, runs
  `kind delete cluster --name <n> --kubeconfig <file>`, removes the file, then checks `kind get nodes` and `docker ps` for leftovers.
  It never lists or deletes any other cluster, and leaves the shared Docker network `kind`.
- **D11 Parity manifest**: `scripts/parity-files.txt` lists the shared files (the 30 files of spec 001 plus this feature's files);
  `scripts/parity-check.sh --other <dir>` compares SHA-256 and prints every difference. CI wiring across repositories is spec 013.
- **D12 Tests**: `static-checks.sh` (fast, no Docker, runs in the `gates` job and in `make test`); `lifecycle.sh [--all]`
  (Docker): from zero, verify, re-run (container IDs and `~/.kube/config` SHA-256 identical), decoy cluster survives
  teardown, teardown leaves nothing, re-create, teardown. CI runs it for `dev` only; the full three-cluster run is the local
  evidence in `evidence.md`.

- **D13 Evidence by construction** (docs/evidence.md, FR-015): `lifecycle.sh --evidence DIR` re-runs itself through `tee`
  (`lifecycle.log`) and records `checks.tsv`, `timings.csv` (taken from the `elapsed=<n>s` the scripts print on their `RESULT`
  lines), `resources.csv` (`docker stats` of the node containers, decoy excluded, after creation and after a 60 s idle wait),
  `host.csv` (`MemAvailable` and load at each phase), `containers.tsv` (container IDs after each operation, idempotency proof)
  and `env-manifest.json` (`scripts/evidence/env_manifest.py`: host, Docker and tool versions, pins, commit, no names or secrets).
  `scripts/evidence/lifecycle_tables.py` generates `tables.md`; `scripts/evidence/term_shot.py` renders the log into PNG pages;
  `SHA256SUMS` is written last. The final run is made from a clean committed tree (`make kind-evidence`) in both repositories,
  one after the other. `figure-map.md` (by hand) assigns each artefact to a thesis location.

## Interfaces

```
kind/setup-kind.sh    [--force] [--verify] [--timeout SECONDS] [dev|qa|prod ...]   (default: all three)
kind/teardown-kind.sh [dev|qa|prod ...]                                            (default: all three)
kind/tests/static-checks.sh
kind/tests/lifecycle.sh [--all] [--evidence DIR] [--settle SECONDS] [--other DIR]   (default: dev only, no evidence)
scripts/gen-versions-doc.sh [--check]
scripts/parity-check.sh --other <dir>
Environment: KIND_KUBECONFIG_DIR, KIND_KEEP_ON_FAILURE, KIND_TIMEOUT (default 300)
Exit codes: 0 ok | 1 check or creation failed | 2 usage or pre-flight failure
Output of setup/teardown: one line "RESULT <env>-cluster <state> elapsed=<n>s" per cluster
```

## Files

```
kind/lib/common.sh  kind/setup-kind.sh  kind/teardown-kind.sh
kind/clusters/{dev,qa,prod}-cluster-config.yaml           (cleaned, identical in both repos)
kind/tests/static-checks.sh  kind/tests/lifecycle.sh  kind/tests/forbidden-patterns.txt
scripts/gen-versions-doc.sh  scripts/parity-check.sh  scripts/parity-files.txt
scripts/evidence/{env_manifest.py,lifecycle_tables.py,term_shot.py}
docs/versions.md (generated)  docs/kind-clusters.md  docs/evidence.md
specs/002-kind-cluster-provisioning/evidence/   (generated by `make kind-evidence`, committed)
versions.env (KUBERNETES_VERSION)  .gitignore (.kube/)  Makefile (kind-up, kind-down, kind-verify, kind-test)
.github/workflows/quality-gates.yaml (jobs: static checks step, kind-lifecycle)
specs/002-kind-cluster-provisioning/{spec,plan,tasks,evidence}.md  specs/000-sdd-bootstrap/baseline.md (new findings)
```

## Baseline impact (ratchet)
Entries expected to disappear from `.quality-gates/known-failures.txt`: `kind/setup-kind.sh` (I-mutable-reference, IX-use-context,
shellcheck), `kind/clusters/*.yaml` (yamllint, no newline at end of file).
Makefile entries (IX-use-context, IV-masked-failure) disappear only if no other instance remains in the Makefile: the `deploy` target also
runs `use-context` and is left to spec 005. The exact numbers are recorded in `evidence.md` after the run.

## Impact on other scripts (follow-ups, outside this spec)
The clusters are no longer registered in `~/.kube/config`, so a script that expects the context `kind-<env>-cluster` there stops
working until its own spec moves it to `--kubeconfig` (found with `git grep`):
`kind/monitoring-stack.sh`, `kind/simple-monitoring.sh`, the `deploy` target of the Makefile and `infrastructure/github-registry/github-setup.sh`
(specs 004, 005, 007). The workflows read their kubeconfig from the `KUBECONFIG` secret and are not affected by this spec; spec 004
replaces that secret by one credential per cluster. The pull request description states this behaviour change.

## Risks
- Docker or kind behaviour differs on the hosted runner (cgroup, IPv6) -> the CI job is the proof; failures there are findings, not skipped.
- Nine nodes plus later platform components may exceed 16 GB -> memory is measured here (SC-001); the answer feeds spec 010 and 013.
- A user has v13 clusters with the same names -> reported as mismatch with the exact `--force` command (US2.2).
- Port conflicts with other host software -> pre-flight names the port (US1.3).
