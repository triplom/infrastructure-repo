# Screenshots (spec 005, the real workflows on the runner)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `real-01.png`, `real-02.png` | Terminal rendering of `../real.log`, the three phases of the real run (pre-flight, clusters, baseline, `deploy-apps`, the promotion to qa, the production run waiting, the approval, the promotion to prod, the cleanup) | `scripts/evidence/term_shot.py` from the log | by the test itself | none needed: the log holds redacted paths only |
| `real-prod-waiting-01.png` | The production run of `promote-apps.yaml` while it waits: "prod require an approval to start deploying changes", "prod waiting for review", the deployment protection rule of the Environment | the run page, anonymous headless Chromium | between the two phases | the account avatars and the name of the person who started the run were hidden in the page before capture |

The runs themselves are recorded as data: `../ci/run-*/run.json` and `job.log`, `../runs.json`, `../commits.csv`. The images are presentation only.
