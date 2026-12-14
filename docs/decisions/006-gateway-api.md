# Decision 006: the Gateway API with Traefik, a local CA chain, charts verified by checksum

**Status**: proposed (owner decided Gateway API on 2026-12-14; D1 and D2 are the author's choices, for the owner's review) | **Specs**: `specs/006a-gateway-api-routes/`, `specs/006-platform-components/` | **Issues**: #41, #8

## Context
ingress-nginx, used by the thesis v13 and by both repositories, was retired in March 2026 (repository archived on 24 Mar 2026, last chart 4.15.1, no further releases or security fixes). The owner chose the Kubernetes Gateway API (finding P-26). The platform needs a controller that serves it on KIND, loopback only, on a 4 CPU / 16 GB host that runs three clusters.

## D1: Traefik as the Gateway API controller
| | Option | For | Against |
|---|---|---|---|
| A | **Traefik** (chosen) | Conformant; one static Deployment; the KIND host ports are reachable with a chart value (`hostPort`) and no change of the cluster configs; the chart validates its values against a schema; small | Another product than the NGINX of v13; one replica per cluster with `hostPort` |
| B | Envoy Gateway | Reference-like Gateway API implementation, CNCF | A data plane Deployment is created per Gateway by the operator: exposing it on the node needs a patch of a generated object; heavier |
| C | NGINX Gateway Fabric | The nearest to ingress-nginx in name and engine | The data plane is created per Gateway as well; smaller community |
| D | Cilium Gateway | Built into the CNI | The clusters use kindnet (spec 002): changing the CNI is out of scope |

Chosen on one test and on reading: a spike on a real KIND cluster served an application over HTTPS through Traefik (the other options were compared from their documentation, not run). The applications do not depend on the choice: they name
Gateway `gitops-gateway`, listener `https` and a host (spec 006a), so another controller replaces Traefik without touching them.

## D2: a CA chain, not a bare self-signed issuer
A `selfSigned` issuer signs the leaf with an empty issuer name, and a client (curl) cannot verify it (found in the spike). `selfsigned-bootstrap` signs a CA `Certificate`; the CA issues the certificates. Each cluster has its own CA; clients
verify against its `ca.crt`. Let's Encrypt is an example file that is not applied (ACME needs a public name).

## D3: charts verified by checksum before anything is installed
Both charts are downloaded with `helm pull --repo` and compared with the SHA-256 in `versions.env` (the digests the repository indexes publish); a mismatch stops the job before any change. The pull scenario installs the same versions through ArgoCD, which verifies
no digest: that difference is part of the comparison (Chapter 6).

## D4: where the Gateway lives, and what differs per environment
The Gateway and the wildcard certificate belong to the platform, in namespace `traefik`. The only per-environment difference is the HTTPS host port of the redirect (8443, 9443, 10443), an overlay patch; values files are identical in every environment and in both scenarios.

## Consequences
- The platform is one script, one workflow and shared files: tested without a cluster (stub test), on three real clusters (acceptance test) and from `main` on the runner (real runs).
- The thesis states the retirement of ingress-nginx as a finding, the Gateway API as the exposure model, Traefik as one implementation, and the limits of [platform.md](../platform.md).
