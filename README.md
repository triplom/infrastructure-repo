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
│       ├── deploy-infrastructure.yaml   # Provision cert-manager + ingress-nginx
│       ├── deploy-monitoring.yaml       # Prometheus + Grafana + Alertmanager
│       ├── build-images.yaml            # Shared image workflow: build, smoke-test, publish to GHCR (spec 003)
│       ├── deploy-apps.yaml             # Calls build-images, then kubectl apply
│       └── promote-apps.yaml            # Promote image tag dev → qa → prod
├── src/                                 # Application sources and Dockerfiles: app1, app2, php-web-app/{fpm,nginx} (spec 003)
├── apps/
│   ├── app1/                            # Manifests of app1 (base + dev/qa/prod overlays)
│   ├── app2/                            # Manifests of app2 (base + dev/qa/prod overlays)
│   ├── external-app1/                   # External app (base + dev/qa/prod overlays)
│   └── external-app2/                   # External app (base + dev/qa/prod overlays)
├── infrastructure/
│   ├── cert-manager/                    # cert-manager (base + overlays)
│   ├── ingress-nginx/                   # NGINX Ingress Controller (base + overlays)
│   ├── monitoring/                      # kube-prometheus-stack (base + overlays)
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

Image publishing uses only the built-in `GITHUB_TOKEN` (no Docker Hub, no PAT). For cluster access, set a `KUBECONFIG` secret (base64-encoded kubeconfig). Without `KUBECONFIG` the workflows run in simulation mode and skip `kubectl` steps.

### 1. Deploy Infrastructure (`deploy-infrastructure.yaml`)

Validates Kustomize manifests and applies cert-manager and ingress-nginx directly to the target cluster.

**Triggers:** push to `main` affecting `kind/**` or `infrastructure/cert-manager/**` or `infrastructure/ingress-nginx/**`; manual dispatch.

```
validate → deploy cert-manager → deploy ingress-nginx → verify cluster state
```

### 2. Deploy Monitoring (`deploy-monitoring.yaml`)

Installs the `kube-prometheus-stack` (Prometheus + Grafana + Alertmanager) via Helm or Kustomize.

**Triggers:** push to `main` affecting `infrastructure/monitoring/**`; manual dispatch.

```
validate → create monitoring namespace → helm upgrade --install kube-prometheus-stack
```

### 3. Deploy Apps (`deploy-apps.yaml`)

Calls `build-images.yaml` (images are built from `src/`, tested and published to GHCR with content-addressed tags), then applies the Kustomize overlay for the target environment directly to the cluster.

**Triggers:** push to `main` affecting `apps/**`, `src/**` or `scripts/images/**`; pull requests (manifests); manual dispatch.

```
build (matrix: app1, app2) → deploy to cluster (kubectl apply -k overlays/<env>)
```

### 4. Promote Apps (`promote-apps.yaml`)

Updates the image tag in the target environment's `kustomization.yaml`, commits the change, then applies it directly to the target cluster.

**Triggers:** manual dispatch (choose source/target env and image tag); auto-triggered after `deploy-apps` succeeds.

```
resolve tag → update kustomization → commit → kubectl apply to target cluster
```

---

## Local Setup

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
kustomize build infrastructure/cert-manager/base | kubectl apply -f -
kustomize build infrastructure/ingress-nginx/overlays/dev | kubectl apply -f -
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
dev cluster ──(promote-apps)──▶ qa cluster ──(promote-apps)──▶ prod cluster
```

Each promotion step:
1. Updates `newTag` in the target overlay's `kustomization.yaml`
2. Commits the change to Git
3. Runs `kubectl apply` against the target cluster directly

---

## Secrets Required

| Secret | Value | Used by |
|---|---|---|
| `KUBECONFIG` | base64-encoded kubeconfig | All deploy workflows |
| `PAT` | GitHub PAT (for cross-repo commits) | `promote-apps.yaml` |

Generate the kubeconfig secret:
```bash
cat ~/.kube/config | base64 -w0 | gh secret set KUBECONFIG --repo triplom/infrastructure-repo
```

---

## Comparison with Pull-Based GitOps

| Aspect | Push-Based (this repo) | Pull-Based ([infrastructure-repo-argocd](https://github.com/triplom/infrastructure-repo-argocd)) |
|---|---|---|
| Who applies manifests | CI pipeline (`kubectl apply`) | ArgoCD operator (pull from Git) |
| Cluster credentials in CI | Required (`KUBECONFIG` secret) | Not required after bootstrap |
| Drift correction | None — manual re-run needed | Automatic (ArgoCD self-heals) |
| Deployment trigger | Pipeline run | Git commit detected by ArgoCD |
| Promotion mechanism | CI applies to next cluster | CI commits to Git; ArgoCD syncs |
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

`external-app1` and `external-app2` are not part of the standard app set and are not built by the pipeline.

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
