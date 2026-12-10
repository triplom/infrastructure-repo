# Figure map: self-hosted runner and credentials (spec 004, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data. Thesis locations
follow the issue "Thesis impact" (Ch. 6 §6.1.2 test environment, Appendix A.3 and B.11, threats to validity) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E9) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `decommission.md`, `isolation-old-runner-account.csv` | E8 | Ch. 6 threats to validity (disclosure) | The previous runner ran under the owner's account with Docker and AKS credentials in reach on a public repository, was never used by a workflow of the repository, and was removed; the same test run as that account fails 11 of 19 checks |
| `tables.md`, hardening table; `unit-security.txt`, `unit-verify.txt` | E1 | Ch. 6 §6.1.2; Appendix A.3 | The service unit confines the runner (no privileges, no home, writes only in its directory); systemd rates it 2.9 (OK) |
| `tables.md`, isolation tables; `isolation-gh-runner.csv`, `isolation-old-runner-account.csv`, `ci/smoke-dev-reach/job.log` | E1 | Ch. 6 §6.1.2; Appendix A.3 | On the real host the runner user fails none of the 19 checks (Docker, sudo, the owner's home and kubeconfig, `/etc`, `/srv` denied; its own directory and the published kubeconfigs allowed); the same test as the owner's account (the old runner) fails 11. Inside the real service sandbox the test passes 16 of 16, including "no directory visible below /home" |
| `tables.md`, checks and drift tables; `checks.tsv`, `static-checks.log`, `self-test.log` | E5 | Appendix A.3 | The rules (hardening, pins, workflow triggers, hosted jobs without a kubeconfig, no credential files in the tree) cannot drift silently: each of the drifts is detected |
| `tables.md`, container test steps; `container-test.log` | E6 | Appendix B.11 | The setup, publish and teardown logic is reproducible: a wrong checksum is refused before anything is created, the user and directory modes are as designed, registration uses the right flags and the token only in the call, teardown removes only what setup created |
| `token-defaults-before.jsonl`, `token-defaults-after.jsonl`, `settings-*.json` (host) | E7 | Appendix A.3; Ch. 6 threats to validity | Default workflow token `write` -> `read` and no PR approval by workflows on both repositories; the fork approval policy and the registered runners |
| `tables.md`, environments and runs tables; `environments.json`, `ci/smoke-dev-reach/`, `ci/smoke-branch-policy/` | E2, E3 | Ch. 5; Appendix B.11 | The three Environments exist (prod: one required reviewer; qa and prod: `main` only). The smoke job for `dev` ran on `kind-runner` (`self-hosted, linux, kind`) and listed the 3 nodes of `dev-cluster` Ready through the published kubeconfig; asked for qa and prod from a non-`main` branch, GitHub refused both before assigning a runner (0 steps). From `main` (run 48551649745): `dev`, `qa` and `prod` each reached from `kind-runner` (3 of 3 nodes Ready; isolation 16 of 16 in each job); `prod` stopped at the environment gate until the owner approved (`ci/smoke-main-approval/`, `screenshots/ci-runner-smoke-main-*.png`). The 27 minute duration of that run is waiting time for the approval, not a measurement |
| `ci/smoke-dev-hosted/job.log`, `ci/smoke-main-hosted/job.log` | E4 | Ch. 6 threats to validity | A hosted job has no kubeconfig, no `/srv/gh-runner` and nothing listening on the three KIND API ports |
| `screenshots/*.png`, `runner-evidence.log` | E9 | Appendix B (cited, not printed) | Terminal rendering and transcript of the evidence run; CI runs |
| `env-manifest.json` | E9 | Ch. 4 §4.x environment | Host, tool versions, pins and commit of the run |
| `../../../docs/runner.md`, `../../../runner/` | - | Appendix A.3; Ch. 5 | The design, the layout on the host and the operating rules |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows and where it came from; integrity of the evidence files |

## Method notes
- A workflow can be dispatched by hand only once its file is on the default branch, so the first smoke test was run before the merge from a **throw-away branch** with a push-triggered copy (deleted afterwards, never merged; the rule "no self-hosted job on a pull request" is not broken by it). Its runs are 48547422093 (dev) and 48547619134 (dev, qa, prod; qa and prod refused). After the merge the real workflow ran from `main`: run 48551649745 (dev, qa, prod).
- The host name that a self-hosted runner prints in `Set up job` was redacted from the job logs; `collect-ci-run.sh` now does this itself (triplom/infrastructure-repo-argocd#49).

## Reproduce

```bash
git checkout <commit in env-manifest.json>
runner/tests/runner-evidence.sh --evidence specs/004-runner-and-credentials/evidence --other <path of the pull repository>   # needs Docker and internet; about 2 minutes
sha256sum -c specs/004-runner-and-credentials/evidence/SHA256SUMS
```
