# Figure map (spec 006a): evidence to thesis location

Evidence comes from a clean committed tree (`docs/evidence.md`); tables are generated from the raw files by committed scripts. No host name, user name or home path appears in any file.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` tables 1 and 2; `raw/bundle-verify.log`, `raw/bundle-crds.tsv` | E1 | Ch. 5 §5.6; Appendix C | The Gateway API bundle is pinned by version and SHA-256; a fresh download matched the pin; the bundle holds 10 CRDs (standard channel) |
| `tables.md` tables 3 and 4; `raw/crds-test.tsv`, `raw/crds-selftest.log` | E1 | Appendix B | 12 cases (good bundle, cache, tampered download, wrong version, failed download, usage errors, non-loopback, `--apply`) with their exit codes; 7 deliberate defects of the script, all caught |
| `tables.md` table 5; `raw/render-*.tsv`, `raw/rendered-*/` | E2 | Ch. 5 §5.6; Appendix C | Nine overlays rendered an `Ingress` before and render one `HTTPRoute` each after (host, parent `traefik/gitops-gateway:https`, backend) |
| `tables.md` tables 6 and 7; `raw/static-checks.log`, `raw/static-selftest.log` | E4 | Appendix B | 67 static checks of the route contract, 26 deliberate drifts, all caught |
| `tables.md` tables 8 and 9; `raw/known-failures-*.txt`, `raw/parity-after.txt` | E5 | Ch. 6 methodology | The gate baseline did not grow (33 / 33); the shared files are identical in both repositories |
| `acceptance/tables.md` (table of `routes.csv`), `acceptance/acceptance.log`, `acceptance/screenshots/` | E3 | Ch. 5 §5.9; Ch. 6 | The acceptance test of spec 005 passed on three real KIND clusters (47 checks, 0 failed) with the pinned CRDs installed; nine HTTPRoutes were accepted by the API; no controller had reported a status (the Gateway is spec 006) |
| pull repository `specs/006a-gateway-api-routes/evidence/` (`tables.md`, `root.log`, `screenshots/`) | E6 | Ch. 5 §5.10 | ArgoCD v3.4.16 synced the apps layer with the HTTPRoutes on three real clusters (80 checks, 0 failed); the AppProject allows `HTTPRoute`, the health setting is in effect |
| `screenshots/routes-01.png`, `routes-02.png` | E1, E4 | Appendix B | Terminal rendering of the pin verification and of the tests |
| CI runs (added after the PRs are open): `ci/` | E7 | Appendix B | Hosted CI is green in both repositories |
