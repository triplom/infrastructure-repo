# Screenshots (spec 006a)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `routes-01.png`, `routes-02.png` | Terminal rendering of the verified bundle download, the 12 cases of the script test and the self-tests | `scripts/evidence/term_shot.py` from the raw logs | none needed (paths are redacted in the logs) |
| `ci-cd-checks-01.png` | The hosted `cd-checks` run of this pull request (acceptance test on a throw-away KIND cluster): Success | the run page, anonymous headless Chromium | the account avatar and the name of the person who triggered the run were hidden before capture |

The runs themselves are recorded as data: `ci/*/run.json`. The images are presentation only. The terminal screenshots of the acceptance test on three clusters are in `acceptance/screenshots/`.
