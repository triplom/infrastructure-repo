# Checklist: Application manifests that render and match the pull repository (spec 005a)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E5)
- [x] Scope bounded: applying the manifests to a cluster is spec 005; the monitoring components are #9 and pull 008
- [x] The facts the design rests on were checked on 2026-12-14 (render failures, differing files, the baseline), not remembered

## Findings during the work
1. **P-16 was mapped to specs 003 and 005; the pull repository repaired its manifests in 003, this repository did not, and nothing noticed** because the legacy `deploy-apps` ends in simulation mode. None of the six `app1`/`app2` overlays rendered here and `apps/php-web-app` did not exist; every file of `app1` and `app2` differed from the pull repository's (42 files in all, table 1 of the evidence). The premise "the same applications in both scenarios" was therefore not true for the manifests; it is checked now.
2. **The parity check had no way to say "identical except the image tags".** Excluding the overlays' `kustomization.yaml` from parity would have hidden real differences; masking only the *value* of `newTag:` lines keeps everything else compared. The mask has its own self-test cases and three deliberate defects of the mask are shown to be caught (table 5).
3. **The pull repository's manifests had 18 yamllint failures** (trailing spaces, no end-of-file newline) that its baseline tolerated as L-19. Copying them here would have added 18 failures the ratchet forbids, so they were fixed *identically in both repositories*; both baselines shrink (push 63 to 41 entries, 22 removed: 12 P-16 and 10 P-17; pull 93 to 75).
4. The six `kind-smoke` P-16 entries are not exercised by the local gate runner (they come from the KIND smoke job); they were removed together with the others and the smoke job was run locally against all 13 manifest directories (13 of 13 pass, no known failure left).
5. The parity script's cross-repository comparison cannot run in CI (a job sees one repository); CI runs the self-test, and the comparison runs on the host in evidence runs and in the validation matrix (spec 013). Stated in `docs/parity.md`.
