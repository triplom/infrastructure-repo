# Screenshots (spec 006)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `ci-cd-checks-01.png` | The hosted `cd-checks` run of this pull request (acceptance test on a throw-away KIND cluster, now with the platform, HTTPS and the platform refusals): Success | the run page, anonymous headless Chromium | the account avatar and the name of the person who triggered the run were hidden before capture |

The terminal screenshots of the acceptance test on three real clusters are in `acceptance/screenshots/`. The runs themselves are recorded as data: `ci/*/run.json`.
