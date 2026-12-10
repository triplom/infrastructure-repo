# Figure map: self-hosted runner and credentials (spec 004, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data. Thesis locations
follow the issue "Thesis impact" (Ch. 6 §6.1.2 test environment, Appendix A.3 and B.11, threats to validity) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E9) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `decommission.md`, `isolation-old-runner-account.csv` | E8 | Ch. 6 threats to validity (disclosure) | The previous runner ran under the owner's account with Docker and AKS credentials in reach on a public repository, was never used by a workflow of the repository, and was removed; the same test run as that account fails 11 of 19 checks |
| `tables.md`, hardening table; `unit-security.txt`, `unit-verify.txt` | E1 | Ch. 6 §6.1.2; Appendix A.3 | The service unit confines the runner (no privileges, no home, writes only in its directory); systemd rates it 2.9 (OK) |
| `isolation-gh-runner.csv` (host, after the install) | E1 | Ch. 6 §6.1.2; Appendix A.3 | **Pending the host install.** The runner user can do none of the five forbidden things and the one allowed thing |
| `tables.md`, checks and drift tables; `checks.tsv`, `static-checks.log`, `self-test.log` | E5 | Appendix A.3 | The rules (hardening, pins, workflow triggers, hosted jobs without a kubeconfig, no credential files in the tree) cannot drift silently: each of the drifts is detected |
| `tables.md`, container test steps; `container-test.log` | E6 | Appendix B.11 | The setup, publish and teardown logic is reproducible: a wrong checksum is refused before anything is created, the user and directory modes are as designed, registration uses the right flags and the token only in the call, teardown removes only what setup created |
| `token-defaults-before.jsonl`, `token-defaults-after.jsonl`, `settings-*.json` (host) | E7 | Appendix A.3; Ch. 6 threats to validity | Default workflow token `write` -> `read` and no PR approval by workflows on both repositories; the fork approval policy and the registered runners |
| `environments.json` (host), `ci/runner-smoke-*` (host) | E2, E3 | Ch. 5; Appendix B.11 | **Pending the host install.** The Environments, the prod reviewer and the main-only policy; the smoke workflow reaches each cluster only from the runner; prod waits for the owner |
| `ci/runner-smoke-*/job.log`, hosted negative job (host) | E4 | Ch. 6 threats to validity | **Pending the host install.** A hosted job has no kubeconfig and no route to a cluster |
| `screenshots/*.png`, `runner-evidence.log` | E9 | Appendix B (cited, not printed) | Terminal rendering and transcript of the evidence run; CI runs |
| `env-manifest.json` | E9 | Ch. 4 §4.x environment | Host, tool versions, pins and commit of the run |
| `../../../docs/runner.md`, `../../../runner/` | - | Appendix A.3; Ch. 5 | The design, the layout on the host and the operating rules |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows and where it came from; integrity of the evidence files |

## Reproduce

```bash
git checkout <commit in env-manifest.json>
runner/tests/runner-evidence.sh --evidence specs/004-runner-and-credentials/evidence --other <path of the pull repository>   # needs Docker and internet; about 2 minutes
sha256sum -c specs/004-runner-and-credentials/evidence/SHA256SUMS
```
