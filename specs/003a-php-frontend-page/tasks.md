# Tasks: PHP demo front page (infrastructure-repo)

**Rule**: acceptance checks (smoke, cluster test) are written before the page they check (constitution VI). `[P]` = parallel.

## Phase 1: Acceptance checks first
- [ ] T001 [US1][US2] `scripts/images/smoke.sh php`: check `GET /` (200, `text/html`, name, version, environment), `GET /api/info` (JSON fields), a 404 path; run against the current stand-in and see it FAIL
- [ ] T002 [US3] `scripts/images/tests/cluster-pull.sh`: pair pod, Ready, page through port-forward shows tag and environment, `cluster-pull-page.csv`
## Phase 2: Implementation
- [ ] T003 [US1][US2] `src/php-web-app/fpm/public/index.php` (HTML page, `/api/info`, 404)
- [ ] T004 [P] `docs/app-contract.md` endpoint table; `scripts/evidence/images_tables.py` table of the page checks
- [ ] T005 Overlay tags of the new fpm image (`set-overlay-tag.sh`, all environments) (the PHP manifests of this repository are created by spec 005; nothing to set here)
## Phase 3: Verification and delivery
- [ ] T006 Local: static checks, `build.sh --rebuild-local` (smoke), gates, parity
- [ ] T007 Pull request; publish with the label `publish-images` (push repository); the other repository reuses; CI green
- [ ] T008 Evidence: cluster test in dev, qa, prod; page screenshots (images and pod); tables; figure map; `SHA256SUMS`
- [ ] T009 `/speckit.analyze`, `/speckit.converge`; PR ready (not merged)
