# Implementation Plan: Application manifests that render and match the pull repository

**Branch**: `005a-apps-manifests-parity` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

## Summary
Take the repaired application manifests of the pull repository, extend the shared parity check so that it can say "identical except the image tags", and put `apps/` under it. The change is mostly data (the manifests) plus one small, tested change of a shared script.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: every file under `apps/` that differs between the repositories before the change (and, per file, the kind of difference), and the empty result after | `parity-check.sh --other` output saved raw before and after (`raw/parity-before.txt`, `raw/parity-after.txt`) | Ch. 4 §4.2; threats to validity | The applications of the two scenarios were not the same; now they are, up to the image tags |
| E2 | Table: per overlay, `kustomize build` before and after (exit, objects, images and tags) | `scripts/evidence/apps_render_tables.py` over raw `kustomize build` output | Ch. 5 §5.3; Appendix A | All nine overlays render and reference only listed, immutable images |
| E3 | Table: the quality-gates baseline before and after (entries by gate) | the baseline files at both commits | Ch. 6 methodology | The 12 P-16 failures are gone, no new one |
| E4 | Table: parity self-test cases and result, with the deliberate defect that breaks the masking | `parity-check.sh --self-test` output | Appendix B | The tag masking cannot hide anything but a tag |
| E5 | CI runs of both repositories | `collect-ci-run.sh`, screenshot | Appendix B | The gates and the parity self-test pass on a hosted runner |

## Technical Context
Bash (`parity-check.sh`), `sed` for the mask, Python 3 for the evidence tables; kustomize 5.8.3, kubeconform and the KIND smoke job of spec 001 (pinned). Constraints: loopback clusters only, `~/.kube/config` untouched (no cluster is used here except the smoke job on a hosted runner).

## Constitution Check
I every image tag immutable (checked by the existing images static checks); II this spec *is* the parity enforcement; III nothing to apply here; IV the parity check fails loudly (exit 1 with every DIFF printed); V nothing secret; VI the self-test is written first and shown to fail before the implementation; VII every table from raw files; VIII overlay and application names unchanged; IX no cluster of the owner is touched. No violations.

## Design decisions
- **D1 Masking, not exclusion.** Only the *value* of `newTag:` is masked, only in `kustomization.yaml`; the line, the image name, the namespace, the patches and every other file are still compared. Excluding the overlays' `kustomization.yaml` from parity would hide a real difference.
- **D2 `~dir/` in the one manifest** (no second list, no new file): the shared script and list stay identical in both repositories.
- **D3 The pull repository's manifests are the reference** because they were repaired and run in the three clusters; copying (not rewriting) avoids inventing a second version.
- **D4 Whole directories are replaced**, so no stale file of the old push manifests survives; the parity check would report it as "missing in the other repository" anyway.

## Files
```
scripts/parity-check.sh  scripts/parity-files.txt       (shared; pull gets the identical files in a counterpart PR)
apps/app1  apps/app2  apps/php-web-app                  (copied from the pull repository)
.quality-gates/known-failures.txt                       (entries removed)
scripts/evidence/apps_render_tables.py   specs/005a-apps-manifests-parity/{spec,plan,tasks}.md checklists/requirements.md evidence/
```

## Risks
- New files may fail yamllint or kubeconform here although the pull baseline tolerates them: a new failure is not allowed by the ratchet; fix the file in both repositories or understand why they differ.
- php-web-app needs images that exist in GHCR (spec 003a/003): checked by the images static checks and `registry-exists.sh`.
