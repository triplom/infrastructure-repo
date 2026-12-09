# Decision record: remove the legacy external-app1 and external-app2 (infrastructure-repo)

**Branch**: `003c-remove-legacy-external-apps` | **Created**: 2026-12-09 | **Issue**: triplom/infrastructure-repo#29 | **Milestone**: M1 Artefacts | **Depends on**: 003

**Input (owner, 2026-12-09)**: "close the 4 PRs and ignore the apps; you can delete them if they are not referred in the master thesis".

## Why
`apps/external-app1` and `apps/external-app2` are legacy copies of small Flask apps with old pins. They are outside the standard app set (spec 003: not built, not published, not deployed by the new pipeline) and
carried 28 open Dependabot alerts (6 high) in the push repository, which also produced four automatic security pull requests. The thesis does not name them.

## Check before deleting (2026-12-09)
| Question | Answer |
|---|---|
| Named in the thesis? | Thesis v12 and v13 (text of the `docx`): no occurrence of `external-app1` or `external-app2`. The one "external application" is `k8s-web-app-php` (the PHP app), replaced by the demo `php-web-app`; the Chapter 4 issue must say so. |
| Identifiers the thesis cites (constitution VIII) | Repository names, clusters, `kind-<env>-cluster`, `<app>-<env>` namespaces, `app1`, `app2`: none changes. |
| Other references in the repositories | README tree and note, `.quality-gates/known-failures.txt`, `docs/images.md`, the comment of `.github/dependabot.yml`. All updated. |

## What changes
- Removed: `apps/external-app1/`, `apps/external-app2/`.
- Baseline (`.quality-gates/known-failures.txt`): only lines of these paths are deleted (`--update-baseline` never adds); **76 -> 57 known failures**.
- The four Dependabot security pull requests (#23 to #26, push repository) were closed with an explanation; their alerts close with the files.

## Acceptance (executable)
`python3 scripts/ci/quality_gates.py` passes with the reduced baseline; `scripts/parity-check.sh` passes; no reference to `external-app` remains outside `specs/` and the git history; CI green.

## Not changed
`apps/app1`, `apps/app2`, `apps/php-web-app` and every image, tag and workflow.
