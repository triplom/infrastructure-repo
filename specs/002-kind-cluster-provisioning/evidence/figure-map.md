# Figure map: KIND cluster provisioning (spec 002, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never
typed here: each claim refers to a table or file that was generated from raw data. Thesis locations follow the issue "Thesis impact"
(Ch. 5 sections 5.1 and 5.2.1, Appendix A.1 and C.1) and are confirmed when v14 is written (`ws:thesis` issues).

| Artefact | Thesis location | Claim it supports |
|---|---|---|
| `tables.md`, Table 1 (checks per step) | Ch. 5 §5.2.1; Appendix A.1 | Provisioning is verified automatically: creation, idempotency, broken and mismatching clusters, teardown safety, pre-flight refusals, failed-creation cleanup and kubeconfig isolation all pass (Failed column = 0). |
| `tables.md`, Table 2 (elapsed time) | Ch. 5 §5.2.1; Ch. 6 threats to validity | Creating a cluster from zero, re-running on a healthy cluster and tearing down take the times shown; provisioning is the same in both scenarios and is not a treatment difference. |
| `tables.md`, Table 3 (node resources) | Ch. 5 §5.1 | Footprint of nine idle nodes (three clusters, no platform components) on the 4 CPU / 16 GB host. CPU is one snapshot per node (noisy). Memory varies between runs: report a range from several runs, not one value (statistics belong to the harness, spec 010). |
| `tables.md`, Table 4 (host memory and load) | Ch. 5 §5.1; Ch. 6 threats to validity | Memory headroom of the host before, during and after the clusters; teardown returns the host to its starting level. |
| `tables.md`, Table 5 (container IDs) | Appendix A.1 | Idempotency: a re-run and a kubeconfig re-export leave every container unchanged; `--force` replaces only the named cluster. |
| `tables.md`, Table 6 (environment) | Ch. 4 §4.x environment; Appendix A.1 | Exact versions and host of the run (see also `env-manifest.json`); the commit has no modified tracked file. |
| `screenshots/lifecycle-01.png` to `lifecycle-03.png` | Appendix A.1 (figure: output of the provisioning test) | Terminal rendering of `lifecycle.log`; the log is the evidence, the images are presentation. |
| `screenshots/ci-run-01.png`, `ci/run.json`, `tables.md` Table 7 | Ch. 5 §5.2.1 (CI); Appendix A.1 | The same lifecycle test passes on a GitHub-hosted runner within the time shown (Table 7). The CI run tested commit `32bed96` (code identical to the evidence commit; later commits add only evidence files and evidence tooling). The hosted runner's node memory is lower than on the local host (see `ci/kind-lifecycle.log`, `MEASURE`): footprints are not comparable across hosts. |
| `ci/kind-lifecycle.log` | Appendix A.1 (cited, not printed) | Job log of that CI run; secrets are masked by GitHub and the file was scanned before committing. |
| `screenshots/README.md` | Appendix E | What each image shows, where it came from, when and with which redactions. |
| `lifecycle.log` | Appendix A.1 (cited, not printed) | Complete transcript including every check. |
| `checks.tsv`, `timings.csv`, `resources.csv`, `host.csv`, `containers.tsv` | Data availability statement (Ch. 4; Appendix E) | Raw data behind Tables 1 to 5. |
| `env-manifest.json` | Ch. 4 §4.x environment | Host, Docker, tool versions, pins and commit of the run. |
| `../../../docs/kind-clusters.md` (port plan table) | Appendix C.1 | Replaces the v13 port table: names, contexts, API ports, NodePorts and ingress host ports, checked against the configs. |
| `../../../docs/versions.md` | Appendix A.1 (versions table) | One Kubernetes version (not 1.29, 1.30 and 1.32) and every pinned tool; generated from `versions.env`. |
| `SHA256SUMS` | Appendix E | Integrity of the evidence files. |

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make kind-evidence OTHER=<path of the other scenario repository>
sha256sum -c specs/002-kind-cluster-provisioning/evidence/SHA256SUMS   # same files; timings and memory vary slightly between runs
```
