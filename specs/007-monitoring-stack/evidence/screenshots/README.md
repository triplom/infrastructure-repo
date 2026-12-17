# Screenshots (spec 007)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `ci-cd-checks-01.png` | The hosted `cd-checks` run of this pull request (the acceptance test on a throw-away KIND cluster, now with the monitoring stack, Prometheus scraping the applications and Grafana over HTTPS): Success | the run page of GitHub Actions | the avatar and the author's name are hidden; the public handle in the URL path stays |

The terminal screenshots of the acceptance test on three real clusters are in `acceptance/screenshots/`. The runs themselves are recorded as data: `ci/*/run.json`. A screenshot of the Grafana dashboards of a real cluster is produced with the real runs of `deploy-monitoring` (evidence PR after the merge).

The Grafana dashboards of a real cluster are in `../real/screenshots/` (`real-grafana-gitops-apps.png`, `real-grafana-cluster-resources.png`): taken in the dev cluster of the real runs after the applications app1 and app2 were applied from `main` and had received traffic, through `scripts/cd/tests/grafana_window.py` (a loopback-only window that adds the login itself: no password passed through a terminal or a browser session). The avatar in the top right is Grafana's default. `grafana_window.py` was fixed after use (its threads no longer keep the process alive after the stop); the fix does not touch what was measured.
