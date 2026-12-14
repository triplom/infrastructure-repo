# Baseline analysis — push-based repository (as-is at `thesis-v14-pre-remediation`)

Commit analysed: `86db1b4` (main, 2026-03-24), identical to tag `thesis-v13-baseline`.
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
| P-01 | Images pushed to **Docker Hub** (`deploy-apps.yaml` L34-35 `REGISTRY: docker.io`, `IMAGE_PREFIX: triplom`); thesis and A.4 say GHCR | I, II | 003 |
| P-02 | **Tag mismatch**: build tags `sha-$(git rev-parse --short HEAD)` (L59) but deploy sets `SHA_TAG: sha-${{ github.sha }}` (L120, 40 chars) -> tag does not exist in registry | I | 003, 005 |
| P-03 | All 4 workflows use `runs-on: ubuntu-latest` for jobs that run `kubectl` against KIND APIs on `127.0.0.1:6443-6445`; a hosted runner cannot reach them | IV | 004 |
| P-04 | **"simulation mode" `exit 0`** when `KUBECONFIG` is empty: `deploy-apps` L109-111, `deploy-infrastructure` L86-89, `deploy-monitoring` L79-81, `promote-apps` L115-117 — the job is green without deploying anything | IV | 004, 005 |
| P-05 | `\|\| true` after rollout/wait/helm: `deploy-apps` L149,158,159; `deploy-infrastructure` L124,130-132; `deploy-monitoring` L122,133,142,147,148; `promote-apps` L142,157 | IV | 005, 006, 007 |
| P-06 | A single `KUBECONFIG` secret for three clusters; `setup-kind.sh` produces one kubeconfig per cluster | V | 004 |
| P-07 | `deploy-apps` has `permissions: contents: read` and never commits the new tag: Git is not the source of truth for what was applied | III | 005 |
| P-08 | No Kubernetes/kind/node image pin in `kind/clusters/*` or `setup-kind.sh`; Helm and chart versions not pinned in `deploy.sh` scripts | I | 002, 006, 007 |
| P-09 | cert-manager / ingress-nginx are installed out-of-band by `deploy.sh` (Helm); there is **no** Flux `HelmRelease` (thesis C.3.3 shows one) and no app Ingress manifests per the thesis text | I, VI | 006 |
| P-10 | Host port plan differs from thesis C.1 (dev 30000-30002/8080/8443, qa 31000-31002/9080/9443, prod 32000-32002/10080/10443; API 6443/6444/6445) | VI | 002 |
| P-11 | `Makefile test` swallows failures (`\|\| echo "No tests found"`); no automated tests for apps or manifests | VI | 001 (gates), all specs |
| P-12 | App set is `app1,app2,external-app1,external-app2`; thesis names `k8s-web-app-php` (dual-container PHP) | II | 003 |
| P-13 | No timing/metric instrumentation of deployments (thesis Appendix D metrics are not produced by any component in this repo) | VII | 008 |
| P-14 | `actions-runner/` (runner credentials) and `.env` live inside the working tree; ignored today, one `git add -f` from leaking | V | 004 |

_Findings P-15 to P-20 were added by spec 001 (first run of the quality gates on 2026-12-07)._

