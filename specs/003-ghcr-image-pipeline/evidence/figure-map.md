# Figure map: GHCR image pipeline (spec 003, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim
refers to a table or file generated from raw data. Thesis locations follow the issue "Thesis impact" (Ch. 5 §5.2.1.3, Appendix A.4 and B, app set in Ch. 4 to 6)
and are confirmed when v14 is written (`ws:thesis` issues).

| Artefact | Thesis location | Claim it supports |
|---|---|---|
| `tables.md`, tag derivation table | Ch. 4 (same applications in both scenarios); Appendix A.4 | The tag is a content address (Git tree hash of the source directory); identical sources in both repositories give identical tags, so both scenarios deploy the same image. |
| `tables.md`, registry facts table | Ch. 5 §5.2.1.3; Appendix A.4 | The four images exist in GHCR as public packages with the tags above; compressed size, layer count, non-root user and the repository that built them. |
| `tables.md`, local rebuild and smoke tables | Appendix B (build jobs); Ch. 5 §5.2.1.3 | Cost of the build stage on the host; every image is started and checked (endpoints, non-root) before it can be published. |
| `tables.md`, public pull table | Ch. 5 §5.2.1.3 | Every image pulls with an empty Docker configuration: no credential is needed to deploy. |
| `tables.md`, cluster pull and negative tables | Ch. 5 §5.2.1.3; Ch. 6 fault scenario "bad image" | Pods in dev, qa and prod pull each image without a pull secret (pull time from the kubelet event, time to Ready); a tag that does not exist ends in `ErrImagePull`, then `ImagePullBackOff`, and never becomes Ready. |
| `tables.md`, CI runs table; `ci/*/run.json` | Appendix B; Ch. 5 §5.2.1.3 | The build workflow on GitHub-hosted runners: pull request (build and test only), the publishing run, the other repository's run that reuses everything, and the run with a broken image that publishes nothing. |
| `tables.md`, same-image-in-both-scenarios table; `ci/publish-*/images.json`, `ci/reuse-*/images.json` | Ch. 4; Ch. 6 threats to validity | The second repository found every tag already published and reused the digest: both scenarios deploy bit-identical images. |
| `tables.md`, checks table; `checks.tsv`, `static-checks.log`, `self-test.log`, `build-flow.log` | Appendix A.4 | Pins, contract and overlays cannot drift (deliberate drifts are detected); the build flow (reuse, new tag, broken image, overwrite refusal, unreachable registry) behaves as specified against a local registry. |
| `screenshots/images-evidence-*.png` | Appendix A.4 (figure: output of the image evidence run) | Terminal rendering of `images-evidence.log`; the log is the evidence, the images are presentation. |
| `screenshots/ghcr-*.png`, `screenshots/ci-*.png` | Ch. 5 §5.2.1.3 (figures) | The GHCR package pages (public, `sha-` tags) and the Actions runs, as an anonymous visitor sees them. |
| `images-evidence.log`, `plan.log`, `public-pull.log`, `cluster-pull.log`, `parity.txt` | Appendix A.4 (cited, not printed) | Complete transcripts of the steps. |
| `tags.tsv`, `registry-facts.jsonl`, `build/images.json`, `build/smoke.log`, `cluster-pull*.csv`, `checks.tsv` | Data availability statement (Ch. 4; Appendix E) | Raw data behind the tables. |
| `env-manifest.json` | Ch. 4 §4.x environment | Host, Docker, tool versions, pins and commit of the run. |
| `../../../docs/app-contract.md` | Ch. 4 (the applications); Appendix A.4 | The interface of the four images (ports, endpoints, variables, probes, user). |
| `../../../docs/images.md`, `../../../docs/versions.md` | Appendix A.4 (versions table) | How tags are derived and why an existing tag is never rebuilt; base image digests and dependency pins (generated). |
| `screenshots/README.md`, `SHA256SUMS` | Appendix E | What each image shows, where it came from, when and with which redactions; integrity of the evidence files. |

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make images-evidence OTHER=<path of the other scenario repository>      # needs the images published (docs/images.md)
sha256sum -c specs/003-ghcr-image-pipeline/evidence/SHA256SUMS    # same files; timings vary slightly between runs
```
