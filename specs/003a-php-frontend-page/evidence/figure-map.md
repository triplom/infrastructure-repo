# Figure map: PHP demo front page (spec 003a, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file
generated from raw data. Thesis locations follow the issue "Thesis impact" (Ch. 4 the demo application; Ch. 5 §5.2.1.3; Appendix A.4 and B; Ch. 6) and are confirmed when v14 is
written (`ws:thesis` issues). The evidence plan (E1 to E5) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `screenshots/php-page-kind-{dev,qa,prod}-01.png` | E1, E2 | Ch. 4 (the demo application, figure); Ch. 6 | The demo page, served from the published image pair in a KIND pod, shows app name, image version (tag), environment and pod; dev, qa and prod differ only by the environment given to the pod |
| `tables.md`, table "The PHP demo app as ONE pod with two containers"; `cluster-pull-page.csv` | E2 | Ch. 5 §5.2.1.3; Ch. 6 | The pair works as one pod in each of dev, qa and prod: seconds to Ready, page fetched through the pod (HTTP 200, seconds), the page shows the image tag and the environment, `/api/info` reports the same version |
| `tables.md`, smoke table; `build/smoke.log`; `checks.tsv` | E3 | Appendix A.4 | The page, the JSON, the 404 path and the non-root users are checked before an image can be published |
| `tables.md`, registry facts and same-image-in-both-scenarios tables; `registry-facts.jsonl`; `tags.tsv` | E4 | Ch. 4; Appendix A.4; Ch. 6 threats to validity | The new fpm tag `sha-74e7a95` is public and has the same digest in both repositories; the nginx image is unchanged and reused |
| `tables.md`, CI runs table; `ci/*/run.json`, `ci/*/job.log`, `ci/*/images.json` | E5 | Appendix B | The pull request build (no publish), the publishing run, and the other repository's run that reuses the digest; the cluster test of the pair pod ran on GitHub-hosted runners too (`CPAGE` lines in `ci/publish-push/job.log`) |
| `screenshots/ghcr-php-web-app-fpm-01.png`, `screenshots/ci-*.png` | E5 | Ch. 5 §5.2.1.3 (figures) | The GHCR package page (public, new `sha-` tag) and the Actions runs, as an anonymous visitor sees them |
| `screenshots/images-evidence-*.png` | E5 | Appendix A.4 (figure: output of the evidence run) | Terminal rendering of `images-evidence.log`; the log is the evidence, the images are presentation |
| `images-evidence.log`, `plan.log`, `public-pull.log`, `cluster-pull.log`, `parity.txt` | E5 | Appendix A.4 (cited, not printed) | Complete transcripts of the steps |
| `tags.tsv`, `registry-facts.jsonl`, `build/images.json`, `build/smoke.log`, `cluster-pull*.csv`, `checks.tsv` | E3 to E5 | Data availability statement (Ch. 4; Appendix E) | Raw data behind the tables |
| `env-manifest.json` | E5 | Ch. 4 §4.x environment | Host, Docker, tool versions, pins and commit of the run |
| `../../../docs/app-contract.md`, `../../../docs/images.md` | E3 | Ch. 4 (the applications); Appendix A.4 | The endpoint table of the page and the JSON; how to see the page |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows, where it came from, when and with which redactions; integrity of the evidence files |

## Deviation from the plan
E1 planned a second screenshot of "two different versions". The stand-in tag of spec 003 answers JSON at `/` (it has no page), so a page with two versions cannot exist before the delivery
specs roll a change out. The visible before/after of a rollout is recorded by specs 004 to 007, which use this page as their check. Here E1 shows the page for three environments.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make images-evidence EVIDENCE_DIR=specs/003a-php-frontend-page/evidence OTHER=<path of the other scenario repository>      # needs the images published (docs/images.md)
sha256sum -c specs/003a-php-frontend-page/evidence/SHA256SUMS    # same files; timings vary slightly between runs
```
