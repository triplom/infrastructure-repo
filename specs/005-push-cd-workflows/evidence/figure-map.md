# Figure map: push CD of the applications (spec 005, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations are proposals confirmed when v14 is written (`ws:thesis` issues in the pull repository). The evidence plan (E1 to E8) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md` tables 1 and 2; `raw/stub-report.json`, `raw/stub-selftest.log` | E1 | Ch. 5 §5.2 to §5.5; Appendix B.1 to B.4 | The order of the calls of the push pipeline (validate every application, then apply, then wait) and every refusal (dirty tree, unpublished commit, mutable or foreign image, wrong or non-loopback cluster) happen before any call that changes a cluster; nine deliberate defects of the scripts are caught |
| `tables.md` table 7 (running); `running.csv`, `sequence.csv` (table 6) | E2 | Ch. 5 §5.9; Ch. 6 §6.1.2 | After the apply of a published commit, and after each promotion (commit, push, apply), the target cluster runs the registry's digest of the tag Git says; the other clusters did not move; the three overlays and the three digests agree at the end |
| `tables.md` table 8; `negative.csv`, `raw/apply-bad-tag.log` | E3 | Appendix B.1 to B.4; Ch. 6 threats to validity | Every failure is loud with its documented exit code; failures before the apply leave the cluster specification unchanged; a tag that does not exist ends in a rollout timeout that fails the job |
| `tables.md` table 9; `recovery.csv`, `raw/recovery-*.log` | E4 | Ch. 5 §5.8.7; Ch. 6 threats to validity | The failure model of push CD: the promotion commit is pushed, the apply cannot reach the cluster (Git is ahead), a re-run finds nothing to promote and converges |
| `tables.md` tables 3 and 4; `raw/static-checks.log`, `raw/static-selftest.log` | E5 | Ch. 5 §5.2; Ch. 6 threats to validity | The two workflows run on the self-hosted runner in Environments, have minimal permissions, a timeout and a concurrency group, no simulation mode, no masked failure, no context switch, no kubeconfig on a hosted job, no automatic promotion trigger; each property has a deliberate drift that is caught |
| `real/tables.md` (tables 1 to 6); `real/runs.json`, `real/commits.csv`, `real/running.csv`, `real/ci/run-*/`, `real/settings-*.json`, `real/screenshots/` | E6 | Ch. 5 §5.9; Ch. 6 §6.1.2 | The REAL workflows dispatched from `main` and run on the self-hosted runner: `deploy-apps` applied the baseline commit and passed the digest check; `promote-apps` dev to qa (Environment qa) and qa to prod (Environment prod, **approved by the owner in the Actions UI**) each made one commit by the workflow token that changes exactly one overlay (two lines), pushed it, applied that commit and waited for the rollouts; every cluster ended on the registry digest of the promoted tag; the Environments were unchanged; the promotions restored the overlays of `main` |
| `ci/`, `screenshots/ci-cd-checks-01.png` | E8 | Appendix B | The static checks, the stub test with their self-tests and the acceptance test on one KIND cluster pass on a GitHub-hosted runner |
| `../../../docs/cd.md`, `../../../docs/decisions/005-push-cd.md` | E7 | Ch. 5; Ch. 6 threats to validity | What the push pipelines do and do not do (no reconciliation, no pruning), why a direct commit after approval, the failure model |
| `acceptance.log`, `screenshots/acceptance-*.png`, `checks.tsv` (table 5) | E8 | Appendix B (cited, not printed) | Terminal rendering and complete transcript of the acceptance test on three clusters |
| `env-manifest.json`, `SHA256SUMS`, `screenshots/README.md` | - | Appendix E | Tool versions, pins and commits of the run; integrity; what each image shows |

## Notes
- The clusters are throw-away KIND clusters created for the run and removed at its end; `origin` is a **local bare repository**, so no GitHub state is touched. Images come from GHCR (public) and the registry digests are read from GHCR.
- The baseline is a real older release of `app2` (`sha-9422a87`, built in 2025, healthy) in `qa` and `prod`, with the current tag in `dev`: no image was built and no tag invented.
- `apply-env.sh` creates the namespace `<app>-<env>` when missing; the apps' `ServiceMonitor` needs a CRD that the monitoring stack will install (spec 007): the tests install the same stub the pull repository uses (`scripts/cd/tests/fixtures/servicemonitor-crd.yaml`).
- **The real run (`real/`) took two attempts**: the first showed `deploy-apps` and the promotion to qa working on the runner and was then aborted by its own harness (a log check anchored at the start of a line failed because job-log lines carry a prefix; the harness restored `main` with a commit, removed the clusters and the published kubeconfigs, and the waiting production run was cancelled by hand); the second, kept, passed. The history of `main` therefore carries the baseline, bot and restore commits of both attempts (the overlays of `main` are exactly what they were before).
- Two earlier evidence runs of this test were discarded and replaced: the first because a refusal message carried a home path (evidence rule 3; fixed), the second only for wording.
- Not covered here (stated limits): continuous reconciliation and pruning do not exist in push CD (`docs/cd.md`); the real runner and Environments are exercised after the merge.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
scripts/ci/install-tools.sh all
scripts/cd/tests/acceptance.sh --all --evidence specs/005-push-cd-workflows/evidence --other <pull repository>      # about 35 minutes; three throw-away KIND clusters, GHCR
(cd specs/005-push-cd-workflows/evidence && sha256sum -c SHA256SUMS)
```
