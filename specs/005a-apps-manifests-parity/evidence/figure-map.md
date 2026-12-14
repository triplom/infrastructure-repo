# Figure map: application manifests and parity (spec 005a, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations are proposals confirmed when v14 is written (`ws:thesis` issues in the pull repository). The evidence plan (E1 to E5) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md` table 1; `raw/parity-before.txt`, `raw/parity-after.txt` | E1 | Ch. 4 §4.2; Ch. 6 threats to validity | Before this spec the application manifests of the two scenarios differed in 42 files (every file of app1 and app2, and php-web-app missing here); after it nothing differs except image tags |
| `tables.md` table 2 (render); `raw/render-{before,after}.tsv`, `raw/rendered-after/` | E2 | Ch. 5 §5.3; Appendix A | None of the six app1/app2 overlays built before; all nine overlays build now and reference only listed `ghcr.io/triplom/<image>:sha-<7 hex>` images |
| `tables.md` baseline table; `raw/known-failures-{before,after}.txt` | E3 | Ch. 6 methodology (quality gates) | The 12 P-16 failures and 10 P-17 failures are gone and no new one was added (the ratchet only deletes) |
| `tables.md` self-test and mutation tables; `raw/parity-selftest.txt`, `raw/parity-mutations.txt` | E4 | Appendix B | The tag mask hides nothing but the value of a tag (a different namespace, patch or extra file is a difference); three deliberate defects of the mask are caught |
| `ci/quality-gates/` (`run.json`, `job.log`), `screenshots/ci-quality-gates-01.png` | E5 | Appendix B | The gates (0 unexpected failures, 41 known), the KIND smoke over all manifest directories, the KIND lifecycle and the parity self-test pass on a GitHub-hosted runner |
| `../../../docs/parity.md` | - | Ch. 3 or Ch. 6 (how parity is enforced) | What may differ between the scenarios (image tags) and how it is checked |
| `env-manifest.json`, `SHA256SUMS` | E1 | Ch. 4 §4.x environment; Appendix E | Tool versions, pins and the commits of both repositories; integrity of the files |

## Notes
- "Before" is the tree of the revision recorded in the command below (`git archive`), compared with the same new rule; the pull repository was at the commit recorded in `env-manifest.json` (its `other` entry), carrying the identical parity script and list.
- The comparison of the two repositories cannot run in CI (one repository per job); it is part of this evidence run and of the validation matrix (spec 013).
- Applying the manifests to a cluster is spec 005's evidence, not this one's.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
scripts/ci/install-tools.sh smoke
scripts/parity/apps-evidence.sh --other <pull repository, same parity script and list> --before afa7cf8
(cd specs/005a-apps-manifests-parity/evidence && sha256sum -c SHA256SUMS)
```