| ID | Finding | Principle | Addressed by |
|---|---|---|---|
| P-15 | **Secrets in public git history** (remediated 2026-12-08, see `docs/security/history-rewrite-2026-12-08.md`): a classic GitHub token in `infrastructure/github-registry/github-setup.sh` (2025-06-09, removed the same day) and KIND kubeconfig client private keys in `dev/qa/prod-cluster-kubeconfig` (8 occurrences, 2025-04-23, on `main` and the `update-app-image` branch). The history was rewritten and the branch deleted; the old commits stay reachable by SHA through `refs/pull/*` until GitHub Support purges them, so the credentials count as compromised and the owner must revoke them | V | history rewrite (done), owner action (revoke), issue #12, spec 004 |
| P-16 | **All 12 application overlays fail `kustomize build`** (kustomize 5.8.3 and the one embedded in kubectl 1.31): `configMapGenerator` with `behavior: merge` for `<app>-config`, which the base does not define. The push CD cannot render them; `simulation mode` / `|| true` hide it | III, VI | 003, 005 |
| P-17 | 45 YAML files fail yamllint (mostly no newline at end of file) | VI | opportunistic, ratchet (spec 001) |
| P-18 | shellcheck SC2337 in `kind/setup-kind.sh` and `infrastructure/github-registry/setup-registry.sh` | IV, VI | 002, 003 |
| P-19 | shellcheck SC2086 (info) in `run:` steps of `deploy-apps.yaml` and `promote-apps.yaml` | VI | 005 |
| P-20 | 8 files change the current kubectl context (`kubectl config use-context`): 4 workflows, `Makefile`, `kind/monitoring-stack.sh`, `kind/setup-kind.sh`, `kind/simple-monitoring.sh` | IX | 002, 005, 007 |
| P-21 | **`kind/setup-kind.sh` is unsafe and not reproducible**: installs Docker, kubectl, kind (v0.20.0, while 0.27.0 is in use) and Helm (`get-helm-3` from `main`) with `sudo` from unpinned sources; writes `<env>-cluster-kubeconfig` and base64 copies into the repository root (the root cause of P-15); `kind create cluster` without `--kubeconfig` rewrites `~/.kube/config`; `--wait` returns while workers are still `NotReady` (probe 2026-12-08); an existing cluster of the same name is skipped even if broken | I, V, IV, IX | 002 |
| P-22 | CI warning on every run (observed 2026-12-08): `actions/checkout@v4` and `actions/upload-artifact@v4` target Node.js 20, which GitHub is deprecating (forced to Node 24); the actions are pinned by major version only | I | 001 follow-up (bump when pinning actions) |
| P-23 | **The two repositories build different programs called `app1` and `app2`**: push = Flask under gunicorn on port 8000 with `ENV`, `/metrics` as JSON; pull = Flask development server on 8080 with a metrics server on 9090 and `ENVIRONMENT`; Dockerfiles, dependency pins (Flask/Werkzeug/gunicorn/requests versus Flask/Werkzeug/prometheus_client) and manifests (ports, probes) differ. "Same applications, images" (constitution II) does not hold | II | 003 |
| P-24 | The thesis' PHP app (`triplom/k8s-web-app-php`) is Sylius 1.7.0 RC on PHP ^7.3 (end of life) with MySQL and 151 Composer packages; its php-fpm and nginx images contain no application code (the source is mounted from a volume), so it cannot be deployed as an immutable image pair; neither scenario repository contains a PHP app source | II, I | 003 (stand-in, owner to confirm) |
| P-25 | Overlays of the standard apps have no `images:` entry (push: the deploy `sed -i s/newTag:.../` is a silent no-op) or placeholder and stale tags (`ghcr.io/triplom/app1:pipeline-test` as match key, `main-dcdaf90` in prod); base deployments use `:latest` (push) or `:pipeline-test` (pull) | I, III | 003 |
| P-26 | **ingress-nginx is retired** (observed 2026-12-14): the Kubernetes SIG Network and the Security Response Committee retired it in March 2026 (repository archived on 24 Mar 2026; last chart 4.15.1 = controller 1.15.1; no further releases or security fixes; a CVE published in Nov 2026 will not be fixed). The thesis v13 and both repositories use it (push: unpinned `deploy.sh`; pull: chart 4.15.1). The application `Ingress` objects name a ClusterIssuer `selfsigned-issuer` that is defined nowhere. **Owner decision (2026-12-14): the Kubernetes Gateway API**: the platform is a Gateway API controller (spec 006), the applications attach `HTTPRoute`s (spec 006a) | I, II, VI | 006a, 006 |

_Finding P-21 was added by spec 002 (2026-12-08); P-22 was observed in the first CI run of spec 002; P-23 to P-25 were added by spec 003 (2026-12-09)._

## Verification baseline (to be re-run as the first task of each spec)
- `kustomize build` for every overlay; `actionlint`; `shellcheck`; `yamllint` with the repo config
- Record results in the spec's `plan.md` ("Baseline results") before changing anything.

## Spec <-> issue map

| Issue | Title |
|---|---|
| #3 | 001 CI quality gates (actionlint, shellcheck, yamllint, kubeconform, kustomize, helm, gitleaks, KIND smoke) |
| #4 | 002 KIND cluster provisioning (pinned, idempotent, per-cluster kubeconfig) |
| #5 | 003 GHCR image pipeline (sha tags, single build workflow, pull secrets) |
| #6 | 004 Self-hosted runner and per-environment credentials |
| #7 | 005 Push CD workflows (commit-then-apply, fail loudly, promotion, external-app trigger) |
| #8 | 006 Platform components: Gateway API (Traefik) and cert-manager, pinned and declarative |
| #41 | 006a Gateway API routes for the applications and a pinned Gateway API CRD bundle |
| #9 | 007 Monitoring stack (kube-prometheus-stack pinned, credentials via Secret) |
| #10 | 008 Push instrumentation (timing events in the shared schema) |

Cross-cutting specs (experiments, validation, thesis tooling) and thesis-writing issues are in `triplom/infrastructure-repo-argocd`.
