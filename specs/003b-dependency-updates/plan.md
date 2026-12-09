# Implementation Plan: Automated dependency updates (infrastructure-repo)

**Branch**: `003b-dependency-updates` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

## Summary
One `dependabot.yml` for the three ecosystems that carry pins in this repository, a drift check in the existing image static checks (so the file cannot go stale), the repository security
settings, and the policy in `docs/images.md`. No change to images, tags or workflows.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: every pin source, its Dependabot ecosystem and directory, covered yes/no | `static_checks.py --coverage` | Appendix A.4 (maintenance of pins) | Every Dockerfile, requirements file and the workflows are covered |
| E2 | Logs: static checks and self-test (each drift detected) | `scripts/images/static-checks.sh`, `--self-test` | Appendix A.4 | The coverage cannot drift silently |
| E3 | JSON: security settings of both repositories before and after | `gh api repos/...` | Appendix A.4; threats to validity | Alerts and security updates are on |
| E4 | One real Dependabot pull request: page screenshot, `run.json`, CI jobs | `collect-ci-run.sh`, headless browser | Appendix A.4; Appendix B | An update arrives as a reviewable PR checked by CI (collected after the merge: Dependabot only runs from the default branch) |

## Technical Context
YAML, Python 3 stdlib + PyYAML (already used by the static checks), Bash. No new dependency.

## Constitution Check
I pinning (this feature keeps pins current; `versions.env` stays manual by design); II identical files in both repositories, update PRs merged in both or neither; III updates are Git changes reviewed by the owner;
IV the check fails loudly; V no token, no secret (Dependabot uses the repository's own integration); VI the drift check has a self-test; VII evidence from generated files;
VIII no renamed identifier; IX nothing touches a cluster. No violations.

## Design decisions
- **D1 Schedule.** Weekly (Monday), grouped per ecosystem and directory, at most 10 open pull requests: a predictable review slot, no daily noise.
- **D2 Cooldown.** 7 days for version updates (documented default is 3): a fresh release is not adopted before the community has seen it (supply-chain caution). Security updates ignore the cooldown.
- **D3 Explicit directories.** Listed one by one, not by glob, so the checker can compare the list with the repository and a typo is a failure, not a silent no-op.
- **D4 Not automated, on purpose.** `versions.env` (kind, `kindest/node`, kubectl, kustomize, gitleaks, test registry) defines the experiment environment; changing it is a thesis decision with an issue, not a bot update. `apps/external-app*` are not built.
- **D5 Parity.** Dependabot runs in both repositories; an update is merged in both or in neither. Alternative considered: Dependabot in one repository and a sync script; rejected as more code for the same review effort.
- **D6 `docs/versions.md` fix-up.** The generated document follows the Dockerfiles, so a base image pull request needs `scripts/gen-versions-doc.sh` and a commit on its branch. A workflow with write access on a bot pull request was rejected (privileged code on untrusted input); one documented command is cheaper than that risk.
- **D7 Commit style.** `chore(deps)` and `ci(deps)` prefixes keep Conventional Commits; the label is `deps`.

## Files
```
.github/dependabot.yml  scripts/images/static_checks.py  scripts/parity-files.txt  docs/images.md
scripts/images/tests/deps-evidence.sh  specs/003b-dependency-updates/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- Dependabot PRs fail the doc-sync check until the fix-up: expected and documented (D6).
- A Dockerfile digest bump changes the tag of that image: intended (new content, new tag); publish happens only after the owner merges and the label or main push runs the workflow.
