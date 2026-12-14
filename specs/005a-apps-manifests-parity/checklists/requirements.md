# Checklist: Application manifests that render and match the pull repository (spec 005a)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E5)
- [x] Scope bounded: applying the manifests to a cluster is spec 005; the monitoring components are #9 and pull 008
- [x] The facts the design rests on were checked on 2026-12-14 (render failures, differing files, the baseline), not remembered

## Findings during the work
1. P-16 was mapped to specs 003 and 005; the pull repository repaired its manifests in 003, this repository did not, and nothing noticed because the legacy `deploy-apps` ends in simulation mode. The premise "same applications in both scenarios" was therefore not true for the manifests; it is checked now.
