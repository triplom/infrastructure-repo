# Figure map (spec 006): evidence to thesis location

Evidence comes from a clean committed tree (`docs/evidence.md`); tables are generated from raw data by committed scripts. No host name, user name or home path appears in any file.
All files are under `acceptance/` unless stated otherwise.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` (charts table); `charts.tsv`, `raw/index-*.txt`, `raw/chart-*.txt` | E1 | Ch. 5 §5.6; Appendix C.3 | Both charts are pinned by SHA-256; a fresh download equals the pin and the digest the repository publishes (cert-manager v1.20.5, Traefik chart 42.4.3 = Traefik v3.7.20) |
| `tables.md` (platform stub test and its self-test); `raw/platform-stub-report.json`, `raw/platform-stub-selftest.log` | E2 | Appendix B | 23 cases without a cluster (every refusal, the order of the steps, a chart that does not match its pin, every failure, a second run); 13 deliberate defects of the script, all caught |
| `tables.md` (static properties and self-test); `raw/static-checks.log`, `raw/static-selftest.log` | E3 | Appendix B | The pins, values, issuers, Gateway, overlays, workflow and the removal of ingress-nginx are checked; 89 deliberate drifts, all caught |
| `tables.md` (platform, sequence, idempotence); `platform.csv`, `sequence.csv`, `idempotence.csv` | E4 | Ch. 5 §5.6; Ch. 6 | `apply-platform.sh` on three real clusters: cert-manager and Traefik `deployed` in each; about 54 s for a first run, about 13 s for a repeat that changes nothing (the same pods and the same CA) |
| `tables.md` (HTTPS table, routes table); `https.csv`, `routes.csv` | E5 | Ch. 5 §5.6; Figure "an application over HTTPS" | 9 of 9 applications answer 200 over HTTPS with a certificate verified against the cluster's own CA (issuer `CN=gitops-local-ca`), the plain port answers 301 to HTTPS on the environment's host port, an unknown host gets 404; 9 of 9 HTTPRoutes `Accepted` and `ResolvedRefs` by Traefik (none had a status before the platform: spec 006a) |
| `tables.md` (negative tests); `negative.csv` | E6 | Ch. 6 | A chart that does not match its pin (exit 1, nothing installed), a dirty tree, an unpublished commit and the wrong kubeconfig (exit 2) each leave the platform exactly as it was (Helm revisions and pods) |
| `acceptance.log`, `checks.tsv`, `screenshots/acceptance-*.png` | E4 to E6 | Appendix B | 76 checks, 0 failed, on three real KIND clusters |
| *evidence PR after the merge*: `real/` | E7 | Ch. 5 §5.9; Ch. 6 | The real `deploy-infrastructure` runs from `main` on the runner (the owner approves prod) |
| CI runs: `ci/`, `screenshots/ci-cd-checks-01.png` | E8 | Appendix B | Hosted CI green (cd-checks includes the platform install, the HTTPS probe and the platform refusals on one hosted KIND cluster) |
