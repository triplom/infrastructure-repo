# Baseline analysis — push-based repository (as-is at `thesis-v14-pre-remediation`)

Commit analysed: `0133991` (main, 2026-03-24), identical to tag `thesis-v13-baseline`.
Method: manual read of workflows, scripts, manifests (spec-kit brownfield step 2). Every statement
below was verified against the files at that commit. "Audit" refers to the thesis v13 audit report
(sections in the umbrella issue "T12 Final audit").

## What exists
- 3 KIND cluster configs (`kind/clusters/{dev,qa,prod}-cluster-config.yaml`, 1 control-plane + 2
  workers), `kind/setup-kind.sh`, `kind/monitoring-stack.sh`, `kind/simple-monitoring.sh`
- 4 workflows: `deploy-apps`, `deploy-infrastructure`, `deploy-monitoring`, `promote-apps`
- Apps with Kustomize base/overlays (dev/qa/prod): `app1`, `app2`, `external-app1`, `external-app2`
  (Python apps with Dockerfile in `apps/<app>/`)
- Infrastructure: `cert-manager`, `ingress-nginx`, `monitoring` (kube-prometheus-stack values),
  `github-registry/*.sh`
- Pre-commit config (yamllint, gitleaks, terraform_fmt) — not installed as a git hook
- `Makefile` (`setup`, `deploy`, `clean`, `test`)

## Must not change (principle VIII)
Repository URL; cluster names `dev|qa|prod-cluster`; contexts `kind-<env>-cluster`; namespaces
`<app>-<env>`; app names `app1`, `app2`; Kustomize base/overlay layout.

## Findings (each is addressed by a spec)

| ID | Finding (evidence) | Principle | Addressed by |
|---|---|---|---|
| P-01 | Images pushed to **Docker Hub** (`deploy-apps.yaml` L34-35 `REGISTRY: docker.io`, `IMAGE_PREFIX: triplom`); thesis and A.4 say GHCR | I, II | 002 |
| P-02 | **Tag mismatch**: build tags `sha-$(git rev-parse --short HEAD)` (L59) but deploy sets `SHA_TAG: sha-${{ github.sha }}` (L120, 40 chars) -> tag does not exist in registry | I | 002, 004 |
| P-03 | All 4 workflows use `runs-on: ubuntu-latest` for jobs that run `kubectl` against KIND APIs on `127.0.0.1:6443-6445`; a hosted runner cannot reach them | IV | 003 |
| P-04 | **"simulation mode" `exit 0`** when `KUBECONFIG` is empty: `deploy-apps` L109-111, `deploy-infrastructure` L86-89, `deploy-monitoring` L79-81, `promote-apps` L115-117 — the job is green without deploying anything | IV | 003, 004 |
| P-05 | `\|\| true` after rollout/wait/helm: `deploy-apps` L149,158,159; `deploy-infrastructure` L124,130-132; `deploy-monitoring` L122,133,142,147,148; `promote-apps` L142,157 | IV | 004, 005, 006 |
| P-06 | A single `KUBECONFIG` secret for three clusters; `setup-kind.sh` produces one kubeconfig per cluster | V | 003 |
| P-07 | `deploy-apps` has `permissions: contents: read` and never commits the new tag: Git is not the source of truth for what was applied | III | 004 |
| P-08 | No Kubernetes/kind/node image pin in `kind/clusters/*` or `setup-kind.sh`; Helm and chart versions not pinned in `deploy.sh` scripts | I | 001, 005, 006 |
| P-09 | cert-manager / ingress-nginx are installed out-of-band by `deploy.sh` (Helm); there is **no** Flux `HelmRelease` (thesis C.3.3 shows one) and no app Ingress manifests per the thesis text | I, VI | 005 |
| P-10 | Host port plan differs from thesis C.1 (dev 30000-30002/8080/8443, qa 31000-31002/9080/9443, prod 32000-32002/10080/10443; API 6443/6444/6445) | VI | 001 |
| P-11 | `Makefile test` swallows failures (`\|\| echo "No tests found"`); no automated tests for apps or manifests | VI | all |
| P-12 | App set is `app1,app2,external-app1,external-app2`; thesis names `k8s-web-app-php` (dual-container PHP) | II | 002 |
| P-13 | No timing/metric instrumentation of deployments (thesis Appendix D metrics are not produced by any component in this repo) | VII | 007 |
| P-14 | `actions-runner/` (runner credentials) and `.env` live inside the working tree; ignored today, one `git add -f` from leaking | V | 003 |

## Verification baseline (to be re-run as the first task of each spec)
- `kustomize build` for every overlay; `actionlint`; `shellcheck`; `yamllint` with the repo config
- Record results in the spec's `plan.md` ("Baseline results") before changing anything.
