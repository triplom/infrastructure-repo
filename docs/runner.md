# The self-hosted runner of the push scenario (spec 004)

The push scenario applies desired state from a GitHub Actions job, so a job must reach the KIND clusters on the experiment host. That is only possible through a **self-hosted runner**, which executes workflow
code on the host. This page describes the one runner this project accepts: **actions/runner v2.338.2**, a dedicated user `gh-runner`, a hardened systemd unit, and kubeconfigs it can read and nobody else can.

## What it guards against

On 2026-12-09 a runner was found that ran under the owner's own account (Docker group, real AKS kubeconfig reachable), registered to this public repository, with its credentials inside the repository
directory. It was stopped and removed (`specs/004-runner-and-credentials/evidence/decommission.md`). The rules below make that class of exposure impossible to repeat quietly:

| Rule | How it is enforced |
|---|---|
| The runner is **not** the owner's account | system user `gh-runner`, shell `nologin`, own group only (no `docker`, no `sudo`, no `adm`); `runner/tests/isolation.sh` proves it |
| It cannot see the owner's home or real kubeconfig | the user has no access to `/home/<owner>` (mode 750) and the unit sets `ProtectHome=yes` |
| It cannot become root or write elsewhere | `NoNewPrivileges`, empty capability set, `ProtectSystem=strict`, writes only below `/srv/gh-runner/runner` |
| It reaches clusters only with published kubeconfigs | files in `/srv/gh-runner/kubeconfig/`, owner-written, group-readable (0640), loopback API servers only |
| A fork cannot run code on it | no self-hosted job has a `pull_request` trigger (static check) and the repository requires approval for all external contributors |
| A hosted job never sees a cluster | static check (no kubeconfig in a hosted job) and the `hosted-negative` job of `runner-smoke.yaml` |
| Production waits for the owner | GitHub Environment `prod` has the owner as required reviewer; `qa` and `prod` accept only `main` |
| The version is the pinned one | `runner/versions.env`; registered with `--disableupdate` |

## Layout on the host

```
/srv/gh-runner/                    root:root 755   (marker file .managed-by-runner-spec-004)
  runner/                          gh-runner:gh-runner 750   the pinned runner, its _work directory and its home (_home)
  kubeconfig/                      <owner>:gh-runner 2750    <env>-cluster.kubeconfig, mode 0640
/etc/systemd/system/gh-runner.service
```

## Install (the owner, as root)

```bash
gh api -X POST repos/triplom/infrastructure-repo/actions/runners/registration-token --jq .token   # valid one hour; copy it into the variable below
export RUNNER_REGISTRATION_TOKEN=<token>
sudo --preserve-env=RUNNER_REGISTRATION_TOKEN runner/setup-runner.sh --owner "$USER"
runner/environments.sh          # GitHub Environments dev, qa, prod (prod reviewer, qa and prod from main)
runner/settings.sh              # token default read, no PR approval by workflows, fork approval for all external contributors
make kind-up                    # the clusters (spec 002)
runner/publish-kubeconfigs.sh   # after EVERY cluster (re-)creation
```

`setup-runner.sh` installs no package (it needs `git` and `curl`), verifies the SHA-256 of the tarball, and never writes or prints the token; it appears in the argument list of `config.sh` for the moment of the
registration call, which any local user can see in the process list (this host has two users). Run the smoke workflow from the Actions tab: `Runner smoke test`, environments `dev` (any branch), then `qa,prod` from `main`.

## Operations

- **After a cluster is re-created** its certificates change: publish again. A stale file makes the job fail with an `x509` error, never silently.
- **Logs:** `journalctl -u gh-runner.service`. **Restart:** `sudo systemctl restart gh-runner.service`.
- **GitHub refuses the pinned runner as too old:** refresh `runner/versions.env` (version, URL, SHA-256 from the release notes and the API; they must agree), re-run `setup-runner.sh`. This is a recorded change, not an update.
- **Remove everything:** `RUNNER_REMOVE_TOKEN=... sudo --preserve-env=RUNNER_REMOVE_TOKEN runner/teardown-runner.sh --yes` (or `--no-unregister` and delete the runner on GitHub). It refuses to delete `/srv/gh-runner` without its marker.

## Rules for workflows

A job that must reach a cluster uses `runs-on: [self-hosted, linux, kind]`, declares `environment:`, and its workflow has no `pull_request` or `pull_request_target` trigger. A job on a hosted runner never mentions
a kubeconfig. No workflow does any more: the list of legacy exemptions in `runner/tests/static_checks.py` is empty and only shrinks (`deploy-apps` and `promote-apps` were replaced by spec 005, see [cd.md](cd.md); `deploy-infrastructure` by spec 006, see [platform.md](platform.md); `deploy-monitoring` by spec 007, see [monitoring.md](monitoring.md)).

## Why files, not GitHub secrets

KIND creates new client certificates every time a cluster is created, and the experiments re-create the clusters 30 or more times: a stored secret would be stale after each one and would have to be pushed back to GitHub by script.
The clusters listen on loopback only, so the credential is useless off this machine; keeping it on the machine, readable by the one user that needs it, is the smaller exposure. GitHub Environments keep what GitHub
is good at: the approval gate and the branch policy.
