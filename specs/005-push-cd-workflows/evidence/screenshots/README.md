# Screenshots (spec 005, infrastructure-repo)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `acceptance-01.png`, `acceptance-02.png` | Terminal rendering of `../acceptance.log`, the complete acceptance test on three clusters (baseline apply, idempotence, negative tests, the promotions dev to qa to prod with commit and push, refused promotions, Git ahead of the cluster and the re-run) | `scripts/evidence/term_shot.py` from the log | by the test itself | none needed: the log holds redacted paths only |
| `ci-cd-checks-01.png` | The workflow `cd-checks.yaml` on a GitHub-hosted runner: static checks, stub test, their self-tests and the acceptance test on one KIND cluster, green | the run page, anonymous headless Chromium | see `../ci/cd-checks/run.json` | the account avatar and the name of the person who opened the pull request were hidden in the page before capture |

The images are presentation only; the evidence is the text and data they were made from.
