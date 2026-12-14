# Specification Quality Checklist: Platform components for the push scenario

- [x] Facts verified on 2026-12-14 (retirement of ingress-nginx, supported versions, chart digests, a spike on a real cluster)
- [x] Owner decision recorded (Gateway API); controller choice and the CA chain flagged for review (D1, D2)
- [x] Requirements testable; success criteria measurable
- [x] Evidence planned first (plan.md E1 to E8)
- [x] Findings of the implementation (below)

## Findings of the implementation
1. **The spike misled me about cert-manager's Gateway API switch, and the first real install showed it.** The newest documentation names the switch `config.gatewayAPI.enabled`; cert-manager 1.20's v1alpha1 configuration knows only `enableGatewayAPI: true`, and the controller crash-loops on the nested field (`strict decoding error: unknown field "gatewayAPI"`); `helm upgrade --atomic --wait` failed after the 300 s timeout with "context deadline exceeded" and uninstalled the release. In the spike, the new pod crash-looped behind a still-running old one (a rolling update), so `helm upgrade --wait` and the logs of the old pod looked fine. The correction is recorded in the 006a checklist (its finding 2 was wrong) and in the thesis comments. **Lessons for Chapter 6**: read the documentation of the pinned version, not of the latest; a test must look at the new pod, not at the Deployment; a static check cannot catch this class of error, only a real run can.
2. **The script prints the pods of the cluster after a failed step** (the failure was otherwise only "context deadline exceeded").
3. **My first dry run of the extended acceptance test stopped silently at the HTTPS probe**: `read` returns non-zero when the last line has no newline, and `set -e` ends the script; the probe now writes a newline. (Found on one cluster before the three-cluster run.)
4. **Platform times**: a first install of both charts and the Gateway takes 52 to 56 s on a fresh cluster (images pulled from the network); a repeat takes about 13 s and changes nothing.
5. **The ratchet baseline fell from 33 to 20** (the legacy workflow's three entries and ten yamllint entries of the deleted files).
6. **Limits**: Kubernetes 1.32.2; one Traefik replica per cluster (`hostPort` on one node, the v13 replicas qa 2 and prod 3 are not representable); the CA is generated per cluster and trusted by nobody unless told to; Traefik is one conformant implementation and was chosen on a test and on reading (the other controllers were not run); the pull scenario installs the same versions through ArgoCD, which verifies no chart digest.
