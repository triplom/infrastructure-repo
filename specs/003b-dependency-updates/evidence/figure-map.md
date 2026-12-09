# Figure map: automated dependency updates (spec 003b, infrastructure-repo)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations follow the issue "Thesis impact" (Appendix A.4 maintenance of pins, Appendix B, threats to validity in Ch. 6) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E4) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md`, coverage table; `coverage.tsv` | E1 | Appendix A.4 | Every Dockerfile, requirements file and the workflows of the standard app set is covered by a Dependabot entry |
| `tables.md`, update policy table; `../../../.github/dependabot.yml` | E1 | Appendix A.4 | Weekly, grouped, 7-day cooldown, label `deps`, Conventional Commit prefixes |
| `tables.md`, checks table; `checks.tsv`, `static-checks.log`, `self-test.log` | E2 | Appendix A.4 | The coverage cannot drift silently: each of eight deliberate drifts is detected |
| `tables.md`, fix-up rehearsal table; `fixup-rehearsal.log` | E2 | Appendix A.4 | A base image update makes the generated versions table out of date (the gate fails) and the documented command repairs it |
| `tables.md`, schema validation table; `schema-validation.json` | E2 | Appendix A.4 | `dependabot.yml` is valid against the published schema |
| `tables.md`, security settings table; `repo-settings-before.json`, `repo-settings.json` | E3 | Appendix A.4; Ch. 6 threats to validity | Dependabot alerts and security updates were disabled before this spec and are enabled in both repositories after it |
| `tables.md`, pull request table; `dependabot-prs.json`, `ci/`, `screenshots/dependabot-pr-*.png` | E4 | Appendix A.4; Appendix B | **Collected after the merge** (Dependabot runs only from the default branch): an update arrives as a pull request checked by CI |
| `screenshots/deps-evidence-*.png`, `deps-evidence.log`, `parity.txt` | E2 | Appendix A.4 (cited, not printed) | Terminal rendering and complete transcript of the run; parity of the shared files |
| `env-manifest.json` | E2 | Ch. 4 §4.x environment | Host, tool versions, pins and commit of the run |
| `../../../docs/images.md` (section "Keeping the pins current") | - | Appendix A.4 | The maintenance policy: what is automated, what is manual and why, merge in both repositories, frozen inputs for experiments |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows and where it came from; integrity of the evidence files |

## Reproduce

```bash
git checkout <commit in env-manifest.json>
make deps-evidence OTHER=<path of the other scenario repository>      # needs gh with the repo scope (settings are read)
sha256sum -c specs/003b-dependency-updates/evidence/SHA256SUMS      # same files; the capture time of the settings differs between runs
```
