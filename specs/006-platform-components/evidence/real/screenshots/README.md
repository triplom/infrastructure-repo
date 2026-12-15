# Screenshots (spec 006, the real workflow runs)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `real-01.png`, `real-02.png` | Terminal rendering of `../real.log`: pre-flight, the merge-triggered run, dev, dev again, qa, the production run waiting, the approval, prod, the cleanup | `scripts/evidence/term_shot.py` from the log | none needed: the log holds redacted paths only |
| `real-platform-prod-waiting-01.png` | The production run of `deploy-infrastructure.yaml` while it waits: "prod require an approval to start deploying changes", "prod waiting for review" | the run page, anonymous headless Chromium | the account avatars and the name of the person who started the run were hidden before capture; the page is cut above the list of reviewers |

The runs themselves are recorded as data: `../ci/run-*/run.json` and `job.log`, `../runs.json`, `../state.csv`, `../idempotence.csv`. The images are presentation only.
