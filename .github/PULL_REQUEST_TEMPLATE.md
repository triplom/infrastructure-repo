## Spec
- Spec: `specs/NNN-short-name/` (spec.md, plan.md, tasks.md present)
- Closes #

## Constitution check
Principles touched (I-IX) and any justified deviation (link to `plan.md` section):

## Verification
- [ ] `/speckit.analyze` reports no CRITICAL findings
- [ ] CI gates green (actionlint, shellcheck, yamllint, kustomize build, kubeconform, helm lint)
- [ ] Acceptance checks of the spec executed; output attached or linked
- [ ] No secrets, no `|| true` / simulation paths on measured flows
- [ ] Versions pinned and recorded (`docs/versions.md`)

## Evidence for the thesis (docs/evidence.md)
Every bootstrap, deployment, test and metric of this spec has evidence in `specs/NNN-short-name/evidence/`:
- [ ] Raw data and full transcripts from the tools under test (no hand-typed numbers)
- [ ] `env-manifest.json` recorded from a clean, committed tree (`tracked_files_modified: false`)
- [ ] Thesis tables generated from the raw data (`tables.md`) and screenshots/terminal captures (`screenshots/`) without secrets
- [ ] `figure-map.md` lists each artefact with its thesis location (chapter, figure, table or appendix) and the claim it supports
- [ ] `SHA256SUMS` of the evidence files

## Thesis impact
Chapters/appendices/figures that must be updated (link the `ws:thesis` issue):

> Not merged without the repository owner's go-ahead.
