# The platform (spec 006)

What every cluster needs before an application can be served, and how it is installed. The applications attach to it through the contract in [app-contract.md](app-contract.md);
the decision record is [decisions/006-gateway-api.md](decisions/006-gateway-api.md). The pull scenario installs the same charts, versions and values through ArgoCD (pull spec 008).

## What is installed

| Component | Version (pinned in `versions.env`) | Files | Namespace |
|---|---|---|---|
| Gateway API CRDs (standard channel) | `GATEWAY_CRDS_VERSION`, bundle SHA-256 | `scripts/platform/gateway-api-crds.sh` (spec 006a) | cluster |
| cert-manager | `CERT_MANAGER_CHART_VERSION` | `infrastructure/cert-manager/values.yaml` | `cert-manager` |
| Local certificate authority | - | `infrastructure/cert-manager/issuers/` | `cert-manager` (CA `Certificate`), cluster (`ClusterIssuer`s) |
| Traefik (the Gateway API controller) | `TRAEFIK_CHART_VERSION` | `infrastructure/traefik/values.yaml` | `traefik` |
| Gateway `gitops-gateway` and the HTTP-to-HTTPS redirect | - | `infrastructure/gateway/{base,overlays/<env>}` | `traefik` |

Nothing else: no ingress-nginx (retired in March 2026, finding P-26), no `Ingress` objects, no `HelmRelease`. [versions.md](versions.md) lists the pins.

## How it is installed

`scripts/cd/apply-platform.sh --env dev|qa|prod` from a clean checkout of a commit on `origin/main`, with the kubeconfig file of `kind-<env>-cluster` (loopback):

1. both charts are downloaded with `helm pull --repo` and **refused unless their SHA-256 is the pin** (nothing is installed if either differs; the pins are the digests the repositories publish);
2. the Gateway API CRDs (verified bundle, server-side apply, wait for `Established`);
3. cert-manager (`helm upgrade --install --atomic --wait`, then the rollout of its three Deployments);
4. the issuers: `selfsigned-bootstrap` signs the CA `Certificate` `gitops-local-ca`, and `ClusterIssuer` `gitops-local-ca` issues from it (all `Ready`);
5. Traefik (`helm upgrade --install --atomic --wait`, rollout, `GatewayClass` `traefik` `Accepted`);
6. the Gateway of the environment (`Programmed`, the redirect route `Accepted`) and the wildcard certificate `gitops-gateway-tls` (`Ready`).

Every step fails the job and stops the ones after it (exit 1); a refusal before any change is exit 2. A second run repeats the steps and changes nothing. Helm keeps its cache,
config and data in a private temporary directory (no `helm repo add`). The workflow is `.github/workflows/deploy-infrastructure.yaml`: a push to `main` that changes the platform
applies `dev`; `qa` and `prod` are applied by hand (`workflow_dispatch`), prod after the owner's approval of its Environment. The platform must exist before the applications
are applied (`apply-env.sh` fails at the server-side dry run, naming the kind, on a cluster without the Gateway API CRDs).

## What a client sees

| Environment | HTTPS | HTTP | Hostnames of the applications |
|---|---|---|---|
| dev | `https://<host>:8443/` | `http://<host>:8080/` answers 301 to HTTPS on 8443 | `<app>-dev.gitops.local` |
| qa | `https://<host>:9443/` | `:9080`, 301 to 9443 | `<app>-qa.gitops.local` |
| prod | `https://<host>:10443/` | `:10080`, 301 to 10443 | `<app>.gitops.local` |

The names are not in DNS: a client resolves them to `127.0.0.1` (`curl --resolve app1-dev.gitops.local:8443:127.0.0.1 --cacert ca.crt https://app1-dev.gitops.local:8443/`).
The certificate is signed by the cluster's own CA; its certificate is the `ca.crt` of Secret `gitops-gateway-tls` in namespace `traefik`. Each cluster has its own CA (nothing is shared; a
re-created cluster has a new one). A request for another host name gets `404`.

## Production option

Let's Encrypt needs a public DNS name that points at the cluster; a KIND cluster on loopback has none. `infrastructure/cert-manager/examples/letsencrypt-production.yaml` shows the
`ClusterIssuer` (HTTP-01 through the Gateway API) and is applied by nothing.

## Limits (stated in Chapter 6)
- **One implementation.** Traefik is one conformant Gateway API implementation; the applications do not depend on it (they name the Gateway and a listener).
- **`hostPort` on one node.** The controller binds the ports of the control-plane node, so one replica per cluster: the replicas of v13 (qa 2, prod 3) are not representable on KIND.
- **Kubernetes 1.32.2 only**, standard channel of the Gateway API only.
- **Local trust.** The CA is generated in the cluster; no client trusts it unless told to (`--cacert`).
- **The monitoring stack** and its `ServiceMonitor`s are spec 007: Traefik exposes metrics, nothing scrapes them yet.
