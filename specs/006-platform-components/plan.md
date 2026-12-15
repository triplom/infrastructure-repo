# Implementation Plan: Platform components for the push scenario

**Branch**: `006-platform-components` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

## Summary
One script installs, in order and with pinned and verified charts, the Gateway API CRDs (006a), cert-manager, a local certificate authority, Traefik and one Gateway per environment; one workflow runs it on the self-hosted runner. Values, issuers and the Gateway are files in Git shared with the pull repository. The old ingress-nginx and cert-manager directories and the simulation-mode workflow are removed. Tested with static checks, a stub test, the acceptance test on three real KIND clusters, and (after the merge) the real workflow runs from `main`.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: the pins (chart, version, repository, SHA-256) and the SHA-256 of a fresh download of each chart; the chart digests against the repository index | `scripts/cd/tests/platform_evidence.sh` (raw: `helm pull` output, index digests) | Ch. 5 §5.6; Appendix C.3 | Charts are pinned by checksum; the pins are the digests the upstream publishes |
| E2 | Tables: stub test cases (order of calls, refusals, failures) and the deliberate defects it catches | `platform_stub_test.py --report`, `--self-test` | Appendix B | The script's order, refusals and failure handling are proven without a cluster |
| E3 | Tables: static checks and their deliberate drifts | `scripts/cd/tests/static-checks.sh` (extended) | Appendix B | Pins, values, issuers, Gateway, overlays and the workflow cannot drift unnoticed |
| E4 | Tables: per environment the steps of `apply-platform.sh` with their durations; the pods before and after a second run (UIDs equal) | the acceptance test (`sequence.csv`, `idempotence.csv`) | Ch. 5 §5.6; Ch. 6 | The platform installs in order on three real clusters and a second run changes nothing |
| E5 | Tables: per environment and application the HTTPS request (status, certificate issuer, verification, port), the HTTP redirect, the unknown host, and the `Accepted` status of every route before (spec 006a: none) and after | the acceptance test (`https.csv`, `routes.csv`) | Ch. 5 §5.6; Fig. 5.x | The exposure the thesis describes is real: 9 of 9 applications over HTTPS with a verified certificate |
| E6 | Table: negative tests (exit codes, message, cluster specification unchanged) | the acceptance test (`negative.csv`) | Ch. 6 | Every refusal happens before a change |
| E7 | The real runs of `deploy-infrastructure` from `main` (dev, qa, prod with the owner's approval): runs, jobs, durations, the commit applied | evidence PR after the merge (`real/`), `real-runs.sh` extended | Ch. 5 §5.9; Ch. 6 | The workflow, the runner, the Environments and the script work together |
| E8 | CI runs | `collect-ci-run.sh`, screenshot | Appendix B | Hosted CI green |

## Technical Context
Bash (the script), Python 3 (stub test, checks, tables), Helm 3.22.2, kubectl 1.32.13, kustomize 5.8.3, `curl` (HTTPS checks, `--resolve`, `--cacert`), `jq`; the KIND toolkit of spec 002; the runner of spec 004. Loopback clusters only, explicit kubeconfig files, a private Helm cache/config/data directory, `~/.kube/config` untouched. Charts are downloaded with `helm pull --repo` into a temporary directory and verified before they are installed from that file; there is no `helm repo add`.

## Constitution Check
I every chart and the CRD bundle pinned by version and checksum, no `latest`; II values, issuers, Gateway and pins identical in both repositories (parity), the controller differs only in how it is installed (script vs ArgoCD); III the script applies a clean, published commit; IV every step fails the job (exit codes, `--atomic --wait`, no `|| true`, no simulation mode); V no credential; the CA key is a cluster Secret generated in the cluster; VI static checks, stub test and acceptance are written first and have deliberate defects; VII tables from raw data by committed generators; VIII spec before code; IX explicit kubeconfig, loopback only, never `use-context`.

## Design decisions (the owner reviews D1 and D2)
- **D1 Controller: Traefik** (Gateway API provider, conformant). Compared in `docs/decisions/006-gateway-api.md`: Envoy Gateway (heavier; the data plane is created per Gateway, `hostPort` needs a patch of a generated Deployment), NGINX Gateway Fabric (same: data plane per Gateway; the NGINX familiarity of ingress-nginx is its only plus), Cilium (needs Cilium as the CNI: the KIND clusters use kindnet), Traefik (one static Deployment, `hostPort` is a chart value, schema-validated values, small). On KIND the controller binds ports 80/443 of the control-plane node with `hostPort` (no change of the cluster configs); one replica per environment.
- **D2 A CA chain, not a bare self-signed issuer.** `selfsigned-bootstrap` signs a CA `Certificate`; `gitops-local-ca` issues. A bare `selfSigned` leaf has an empty issuer and cannot be verified by a client (found in the spike). Each cluster has its own CA; the tests verify against `ca.crt` of the issued Secret. Let's Encrypt is an example file that is not applied.
- **D3 Charts verified by checksum before install.** `helm pull --repo` into a temporary directory, compare with the pin, then `helm upgrade --install <file>`: a replaced chart is refused before any cluster change. The pins are the digests of the repository indexes (verified on 2026-12-14).
- **D4 The Gateway belongs to the platform, per environment by overlay.** The only per-environment difference is the HTTPS host port of the redirect (8443/9443/10443); everything else is one base.
- **D5 `--atomic --wait` for Helm; explicit waits for the custom resources** (`ClusterIssuer` Ready, `Gateway` Programmed, `Certificate` Ready), each with the overall timeout.
- **D6 One workflow, two triggers.** A push to `main` that changes the platform applies `dev` only; `qa` and `prod` are `workflow_dispatch` with the Environment's approval. The platform files are the same for every environment: there is no promotion of values.
- **D7 The acceptance test of spec 005 is extended, not duplicated** (the three clusters, the local origin, the apps and the CI job already exist there).

## Files
```
versions.env  docs/versions.md (generated)  scripts/gen-versions-doc.sh                (shared; pins)
infrastructure/cert-manager/{values.yaml,issuers/,examples/}  infrastructure/traefik/values.yaml  infrastructure/gateway/{base,overlays/{dev,qa,prod}}   (shared)
scripts/cd/apply-platform.sh  scripts/cd/lib.sh (extended)                              (push)
scripts/cd/tests/{platform_stub_test.py,platform_evidence.sh,acceptance.sh,real-runs.sh,static_checks.py,evidence_tables.py}   (push)
.github/workflows/{deploy-infrastructure.yaml,cd-checks.yaml}  docs/{platform.md,decisions/006-gateway-api.md,cd.md,runner.md}
removed: infrastructure/ingress-nginx/  infrastructure/cert-manager/{base,overlays}/  the legacy entries of runner/tests/static_checks.py and .quality-gates/known-failures.txt
specs/006-platform-components/{spec,plan,tasks}.md checklists/requirements.md evidence/
```

## Risks
- Docker Hub and Quay pulls from the hosted CI job (rate limits): the CI acceptance uses one cluster; images are small.
- `hostPort` and the control-plane taint: the chart's `tolerations` and `nodeSelector` are part of the values and checked.
- cert-manager and the CRDs: order matters (spike); the script enforces it and the stub test proves it.
- Traefik 42.x validates values against a schema and rejects unknown keys: a typo fails loudly at install time (an advantage; the static check also parses the keys it needs).
