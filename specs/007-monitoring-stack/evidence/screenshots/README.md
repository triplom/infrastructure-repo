# Screenshots (spec 007)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `ci-cd-checks-01.png` | The hosted `cd-checks` run of this pull request (the acceptance test on a throw-away KIND cluster, now with the monitoring stack, Prometheus scraping the applications and Grafana over HTTPS): Success | the run page of GitHub Actions | the avatar and the author's name are hidden; the public handle in the URL path stays |

The terminal screenshots of the acceptance test on three real clusters are in `acceptance/screenshots/`. The runs themselves are recorded as data: `ci/*/run.json`. A screenshot of the Grafana dashboards of a real cluster is produced with the real runs of `deploy-monitoring` (evidence PR after the merge).
