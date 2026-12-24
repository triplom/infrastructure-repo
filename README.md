# infrastructure-repo — Push-Based GitOps (CI/CD)

> **MSc Thesis companion repository** · *GitOps Efficiency with ArgoCD Automation*
> Marcel Marques Martins · ISCTE – Instituto Universitário de Lisboa · December 2024

This repository implements the **push-based continuous delivery** scenario used as the control group in the thesis evaluation (Chapters 5 & 6). The CI/CD pipeline builds container images and applies Kubernetes manifests directly to the target cluster — no GitOps operator is involved. Compare with [`infrastructure-repo-argocd`](https://github.com/triplom/infrastructure-repo-argocd) for the pull-based GitOps approach.

![Push-Based CI/CD Flow](KIND_CICD_flow.png)

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     Push-Based CD Flow                       │
│                                                             │
│  Git push → GitHub Actions CI → Build image → Push to Hub  │
│                    ↓                                        │
│         kubectl apply → Kubernetes cluster                  │
│                                                             │
│  Pipeline owns cluster state. No reconciliation loop.       │
└─────────────────────────────────────────────────────────────┘
```

**Key characteristics vs pull-based GitOps:**
- The CI pipeline directly applies manifests (`kubectl apply`) on every run
- No operator watches the cluster — drift is not automatically corrected
- Credentials (kubeconfig) must be available in CI secrets
- Environment promotion is explicit: each step pushes to the next cluster

---

## Repository Structure

```
infrastructure-repo/
├── .github/
│   └── workflows/
│       ├── deploy-infrastructure.yaml   # The platform on the runner: Gateway API CRDs, cert-manager, local CA, Traefik, Gateway (spec 006)
│       ├── deploy-monitoring.yaml       # The monitoring on the runner: kube-prometheus-stack, metrics-server, rules, dashboards (spec 007)
│       ├── build-images.yaml            # Shared image workflow: build, smoke-test, publish to GHCR (spec 003)
│       ├── deploy-apps.yaml             # Build → commit the dev tags → apply to dev from that commit (spec 005)
│       ├── promote-apps.yaml            # Approve (Environment) → commit the promotion → apply to the target (spec 005)
│       └── cd-checks.yaml               # Static checks, stub test and acceptance test of the push CD
├── src/                                 # Application sources and Dockerfiles: app1, app2, php-web-app/{fpm,nginx} (spec 003)
├── apps/
│   ├── app1/                            # Manifests of app1 (base + dev/qa/prod overlays)
│   ├── app2/                            # Manifests of app2 (base + dev/qa/prod overlays)
├── infrastructure/
│   ├── cert-manager/                    # cert-manager values and the local CA issuers (spec 006)
│   ├── traefik/                         # Traefik values: the Gateway API controller (spec 006)
│   ├── gateway/                         # The Gateway of a cluster (base + dev/qa/prod overlays; spec 006)
│   ├── monitoring/                      # kube-prometheus-stack values, rules, dashboards, Grafana route (spec 007)
│   └── github-registry/                 # Container registry helpers
├── kind/
│   ├── clusters/                        # KIND cluster config files (dev/qa/prod)
│   ├── setup-kind.sh                    # Provision local KIND clusters (pinned, idempotent)
│   ├── teardown-kind.sh                 # Delete them again
│   ├── lib/common.sh                    # Shared helpers
│   ├── tests/                           # static checks and lifecycle test
│   └── monitoring-stack.sh              # Install monitoring on a cluster
├── templates/
│   └── simple-app/                      # Reusable Kustomize app template
├── docs/
│   └── CONTRIBUTING.md
├── Makefile                             # Common tasks shortcut
└── .pre-commit-config.yaml
```

---

## CI/CD Workflows

Image publishing and the tag and promotion commits use only the built-in `GITHUB_TOKEN` (no Docker Hub, no PAT). The workflows that reach a cluster run on the self-hosted runner with a kubeconfig *file* of the environment (`docs/runner.md`); there is no `KUBECONFIG` secret and no simulation mode in `deploy-apps` and `promote-apps` (spec 005). The infrastructure and monitoring workflows below are still the legacy ones and are replaced by specs 006 and 007.

### 1. Deploy Infrastructure (`deploy-infrastructure.yaml`, spec 006)

Installs the **platform** of an environment on the self-hosted runner: the Gateway API CRDs, cert-manager, a local certificate authority, Traefik (the Gateway API controller) and the Gateway
with its wildcard certificate. Both charts are refused unless their SHA-256 is the pinned one. See [docs/platform.md](docs/platform.md).

**Triggers:** push to `main` affecting the platform files (applies `dev`); manual dispatch for `dev`, `qa` or `prod` (prod waits for the approval of its Environment). No `pull_request` trigger.

```
pin check of both charts → CRDs → cert-manager → local CA → Traefik → Gateway → certificate Ready   (scripts/cd/apply-platform.sh)
```

### 2. Deploy Monitoring (`deploy-monitoring.yaml`, spec 007)

Installs the **monitoring** of an environment on the self-hosted runner, after the platform: kube-prometheus-stack (Prometheus, Grafana, kube-state-metrics), metrics-server, the application rules, the dashboards
(JSON files in Git) and the Grafana route. Both charts are refused unless their SHA-256 is the pinned one; the Grafana password is generated into a Secret and never leaves the cluster. See [docs/monitoring.md](docs/monitoring.md).

**Triggers:** push to `main` affecting the monitoring files (applies `dev`); manual dispatch for `dev`, `qa` or `prod` (prod waits for the approval of its Environment). No `pull_request` trigger.

```
pin check of both charts → Grafana Secret → kube-prometheus-stack → metrics-server → rules, dashboards, route → readiness   (scripts/cd/apply-monitoring.sh)
```

### 3. Deploy Apps (`deploy-apps.yaml`, spec 005)

Builds the images (shared `build-images.yaml`, hosted), **commits the new tags to the dev overlays on `main`** (hosted, `contents: write`), then **applies the dev overlays of that commit** on the self-hosted runner in the Environment `dev` and waits for the rollouts; the running image digests must be the built ones. Git is the source of truth: the tag is committed and published before anything is applied.

**Triggers:** push to `main` affecting `src/**`, `scripts/images/**` or the workflows; manual dispatch. No `pull_request` trigger (a self-hosted job must never run for a pull request).

```
build (hosted) → commit dev tags to main (hosted) → apply-env.sh --env dev (self-hosted, Environment dev) → rollout status, digest check
```

### 4. Promote Apps (`promote-apps.yaml`, spec 005)

After the **Environment gate** (qa from `main`; prod needs the owner), one job copies the image tags of the source overlays to the target overlays (`scripts/promote/promote.py`, shared with the pull repository), **commits** exactly the target overlays to `main`, **pushes**, and **applies the overlays of that commit** to the target cluster. If the apply fails after the push, Git is ahead of the cluster and the job is red; re-running it converges.

**Triggers:** manual dispatch only (source `dev` or `qa`, target `qa` or `prod`, applications). Nothing promotes automatically.

```
Environment gate → promote.py → commit → push to origin/main → apply-env.sh from that commit → rollout status
```

What push CD guarantees, and what it does not (no reconciliation, no pruning): [docs/cd.md](docs/cd.md).

---

## Local Setup

The environment as the CD builds it (and as the experiment measures it) is described in [docs/bootstrap.md](docs/bootstrap.md). The steps below apply manifests by hand, for development only.

### Prerequisites

```bash
# Docker must already be installed. The pinned kind, kubectl and kustomize go into .tools/bin (no sudo):
scripts/ci/install-tools.sh smoke
```

### Provision KIND clusters

```bash
# Create dev, qa, prod clusters (idempotent; versions come from versions.env)
./kind/setup-kind.sh

# Or a single environment
./kind/setup-kind.sh dev

# Check only / force re-create one cluster / delete everything
./kind/setup-kind.sh --verify
./kind/setup-kind.sh --force prod
./kind/teardown-kind.sh
```

Each cluster gets its own kubeconfig in `.kube/` (gitignored); `~/.kube/config` is never touched. Topology, ports and
safety rules: [docs/kind-clusters.md](docs/kind-clusters.md); pinned versions: [docs/versions.md](docs/versions.md).

### Deploy infrastructure

```bash
# All in one
make setup

# Or step by step
export KUBECONFIG="$PWD/.kube/dev-cluster.kubeconfig"   # this shell only
scripts/cd/apply-platform.sh --env dev --kubeconfig .kube/dev-cluster.kubeconfig   # the platform (docs/platform.md)
```

### Deploy monitoring

```bash
make setup-monitoring
# or
./kind/monitoring-stack.sh dev
```

### Deploy applications

```bash
make deploy
# or
kubectl apply -k apps/app1/overlays/dev
kubectl apply -k apps/app2/overlays/dev
```

### Makefile reference

| Command | Description |
|---|---|
| `make setup` | Create all KIND clusters |
| `make setup-monitoring` | Install monitoring stack on dev |
| `make deploy` | Apply app1 + app2 to dev cluster |
| `make test` | Run application tests |
| `make clean` | Delete all KIND clusters |

---

## Multi-Environment Strategy

Three environments are supported: **dev**, **qa**, **prod**. Each has:
- A dedicated KIND cluster (`kind-dev-cluster`, `kind-qa-cluster`, `kind-prod-cluster`)
- Kustomize overlays under `apps/<app>/overlays/<env>/`
- Infrastructure overlays under `infrastructure/<component>/overlays/<env>/`

**Promotion flow (push-based):**

```
dev cluster ──(promote-apps)──▶ qa cluster ──(promote-apps, owner approves)──▶ prod cluster
```

Each promotion step: the Environment of the target approves; `promote.py` copies the tags of the source overlays to the target overlays; the change is committed and pushed to `main`; the pipeline applies that commit to the target cluster; the rollouts must finish.

---

## Credentials

No cluster credential is stored in GitHub. The kubeconfigs of the throw-away KIND clusters are files readable only by the dedicated user of the self-hosted runner (`/srv/gh-runner/kubeconfig`, published by the owner after each cluster creation: `docs/runner.md`); GitHub Environments carry the approval gate and the branch policy. The pipelines use only the built-in `GITHUB_TOKEN` (images, tag and promotion commits). Never put `~/.kube/config` into a secret.

## Comparison with Pull-Based GitOps

| Aspect | Push-Based (this repo) | Pull-Based ([infrastructure-repo-argocd](https://github.com/triplom/infrastructure-repo-argocd)) |
|---|---|---|
| Who applies manifests | CI pipeline (`kubectl apply`) | ArgoCD operator (pull from Git) |
| Cluster credentials in CI | A kubeconfig *file* on the self-hosted runner, loopback clusters only (no stored secret) | Not required after bootstrap |
| Drift correction | None — manual re-run needed | Automatic (ArgoCD self-heals) |
| Deployment trigger | Pipeline run | Git commit detected by ArgoCD |
| Promotion mechanism | An Environment-approved job commits to `main` and applies to the next cluster | A pull request changes the overlay; ArgoCD syncs after the merge |
| Audit trail | GitHub Actions logs | Git history + ArgoCD UI |
| Setup complexity | Low (no operator) | Higher (ArgoCD bootstrap) |

See Chapter 6 of the thesis for quantitative evaluation metrics.

---

## Container Images

Images are published to GHCR under `ghcr.io/triplom/` (public, no pull secret) with content-addressed tags `sha-<7 hex>`; see [docs/images.md](docs/images.md):

| Application | Image | Source |
|---|---|---|
| app1 | `ghcr.io/triplom/app1:sha-<7 hex>` | `src/app1` |
| app2 | `ghcr.io/triplom/app2:sha-<7 hex>` | `src/app2` |
| PHP app (two containers) | `ghcr.io/triplom/php-web-app-fpm:sha-<7 hex>`, `ghcr.io/triplom/php-web-app-nginx:sha-<7 hex>` | `src/php-web-app/{fpm,nginx}` |

---

## Monitoring Stack

The monitoring stack deploys `kube-prometheus-stack` into the `monitoring` namespace:

- **Prometheus** — metrics collection and alerting
- **Grafana** — dashboards (default credentials: `admin/admin`)
- **Alertmanager** — alert routing

Access Grafana locally:
```bash
kubectl port-forward svc/kube-prometheus-stack-grafana -n monitoring 3000:80
# open http://localhost:3000
```

---

## Related Repositories

| Repository | Purpose |
|---|---|
| [`infrastructure-repo`](https://github.com/triplom/infrastructure-repo) | This repo — push-based CD |
| [`infrastructure-repo-argocd`](https://github.com/triplom/infrastructure-repo-argocd) | Pull-based GitOps with ArgoCD |

---

## License

MIT — see [LICENSE](LICENSE).
