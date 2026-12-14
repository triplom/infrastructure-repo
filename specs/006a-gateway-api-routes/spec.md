# Feature Specification: Gateway API routes for the applications and a pinned Gateway API CRD bundle

**Feature Branch**: `006a-gateway-api-routes`

**Created**: 2026-12-14

**Status**: Implemented (PR pending owner review); evidence in `evidence/`

**Input**: Issue triplom/infrastructure-repo#41 (parent #8); baseline finding **P-26** (ingress-nginx is retired); owner decision of 2026-12-14: switch from `Ingress` to the Kubernetes **Gateway API**.

**Milestone**: M1 Artefacts | **Depends on**: 005a (application manifests that render), 005 (CD scripts and their tests) | **Counterpart**: the pull repository gets the identical shared files and adapts its AppProject, its `argocd-cm` health setting and its root test (counterpart PR).

## Facts that shape this spec (checked on 2026-12-14)
- `ingress-nginx` was retired in March 2026 (repository archived on 24 Mar 2026, last chart 4.15.1, no security fixes). Both repositories use it; the push `deploy.sh` does not even pin it. The owner chose the Gateway API (spec 006 installs the controller).
- All six overlays of `app1` and `app2` carry an `Ingress` (`kubernetes.io/ingress.class`, `cert-manager.io/cluster-issuer: selfsigned-issuer`, a `tls` block). The issuer `selfsigned-issuer` is defined nowhere in the repository (the legacy cert-manager base defines only two Let's Encrypt issuers): the contract between the applications and the platform is broken today. `app2` uses `*.example.com` hosts, `app1` `*.gitops.local`. `php-web-app` has no route at all (its Service is a `ClusterIP`: the demo page cannot be reached without `port-forward`).
- The CRDs of the Gateway API are not part of Kubernetes. The standard-channel bundle of v1.6.3 is a single 1.17 MB file (10 CRDs and a `ValidatingAdmissionPolicy`). Vendoring it in two repositories is heavy; a pin (URL and SHA-256 in `versions.env`, the way every tool is pinned) is enough. The Traefik chart (spec 006) needs v1.6.3 for the chosen Traefik minor.
- A spike on a real KIND cluster (2026-12-14) installed the bundle, cert-manager and Traefik and served an `HTTPRoute` over HTTPS: the design below works. The kubeconform CRD catalog already pinned by spec 001 has the schemas of `Gateway` and `HTTPRoute`.
- Once the applications render an `HTTPRoute`, every place that applies them to a cluster needs the CRD first: the acceptance test and the real-runner test of spec 005, the hosted `cd-checks` job, and in the pull repository the root test and the AppProject (`networking.k8s.io/Ingress` is whitelisted, `HTTPRoute` is not).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One pinned, verified Gateway API bundle for every cluster (Priority: P1)
As the experimenter I want the CRD bundle pinned by version and checksum and fetched by one script, so that the three environments, the tests and the pull scenario install exactly the same CRDs and a replaced or corrupted download is refused.

**Independent Test**: `scripts/platform/gateway-api-crds.sh` prints the path of the verified bundle; with a wrong checksum it exits 1 and leaves no file; with `--apply <kubeconfig>` the CRDs are applied server-side and the script waits until they are `Established`.

**Acceptance Scenarios**:
1. **Given** `versions.env`, **When** the script runs, **Then** the file is downloaded once into `.tools/cache`, its SHA-256 equals `GATEWAY_CRDS_SHA256`, its `bundle-version` annotation equals `GATEWAY_CRDS_VERSION`, and the path is printed.
2. **When** the checksum or the version does not match, **Then** exit 1 naming both values and the file is removed (nothing is applied).
3. **When** `--apply` runs against a cluster, **Then** it refuses a kubeconfig that is not loopback (principle IX), applies server-side (the bundle is larger than the client-side annotation limit), waits for `gateways`, `gatewayclasses`, `httproutes` and the other CRDs to be `Established`, and a second run changes nothing.

### User Story 2 - The applications attach to the platform Gateway (Priority: P1)
As the maintainer I want each application to say only "route this host to my Service on the cluster Gateway", so that certificates, ports and the controller belong to the platform and the applications are the same in both scenarios.

**Acceptance Scenarios**:
1. **Given** any overlay of `app1`, `app2` or `php-web-app`, **Then** it renders exactly one `HTTPRoute` (`gateway.networking.k8s.io/v1`) with `parentRefs` = Gateway `gitops-gateway` in namespace `traefik`, listener `https`, one hostname under `gitops.local`, one rule with a `backendRef` to the application's Service on port 80; there is no `Ingress`, no annotation of cert-manager or of an ingress class, no `tls` block.
2. **Given** the rendered objects, **Then** kubeconform validates them against the Gateway API schemas and the existing ratchet does not grow.
3. Hostnames: `<app>-dev.gitops.local`, `<app>-qa.gitops.local`, `<app>.gitops.local` (prod); the `www` alias and the redirect annotation of the old `app1` prod Ingress are dropped (a wildcard certificate covers one label).
4. The contract is written in `docs/app-contract.md` (Gateway name, namespace, listener, hostname pattern): spec 006 provides what it names.

### User Story 3 - Nothing that applies applications breaks (Priority: P1)
As the maintainer I want the CD tests of spec 005 and the pull root test to keep passing with the new objects, so that the change is not paid for with a regression.

**Acceptance Scenarios**:
1. **Given** the real-cluster acceptance of spec 005 (3 KIND clusters), **When** it runs with the CRD bundle installed by the shared script, **Then** all of its checks pass and the HTTPRoutes of every environment are in the clusters (their `status` is empty until spec 006 provides a Gateway: stated, not hidden).
2. **Given** the pull repository, **Then** its AppProject `apps` allows `HTTPRoute` and no `Ingress`, its `argocd-cm` counts an `HTTPRoute` as Healthy while no Gateway exists (as it did for an `Ingress` without a load balancer), and its root test passes on real clusters with the apps Synced and Healthy.

### User Story 4 - Evidence for the thesis (Priority: P2)
Tables and screenshots of the pin and its refusals, the rendered objects per overlay before and after, the acceptance on three clusters, the parity result and the CI runs, in the format of `docs/evidence.md`, for Chapter 5 §5.6 and Appendix C.

## Edge Cases
- The Gateway API CRDs must exist before cert-manager starts (spec 006 orders the steps); a cluster without them makes `apply-env.sh` fail at the server-side dry run naming the kind, which is the intended loud failure.
- `php-web-app`'s overlays name no namespace (the apply passes `-n <app>-<env>`): its `HTTPRoute` follows the same rule, and the `Gateway` allows routes from all namespaces.
- A hostname that matches no listener is accepted by the API and simply never served (the controller reports it in the `HTTPRoute` status): the static check pins the pattern instead.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `versions.env` MUST pin `GATEWAY_CRDS_VERSION`, `GATEWAY_CRDS_URL` and `GATEWAY_CRDS_SHA256` (standard channel); `docs/versions.md` is regenerated from it.
- **FR-002**: `scripts/platform/gateway-api-crds.sh` MUST download, verify (SHA-256 and `bundle-version`), cache and print the bundle; with `--apply <kubeconfig>` apply it server-side to a loopback cluster and wait for `Established`; every failure is a non-zero exit with no `|| true`.
- **FR-003**: `apps/app1`, `apps/app2` and `apps/php-web-app`: `ingress.yaml` is replaced by `httproute.yaml` in every overlay (nine files), the kustomizations are adapted, and the files are byte-identical in both repositories (the existing `~apps/` parity entries).
- **FR-004**: A static check (self-tested with deliberate defects) MUST verify FR-001 to FR-003 and the contract of `docs/app-contract.md`, and run in `quality-gates.yaml` of both repositories.
- **FR-005**: The CD tests of spec 005 that apply the applications to a cluster MUST install the CRDs with the shared script.
- **FR-006**: In the pull repository: AppProject `apps` whitelists `gateway.networking.k8s.io/HTTPRoute` (no wildcard), `argocd-cm` defines the health of `HTTPRoute`, the root test installs the CRDs, and its static checks and mutations follow.
- **FR-007**: `specs/000-sdd-bootstrap/baseline.md` of both repositories records P-26 / L-29.

### Key Entities
- **Gateway API bundle**: the standard-channel CRDs of one version, identified by URL and SHA-256.
- **Platform contract**: Gateway `gitops-gateway`, namespace `traefik`, listener `https`, hostnames `*.gitops.local` (provided by spec 006, consumed here).

## Success Criteria *(mandatory)*
- **SC-001**: A tampered or wrong-version bundle is refused in every case of the self-test; the real bundle verifies and applies, and a second apply changes nothing.
- **SC-002**: 9 of 9 overlays render one `HTTPRoute` and no `Ingress`; kubeconform passes; the gate baseline does not grow.
- **SC-003**: The acceptance test of spec 005 passes on three real clusters with the new objects, and the pull root test passes on real clusters.
- **SC-004**: The parity check is green in both repositories; hosted CI of both is green.
