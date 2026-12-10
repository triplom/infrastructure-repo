# Decommissioning of the previous runner (spec 004, evidence E8)

A record of what was found, what was done and what was **not** done, with the facts taken from the commands of the session. No user name, host name or secret value appears: values of credential files were never read.

## What was found (2026-12-09, read-only)
| Fact | How it was read |
|---|---|
| A systemd service `actions.runner.triplom-infrastructure-repo.dinmCND1464VLV.service` was `active (running)` | `systemctl show <unit> -p ActiveState -p SubState -p User -p WorkingDirectory` |
| It ran under **the owner's own account** (`User=` the interactive user), working directory **inside the repository tree** (`<repo>/actions-runner`) | same |
| That account is a member of the `docker` and `sudo` groups and `sudo -n true` succeeds without a password | `id`, `sudo -n true` |
| The runner was registered to the **public** repository `triplom/infrastructure-repo`, online, labels `self-hosted, Linux, X64, kind-infra` | `gh api repos/triplom/infrastructure-repo/actions/runners` |
| No workflow referenced those labels (`git grep` on `.github/`) | so no job could use it, but any workflow that named the label would have run as the owner's account |
| Runner credentials (`.credentials`, `.credentials_rsaparams`, `.runner`) and a `.env` with the keys `GITHUB_USERNAME`, `GITHUB_TOKEN`, `GITHUB_EMAIL`, `ENVIRONMENT` were inside the repository directory (ignored by Git) | `ls -a` and `sed 's/=.*/=<redacted>/'` (names only) |
| The pull repository had a second runner `triplom-linux` (label `homelab`), online, **not on this host** (only one runner service existed here) | `gh api`, `systemctl list-units` |
| Both repositories: default workflow token `write`; the pull repository also let workflows approve pull requests | `gh api repos/<repo>/actions/permissions/workflow` (files `token-defaults-before.jsonl`) |

What the account of the old runner could do is reproduced by `runner/tests/isolation.sh` run as that account: **19 checks, 11 failed** (Docker, sudo, the owner's real kubeconfig and home directory readable, files outside any runner directory writable): `isolation-old-runner-account.csv`.

## What was done (2026-12-10, after the owner's approval)
| Step | Command (as run) | Result |
|---|---|---|
| Stop and disable | `sudo -n systemctl disable --now <unit>` (the only privileged command of the session; the owner had said "please do") | `Removed ... multi-user.target.wants/<unit>`; `ActiveState: inactive`, `enabled: disabled`; no runner process left; GitHub showed the runner `offline` |
| Deregister | `gh api -X DELETE repos/triplom/infrastructure-repo/actions/runners/22` | `HTTP/2.0 204`; registered runners on the repository: **0** |
| Delete the credential files (verified unreferenced, ignored, untracked, not open) | `rm -rf actions-runner` and `rm -f .env` in the push repository, `rm -f infrastructure/argocd/repositories/github-repo.yaml` in the pull repository, each guarded by `git check-ignore` and `git ls-files --error-unmatch` | removed; `git status` clean |
| Tighten the token defaults | `gh api -X PUT repos/<repo>/actions/permissions/workflow -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false` on both repositories | both `read`, no PR approval by workflows (`token-defaults-after.jsonl`) |

## What was not done
- **The token in the old `.env` was not revoked** (deleting a file does not revoke a token) and was never read or tested: the owner decides whether it is still valid and revokes it at <https://github.com/settings/tokens>.
- The pull repository's `triplom-linux` runner is untouched (another machine); two legacy workflows there still name its labels (one only on manual dispatch, one disabled) and are replaced by later specs.
- **Did the old runner ever run a job?** Of the **108 workflow runs still listed** for the repository (oldest 2026-03-05), **none** had a job on that runner or with any `self-hosted` label (checked job by job through the API on 2026-12-10). Runs older than the retention of the Actions history, and anything the runner did outside Actions, cannot be excluded this way; its work directory was deleted with the owner's approval, so the host holds no trace either.
