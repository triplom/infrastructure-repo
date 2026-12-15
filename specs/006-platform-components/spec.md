# Feature Specification: Platform components for the push scenario (Gateway API controller, cert-manager, local CA), pinned and declarative

**Feature Branch**: `006-platform-components`

**Created**: 2026-12-14

**Status**: Implemented and merged (PR #43); the evidence is in `evidence/` (acceptance on three real clusters) and `evidence/real/` (the real workflow runs from `main`, evidence PR)

**Input**: Issue triplom/infrastructure-repo#8 (rewritten 2026-12-14); baseline findings P-05, P-08, P-09, **P-26**; owner decision of 2026-12-14: Gateway API instead of ingress-nginx; handover from #7 (the legacy `deploy-infrastructure.yaml` is rebuilt here).

**Milestone**: M1 Artefacts | **Depends on**: 002 (clusters), 005 (CD scripts, runner, Environments), 006a (merged: pinned CRD bundle, application routes) | **Counterpart**: pull spec 008 (the same components and values through ArgoCD)

## Facts that shape this spec (checked on 2026-12-14)
- `infrastructure/cert-manager` holds two Let's Encrypt `ClusterIssuer`s (ACME needs a public name: it cannot work on KIND) and a `deploy.sh` installing chart **v1.12.0** (end of life; Kubernetes 1.22 to 1.32 only as an LTS). `infrastructure/ingress-nginx` holds a `deploy.sh` with an unpinned chart and an empty kustomization. Neither is ever run by CI: `deploy-infrastructure.yaml` runs `kustomize build` of the empty base, then `kubectl apply` of it, on a hosted runner, in "simulation mode" when no kubeconfig secret exists, with `|| true` after the wait, and `kubectl config use-context` (P-04, P-05, P-20).
- ingress-nginx is retired (P-26). The owner chose the Gateway API (spec 006a: pinned CRD bundle, nine `HTTPRoute`s that name Gateway `gitops-gateway` in namespace `traefik`, listener `https`, hosts `*.gitops.local`).
- A **spike on a real KIND cluster** (2026-12-14, a temporary kubeconfig, the cluster removed) validated the design: Gateway API CRDs v1.6.3, cert-manager chart v1.20.5 (Gateway API support switched on in its configuration file), Traefik chart 42.4.3 with `hostPort` on the control-plane node; Gateway `Programmed`, wildcard `Certificate` `Ready`, HTTPS 200 for an application verified against the local CA through `127.0.0.1:8443`, HTTP 301 to HTTPS, unknown host 404.
- Things the spike showed that a design on paper would have missed: cert-manager must start **after** the CRDs; a bare `selfSigned` leaf has an empty issuer and curl cannot verify it (a CA chain is needed); the Traefik 42.x schema forbids `service.type` (it is `service.spec.type`) and rejects unknown keys; the chart digests in the repository index equal the digests of the downloaded `.tgz`.
- **The spike was wrong on one point, and the first real install showed it.** The documentation the author read (the newest release) names the switch `config.gatewayAPI.enabled`; cert-manager 1.20's v1alpha1 configuration knows only `enableGatewayAPI: true` and its controller crash-loops on the nested field (`strict decoding error: unknown field "gatewayAPI"`, the Helm `--atomic --wait` install fails after the timeout). In the spike the new pod crash-looped behind a running old one (a rolling update), so `helm upgrade --wait` and the logs of the old pod looked fine. Lessons: read the documentation of the PINNED version, and a test must look at the pod that is new, not at the Deployment.
- cert-manager 1.20 supports Kubernetes 1.32 to 1.35 (tested 1.32 to 1.35); 1.21 supports 1.33+. The pull repository pins 1.13.1 (end of life, Kubernetes 1.21 to 1.27). Traefik chart 42.4.3 = Traefik v3.7.20, needs Gateway API v1.6.3 (the bundle pinned by 006a).
- The KIND clusters of spec 002 map container ports 80 and 443 of the control-plane node to the host ports 8080/8443 (dev), 9080/9443 (qa), 10080/10443 (prod), loopback only. A controller bound with `hostPort` on that node is reachable from the host without touching the cluster configs; only one replica fits one node (the v13 replicas qa=2, prod=3 are not representable on KIND).
- The runner (spec 004) runs `[self-hosted, linux, kind]` jobs in Environments `dev`/`qa`/`prod` (prod needs the owner's approval) with kubeconfig files in `/srv/gh-runner/kubeconfig`.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One script installs the platform, in order, or fails loudly (Priority: P1)
As the maintainer I want `scripts/cd/apply-platform.sh` to install the Gateway API CRDs, cert-manager, the local CA, Traefik and the Gateway of one environment from a published commit, with pinned and verified charts, so that the platform is the same every time and a problem stops the job.

**Independent Test**: on throw-away KIND clusters `scripts/cd/apply-platform.sh --env dev` ends with the Gateway `Programmed` and the wildcard certificate `Ready`; a second run changes nothing; each refusal and failure has its exit code.

**Acceptance Scenarios**:
1. **Given** a clean checkout of a commit on `origin/main` and the kubeconfig of `kind-<env>-cluster` (loopback), **Then** the script prints the commit, downloads each chart and **refuses it unless its SHA-256 equals the pin** (before any change of the cluster), then installs in this order: Gateway API CRDs (Established), cert-manager (`--wait --atomic`, webhook available), the issuers (`ClusterIssuer` Ready), Traefik (`--wait --atomic`, `GatewayClass` Accepted), the Gateway of the environment (Programmed) and the certificate (Ready).
2. **When** it runs again on a healthy cluster, **Then** it succeeds and changes nothing: the same pods (UIDs) keep running, no object of the platform changes its `generation`.
3. **When** the tree is dirty, HEAD is not on `origin/main`, the kubeconfig names another cluster or a non-loopback server, **Then** exit 2 before any call to the cluster.
4. **When** a chart's checksum differs from the pin, or a step fails or times out, **Then** exit 1 naming the step; later steps do not run; a failed upgrade is rolled back (`--atomic`).
5. The script uses only explicit kubeconfig files (`--kubeconfig`), a private Helm cache/config/data directory (no `helm repo add`, no state in `~/.config/helm`), never `use-context`, never `|| true`.

### User Story 2 - HTTPS through the Gateway, verified (Priority: P1)
As the experimenter I want each environment to serve its applications over HTTPS through the Gateway with a certificate from a local CA, so that the exposure the thesis describes is real and testable.

**Acceptance Scenarios**:
1. **Given** the platform and the applications of the environment, **When** a client requests `https://<app host>:<host port>/` (name resolved to loopback, `--resolve`), **Then** it gets the application's answer and the certificate verifies against the CA of the cluster (`ca.crt`), for `app1`, `app2` and `php-web-app`.
2. **When** a client requests the plain HTTP port, **Then** it gets a 301 to HTTPS on the environment's HTTPS host port (8443, 9443 or 10443).
3. **When** the host name is unknown, **Then** 404; nothing else is exposed.
4. Every `HTTPRoute` of the applications now reports `Accepted` and `ResolvedRefs` by the controller (they had no status before this spec).
5. Let's Encrypt is a documented production option only (an example `ClusterIssuer` that is not applied).

### User Story 3 - `deploy-infrastructure`: the platform from `main` on the runner (Priority: P1)
**Acceptance Scenarios**:
1. **Given** a push to `main` that changes the platform files, **Then** the platform is applied to `dev` on `[self-hosted, linux, kind]` in the Environment `dev`; `qa` and `prod` are applied by `workflow_dispatch` in their Environments (prod waits for the owner).
2. **Given** the workflow file, **Then** it has no `pull_request` trigger on a self-hosted job, minimal `permissions`, a timeout, a concurrency group per environment, no kubeconfig on a hosted runner, no secret, no `|| true`, no `use-context`, pinned actions; the legacy workflow is gone from the runner's legacy list and the ratchet baseline.

### User Story 4 - Evidence for the thesis (Priority: P2)
The scripts' behaviour on three real clusters (order, idempotence, refusals), the HTTPS and redirect results per environment, the route status before/after, the negative tests, the stub test with its mutations, the real workflow runs from `main` (the owner approves prod), in the format of `docs/evidence.md`, for Chapter 5 §5.6 and Appendix C.3 to C.4.

## Edge Cases
- cert-manager must start after the CRDs, and the webhook must answer before any issuer is created (the script waits for `Available`, then for the issuer `Ready`).
- A re-created cluster has a new CA: certificates are cluster-local; nothing is shared between clusters.
- Only one Traefik replica fits the control-plane node (`hostPort`): `deployment.replicas: 1` in every environment; stated as a limit.
- Chart download needs network access from the runner; a replaced chart is refused by the pin (the repository index digest equals the `.tgz` digest).
- The pull scenario installs the same charts and values through ArgoCD (spec 008): the values files and the versions are shared.

## Requirements *(mandatory)*
### Functional Requirements
- **FR-001**: `versions.env` MUST pin, for cert-manager and Traefik, the chart version, the repository URL and the SHA-256 of the chart archive (names without the words that make a secret scanner suspicious: `*_CHART_VERSION/_REPO/_SHA256`); `docs/versions.md` is generated from it; the pins and the values files are shared with the pull repository (parity), which consumes them in spec 008.
- **FR-002**: Values live in Git: `infrastructure/cert-manager/values.yaml`, `infrastructure/traefik/values.yaml`; the issuers in `infrastructure/cert-manager/issuers/`, the Gateway in `infrastructure/gateway/` (base and one overlay per environment: the redirect port). No `HelmRelease`, no `deploy.sh`, no ingress-nginx anywhere.
- **FR-003**: `scripts/cd/apply-platform.sh` MUST implement User Story 1 with exit codes 0 / 1 / 2.
- **FR-004**: The local CA MUST be a CA chain (`selfsigned-bootstrap` -> CA `Certificate` -> `gitops-local-ca` `ClusterIssuer`); the Gateway MUST carry `cert-manager.io/cluster-issuer: gitops-local-ca` and a wildcard HTTPS listener for `*.gitops.local`.
- **FR-005**: `deploy-infrastructure.yaml` MUST implement User Story 3; the logic lives in the script.
- **FR-006**: Static checks, a stub test (fake `kubectl` and `helm`, the real `kustomize`) with deliberate defects, and the real-cluster acceptance test (the acceptance test of spec 005, extended) MUST exist and run (the first two and the acceptance on one cluster in `cd-checks.yaml`).
- **FR-007**: The legacy directories and files are removed; `runner/tests/static_checks.py` and `.quality-gates/known-failures.txt` lose the corresponding entries.
- **FR-008**: `docs/platform.md` and `docs/decisions/006-gateway-api.md` document the design, the controller comparison, the limits and the Let's Encrypt option.

### Key Entities
Gateway API bundle (006a), cert-manager release, Traefik release, `ClusterIssuer`s, Gateway `gitops-gateway`, wildcard certificate `gitops-gateway-tls`, redirect `HTTPRoute`.

## Success Criteria *(mandatory)*
- **SC-001**: On three real clusters: Gateway `Programmed`, certificate `Ready`, HTTPS 200 verified against the CA for 9 of 9 applications (3 per environment), 301 on the plain port, 404 for an unknown host, 9 of 9 routes `Accepted`; a second run changes nothing.
- **SC-002**: Every refusal and failure of the script has its exit code and leaves the cluster unchanged (negative tests).
- **SC-003**: The stub test and the static checks catch every deliberate defect; hosted CI is green.
- **SC-004**: The real `deploy-infrastructure` runs from `main` (dev on push or dispatch, qa, prod after the owner's approval) end green and leave the clusters in the state the script defines.
