# Implementation Plan: PHP demo front page (infrastructure-repo)

**Branch**: `003a-php-frontend-page` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary
Replace the JSON answer of the PHP stand-in by one small front controller (`public/index.php`): `/` renders an inline-styled HTML page that shows the deployed facts, `/api/info`
returns them as JSON, other paths 404. Only the php-fpm image changes (new tag); the nginx image is untouched and reused. The smoke test and the cluster test are extended so the page
is verified before publish and inside a KIND pod.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Screenshots of the page from the published image pair running as pods in a KIND cluster (dev, qa, prod; one version, three environments) | headless browser through `kubectl port-forward` | Ch. 4 (the demo app); Ch. 6 | The page shows app name, version (image tag), environment, hostname (amended: a second version cannot be shown before the delivery specs roll a change out, see the figure map) |
| E2 | Screenshot + table: the page fetched from a pod in dev, qa and prod KIND clusters (`cluster-pull-page.csv`) | `scripts/images/tests/cluster-pull.sh` | Ch. 5 §5.2.1.3; Ch. 6 | The pair works as one pod; the page shows the image tag and the environment |
| E3 | Table: smoke checks of the page and the JSON | `scripts/images/smoke.sh` | Appendix A.4 | The page is checked before every publish |
| E4 | Table: image facts of the new fpm tag, same digest in both repositories | registry, `ci/*/images.json` | Appendix A.4 | One digest in both scenarios |
| E5 | CI runs (build, reuse) and the evidence run log | `collect-ci-run.sh`, `images-evidence.sh` | Appendix B | Reproducible build and checks |

## Technical Context
PHP 8.4 (php-fpm alpine, pinned by digest, unchanged), nginx unprivileged (unchanged), Bash for tests; no new dependency. Constraints: no JavaScript, no external request, no secret.

## Constitution Check
I pinning unchanged; II identical sources in both repos, same digest; IV smoke test fails loudly on a broken page; V no secret; VI the page is checked by the smoke test and the cluster test; VII all numbers come from the scripts;
VIII names `app1`, `app2`, namespaces unchanged; IX the cluster test uses the spec 002 scripts in a sandbox `HOME`. No violations.

## Design decisions
- **D1 One file.** `public/index.php` routes by path (`/`, `/api/info`; 404 otherwise); `health.php` stays; no framework, no composer.
- **D2 HTML.** Inline CSS, system font, a card with a large version chip, an environment badge (`dev` blue, `qa` amber, `prod` green, other grey), a table of facts, `<meta http-equiv="refresh" content="5">`; all values through `htmlspecialchars`.
- **D3 Version = image tag.** Already baked (`APP_VERSION` build arg); the cluster test passes `ENVIRONMENT` and compares the page with the tag it deployed.
- **D4 Pair pod test.** A pod with two containers (`php-fpm` first, `nginx`, `FPM_UPSTREAM` default `127.0.0.1:9000`), readiness on nginx `/health`; fetched through `kubectl port-forward` on an ephemeral port; evidence row per cluster.
- **D5 Contract.** `GET /` HTML, `GET /api/info` JSON, `/health`, `/healthz`; the endpoint table of `docs/app-contract.md` is the single description.

## Files
```
src/php-web-app/fpm/public/index.php     (rewritten)
docs/app-contract.md  scripts/images/smoke.sh  scripts/images/tests/cluster-pull.sh  scripts/evidence/images_tables.py
apps/php-web-app/overlays/*/kustomization.yaml   (new fpm tag via set-overlay-tag.sh; pull repository only)
specs/003a-php-frontend-page/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- Auto-refresh every 5 s adds traffic to the experiment: acceptable (negligible) and documented; the harness reads `/api/info`, not the page.
- The page must not leak anything: only the six facts above, escaped.
