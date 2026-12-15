# Specification Quality Checklist: Gateway API routes for the applications

- [x] Facts verified on 2026-12-14 (retirement of ingress-nginx, bundle size, spike on a real cluster, catalog schemas, the broken `selfsigned-issuer` contract)
- [x] Owner decision recorded (Gateway API)
- [x] Requirements testable; success criteria measurable
- [x] Evidence planned first (plan.md E1 to E7)
- [x] Findings of the implementation (below)

## Findings of the implementation
1. **Gitleaks flagged the pin.** `GATEWAY_API_SHA256=<64 hex>` matched the default `generic-api-key` rule (the name contains `API`). The variables are `GATEWAY_CRDS_*` instead of an allowlist entry for a secret scanner.
2. **(Corrected by spec 006.) About cert-manager's Gateway API switch:** this finding originally said that cert-manager reads `config.gatewayAPI.enabled` and not `config.enableGatewayAPI`, from the documentation of the newest release. That is wrong for the pinned cert-manager 1.20: its v1alpha1 configuration knows `enableGatewayAPI: true` and crash-loops on the nested `gatewayAPI` field (found by the first real install of spec 006). The CRDs must exist before cert-manager starts (still true).
3. **A bare `selfSigned` leaf certificate has an empty issuer** and cannot be verified by curl; spec 006 therefore builds a CA chain.
4. **One check of my own acceptance test failed on its first real run** (a pattern that expected a quoted number in a CSV); the 46 other checks passed, the check was fixed and the whole test re-run: 47 checks, 0 failed.
5. **The nine routes are in the clusters without a status**: the API accepts them (the CRDs validate the schema server-side), nothing serves them until spec 006 provides the Gateway. Stated in the evidence, not hidden.
6. **Pull**: the `argocd-cm` health setting of `Ingress` became one for `HTTPRoute`; without it the three application Applications stay Progressing while no Gateway controller reports a status. Spec 008 revisits it.
7. **Limits**: one Kubernetes version (1.32.2), one bundle version, the standard channel only (no experimental `TCPRoute`/`TLSRoute` use); `www` aliases and the redirect annotation of the old `app1` prod Ingress are not carried over.
