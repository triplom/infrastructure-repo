# Implementation Plan: Gateway API routes for the applications and a pinned Gateway API CRD bundle

**Branch**: `006a-gateway-api-routes` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

## Summary
Pin the Gateway API CRD bundle (URL and SHA-256 in `versions.env`), fetch and apply it with one shared script, replace the nine `Ingress` objects of the applications by nine `HTTPRoute`s that attach to a platform Gateway named in the app contract, make the CD tests install the CRDs, and make the pull repository accept the new kind. Spec 006 then provides the Gateway, the certificate and the controller that the routes name.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: the Gateway API pin (version, URL, SHA-256), the verification result, the CRDs of the bundle (group, kind, versions) and the refusal cases (tampered file, wrong version, non-loopback cluster) with exit codes | `scripts/platform/tests/crds_test.sh` writing `raw/*` and `scripts/platform/tests/evidence_tables.py` | Ch. 5 §5.6; Appendix C | A replaced or corrupted bundle cannot be installed |
| E2 | Table: per overlay, the rendered kinds before (Ingress) and after (HTTPRoute), host, parent, backend | `kustomize build` output saved raw at the base commit and at the head, read by `scripts/evidence/apps_render_tables.py` | Ch. 5 §5.6; Appendix C | Nine overlays render one HTTPRoute each, no Ingress |
| E3 | Tables from the real acceptance of spec 005 re-run on three KIND clusters with the CRDs installed: checks per step, the HTTPRoutes found in each cluster | `scripts/cd/tests/acceptance.sh --all --evidence ... --other <pull>` (extended with the CRD step and the route table) | Ch. 5 §5.9; Ch. 6 | The CD still applies and verifies every application; the routes are accepted by the API |
| E4 | Table: static-check cases and the deliberate defects that break them | `scripts/platform/tests/static-checks.sh --self-test` | Appendix B | The route contract cannot drift unnoticed |
| E5 | Table: parity before/after in both repositories; the gate baselines (entries by gate) | `parity-check.sh --other`, the baseline files | Ch. 6 methodology | Identical shared files; the ratchet did not grow |
| E6 | Pull: the root test on three real clusters with HTTPRoute apps (Synced and Healthy) | the pull evidence of its counterpart PR | Ch. 5 §5.10 | The pull scenario deploys the same routes |
| E7 | CI runs of both repositories | `collect-ci-run.sh`, screenshot | Appendix B | Hosted CI is green |

## Technical Context
Bash and Python 3 (stdlib); kubectl 1.32.13, kustomize 5.8.3, kubeconform 0.8.0 and the KIND toolkit of spec 002 (all pinned); `curl` and `sha256sum`. Loopback clusters only, explicit kubeconfig files, `~/.kube/config` untouched. The bundle is 1.17 MB: server-side apply, cached under `.tools/cache` (gitignored).

## Constitution Check
I the bundle is pinned by version and checksum, nothing is `latest`; II the script, the manifests and the pins are identical in both repositories (parity); III apply is from a committed tree, unchanged; IV every failure of the script is an exit code, no `|| true`; V no credential is involved; VI the checks and their self-test are written first; VII evidence comes from committed generators; VIII the spec precedes the code; IX the `--apply` mode refuses a non-loopback kubeconfig and never uses the current context.

## Design decisions
- **D1 Pin, do not vendor.** A 1.17 MB file twice, scanned by every gate, versus a checksum that makes a swapped download impossible. The pull repository's Argo CD needs a different delivery (spec pull 008); the shared artefact is the version.
- **D2 The Gateway is the platform's, TLS too.** The applications name only the Gateway, the listener and a hostname under `gitops.local`: no issuer, no secret, no port. Changing the controller or the certificate authority never touches an application.
- **D3 One hostname per overlay, one label under `gitops.local`.** One wildcard certificate (`*.gitops.local`) covers all applications; `www` aliases are not representable and were never exercised.
- **D4 `php-web-app` gets a route** so that the demo page (which the thesis shows) is reachable over HTTPS without `port-forward`.
- **D5 `HTTPRoute` without status is expected until spec 006.** The tests state it; nothing here pretends the route is accepted by a controller.

## Files
```
versions.env  docs/versions.md (generated)  scripts/gen-versions-doc.sh       (shared)
scripts/platform/gateway-api-crds.sh  scripts/platform/tests/{static-checks.sh,static_checks.py,crds_test.sh,evidence_tables.py}   (shared)
apps/app1  apps/app2  apps/php-web-app   (ingress.yaml -> httproute.yaml, kustomizations; shared, tag-masked parity)
docs/app-contract.md  docs/platform.md (stub of the contract section)  (shared)
scripts/cd/tests/{acceptance.sh,real-runs.sh,evidence_tables.py}  .github/workflows/{quality-gates,cd-checks}.yaml   (push; quality-gates is shared)
specs/000-sdd-bootstrap/baseline.md  .quality-gates/known-failures.txt  scripts/parity-files.txt
specs/006a-gateway-api-routes/{spec,plan,tasks}.md checklists/requirements.md evidence/
```

## Risks
- The server-side apply of the bundle needs `ValidatingAdmissionPolicy` (GA since Kubernetes 1.30): fine on 1.32.2, stated.
- The pull repository's root test applies the apps through Argo CD: the `HTTPRoute` health setting and the AppProject must land in the same PR as the apps, or its CI goes red.
- Dependabot cannot see the pinned URL: the bump is a deliberate change of three lines of `versions.env` (documented), like the other tools.
