# Implementation Plan: CI quality gates (push repo)

**Branch**: `001-ci-quality-gates` | **Date**: 2026-12-07 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-ci-quality-gates/spec.md`

## Summary
Add the mandatory gates of constitution principle VI as one hermetic, pinned toolchain with a ratchet over the
known legacy defects. A Python (stdlib only) runner orchestrates eight gates; a Bash installer downloads
SHA-256-verified tools into `.tools/`; a GitHub workflow runs the gates and a KIND smoke test; a self-test proves each
gate can fail. The same files go into `infrastructure-repo-argocd` (parity, FR-013).

## Technical Context

**Language/Version**: Python 3 (stdlib only; 3.12 on the host, available on `ubuntu-latest`) for the runner; Bash for installer and smoke script
**Primary Dependencies** (pinned in `versions.env`, linux-amd64): shellcheck v0.12.0, actionlint v1.7.12, yamllint 1.38.0 (venv), gitleaks v8.30.1, kustomize v5.8.3, kubeconform v0.8.0, helm v3.22.2 (Helm 4 deliberately not used), kubectl v1.32.13, kind v0.27.0 (initial, owned by spec 002)
**Storage**: files only (`.quality-gates/known-failures.txt`, JSON report under `.tools/report/`)
**Testing**: `quality_gates.py --self-test` (fixtures under `scripts/ci/tests/fixtures/`, secret fixture generated at run time); smoke test on KIND
**Target Platform**: Linux x86-64 (GitHub `ubuntu-latest`, WSL2 host)
**Project Type**: infrastructure repository (CI tooling, no application code)
**Performance Goals**: full gate run + install < 10 min on a hosted runner (SC-004)
**Constraints**: no `sudo`; no writes outside the repository; no secrets needed; no global tool use; IX-compliant kubeconfig handling
**Scale/Scope**: ~81 YAML files, 12 shell scripts (excluding `.specify/`), 4 workflows, 28 kustomizations, 0 Helm charts

## Constitution Check

| Principle | How this plan complies |
|---|---|
| I Reproducibility by pinning | all tools pinned with SHA-256 in `versions.env`; Actions pinned to major versions; `constitution-lint` enforces the rule for repo content |
| II Scenario parity | identical runner/installer/workflow/`versions.env` layout in both repos (FR-013), checked by spec 013 |
| III Git is the source of truth | n/a (tooling only) |
| IV Fail loudly | missing tool, missing schema or empty enumeration never skip silently; `make test` no longer masks failures |
| V Least privilege | workflow `permissions: contents: read`; no secrets; installer without sudo |
| VI Verifiable gates | this spec; acceptance checks written first (self-test fixtures precede the runner) |
| VII Measurement integrity | n/a; baseline results recorded below with the exact commands |
| VIII Brownfield safety | no functional file changes except `Makefile test`; baseline recorded before the ratchet |
| IX (proposal #11) Local-only blast radius | smoke test uses an isolated kubeconfig and a loopback guard; no `use-context` anywhere |

No violations; no complexity exceptions beyond D1 (Python runner).

## Gate definitions

| Gate | Targets (enumerated from `git ls-files`) | Command (per target) | Notes |
|---|---|---|---|
| `shellcheck` | `*.sh` and files with a bash shebang | `shellcheck --severity=warning <file>` | excludes `.specify/` |
| `actionlint` | `.github/workflows/*.y*ml` | `actionlint <file>` (uses pinned shellcheck) | |
| `yamllint` | `*.y*ml` | `yamllint -c .yamllint.yaml <file>` | excludes Helm `templates/`, `.specify/`, `.opencode/`, fixtures |
| `gitleaks` | whole repository (history + worktree) | `gitleaks git` and `gitleaks dir`, `.gitleaks.toml`, `.gitleaksignore` | one target `repo`; baseline via fingerprints |
| `kustomize` | every directory with a `kustomization.yaml` | `kustomize build <dir>` | rendered output kept for kubeconform |
| `kubeconform` | rendered kustomize + Helm output | `kubeconform -strict -kubernetes-version <v> -schema-location default -schema-location <CRD catalog @ pinned commit>` | missing schema = failure |
| `helm` | every `Chart.yaml` directory | `helm lint <dir>`; `helm template <dir>` | 0 charts here |
| `constitution-lint` | workflows, `*.sh`, `Makefile`, manifests, values | regex rules, unit = (file, rule) | rules in FR-007 |
| `kind-smoke` (separate script) | every kustomization directory under `apps/` and `templates/` | `kustomize build` then `kubectl apply --server-side --dry-run=server` on a throwaway KIND cluster | results go through the same ratchet (`--ratchet-file`) |

Exclusions live in one place (`scripts/ci/quality_gates.py`, `EXCLUDES`, documented in `docs/ci-gates.md`):
`.specify/`, `.opencode/`, `.tools/`, `actions-runner/`, `scripts/ci/tests/fixtures/`, `specs/` (documents).

## Ratchet
`.quality-gates/known-failures.txt`, tab-separated: `gate  target  rule  finding  note`. Rule is `-` for gates
without sub-rules. Result per unit: pass / known (fail + listed) / FAIL (fail + unlisted) / STALE (pass + listed,
fails the run). `--update-baseline` rewrites the file from current failures (used once now; reviewed by hand).

## Project Structure

### Documentation
```text
specs/001-ci-quality-gates/{spec.md, plan.md, tasks.md, checklists/requirements.md}
docs/ci-gates.md
```

### Source Code
```text
versions.env                              # pinned versions + sha256 + CRD catalog commit
.yamllint.yaml  .gitleaks.toml  .gitleaksignore
.quality-gates/known-failures.txt
scripts/ci/install-tools.sh               # verified download into .tools/
scripts/ci/quality_gates.py               # runner (+ --self-test, --update-baseline, --report)
scripts/ci/kind-smoke.sh                  # throwaway cluster, isolated kubeconfig
scripts/ci/tests/fixtures/{good,bad}/...  # self-test inputs
.github/workflows/quality-gates.yaml
Makefile                                  # test/gates targets
.gitignore                                # + .tools/
```

**Structure Decision**: tooling lives under `scripts/ci/` and config at the repository root so that the counterpart
repository can copy the files unchanged.

## Design decisions
- **D1 Python runner**: ratchet, JSON report and the self-test are simpler and more reliable in Python stdlib than in
  Bash; it adds no dependency (python3 is on runners and on the host). Bash remains for installer and smoke.
- **D2 Hermetic tools**: `.tools/` (gitignored) + venv for yamllint; the runner prepends `.tools/bin` to `PATH` and
  refuses to fall back to global tools (version check against `versions.env`).
- **D3 Helm 3.x**: charts target Helm 3 (`helm-v3.22.2`); Helm 4 changes are out of scope.
- **D4 kubeconform schemas**: default Kubernetes schemas for the pinned minor plus the datreeio CRDs catalog pinned to
  a commit (so ArgoCD, cert-manager and Prometheus CRDs validate); a missing schema fails the gate.
- **D5 gitleaks**: history and worktree are both scanned because the repository is public; findings in history that
  cannot be rewritten are recorded as fingerprints in `.gitleaksignore` with a finding note.
- **D6 Smoke scope**: every kustomization directory under `apps/` and `templates/` (bases and overlays; core kinds only);
  CRD-based infrastructure overlays are covered by kubeconform. Namespaces are created in the throwaway cluster before the server-side dry run.
- **D7 No fork secrets**: gates need no secrets, so pull requests from forks run the same checks.
- **D8 kubeconform and CRDs**: objects of kind `CustomResourceDefinition` are skipped (no schema is published; the API server
  validates them). Other CRD-backed kinds are validated through the pinned catalog.
- **D9 Smoke and CRDs**: a bare KIND cluster has no CRDs, so "no matches for kind" rejections are not failures of the
  manifest; they are skipped (and covered by kubeconform) while every other rejection in the same file still fails the target.

## Baseline results
Run on branch `001-ci-quality-gates` (base `main` @ `3cef064`), 2026-12-07, host WSL2, tools from `versions.env`:
`python3 scripts/ci/quality_gates.py --no-ratchet` (raw) and `scripts/ci/kind-smoke.sh --no-ratchet`.

| Gate | Targets | Failing (raw) | Finding(s) | Notes |
|---|---:|---:|---|---|
| shellcheck | 9 | 2 | P-18 | SC2337 in `kind/setup-kind.sh`, `setup-registry.sh` |
| actionlint | 5 | 2 | P-19 | SC2086 info in `deploy-apps.yaml`, `promote-apps.yaml` |
| yamllint | 83 | 45 | P-17 | formatting, mostly missing final newline |
| gitleaks | 1 (history + worktree) | history: 9 findings (all refs) | P-15 | worktree of tracked files clean; the 9 history findings are fingerprinted in `.gitleaksignore` |
| kustomize | 29 | 12 | P-16 | all `apps/*/overlays/*` fail (`behavior: merge` without base ConfigMap) |
| kubeconform | 17 | 0 | - | CRDs (cert-manager, Prometheus) validate through the pinned catalog |
| helm | 0 | 0 | - | no charts in this repository |
| constitution-lint | 93 files x 6 rules | 31 | P-04 (4), P-05 (7), P-08 (12), P-20 (8) | |
| kind-smoke | 17 | 12 | P-16 | the 12 overlays; 4 bases + `templates/simple-app` pass on a real API server |

Known-failure baseline: 104 entries, every entry with a finding ID. The ratchet was exercised by hand: fixing a listed
defect -> run fails (FIXED); adding a new defect -> run fails (FAIL); both revert to OK.

**Security note (P-15):** gitleaks found a classic GitHub token and eight KIND kubeconfig private-key occurrences (4 commits, `main` and the `update-app-image` branch) in the
public git history. The local clone has `refs/replace/*` entries (local masking of those commits, never pushed), which hid 4 of them locally; the gate now scans with `GIT_NO_REPLACE_OBJECTS=1` so it sees what the public remote has. The token is no longer in the tree (removed the same day it was added). It must be revoked if it
still exists; history rewriting is an owner decision because it would invalidate commit SHAs cited by tags and the thesis.

## Risks
- Tool or schema-catalog outage -> install/gate failure (mitigation: pinned versions, retry in workflow, cache of `.tools`).
- kubeconform catalog drift -> pinned commit.
- The first gitleaks history scan may report historical findings -> triaged in T013, never ignored blindly.
- shellcheck v0.12.0 is very recent; if it misbehaves on hosted runners the pin can move to v0.11.0 (needs new SHA).
