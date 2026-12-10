# Implementation Plan: Self-hosted runner and credentials

**Branch**: `004-runner-and-credentials` | **Date**: 2026-12-10 | **Spec**: [spec.md](spec.md)

## Summary
Replace an unsafe runner (owner's account, Docker group, real kubeconfig in reach, public repository, credentials in the repository tree) by a dedicated, hardened one, and make the credential model explicit:
kubeconfigs are files that only the runner user can read, GitHub Environments are the approval gate, hosted jobs never see a cluster. Everything is scripted, pinned, statically checked and tested; the parts that need
root run in a throw-away container first, and on the host only when the owner says so.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: what the runner user can and cannot do (read the owner's kubeconfig, Docker, sudo, write outside its directories, read the published kubeconfigs); groups; unit hardening options and the `systemd-analyze security` score | `runner/tests/isolation.sh` run as the runner user on the host | Ch. 6 §6.1.2 (test environment); Appendix A.3; threats to validity | A malicious workflow on the runner can reach the experiment and nothing else |
| E2 | Table + job logs: the smoke workflow lists the nodes of dev, qa, prod from the runner (qa and prod from `main`; prod after approval) | workflow run (`ci/`), `kubectl` output | Ch. 5; Appendix B.11 | The push pipeline reaches each cluster only through the runner and its environment |
| E3 | JSON + screenshot: the three Environments, prod reviewer, deployment branch policies, the pending prod approval | `runner/environments.sh`, `gh api`, run page | Appendix A.3 | Production needs the owner's approval; qa and prod deploy from `main` only |
| E4 | Run log: the hosted negative job (no kubeconfig, no route to `127.0.0.1:6443`) | smoke workflow run on `ubuntu-latest` | Ch. 6 threats to validity; Appendix B | A hosted job cannot reach a cluster or a credential |
| E5 | Tables: static checks and the drifts the self-test catches | `runner/tests/static-checks.sh` (+ `--self-test`) | Appendix A.3 | The rules cannot drift silently |
| E6 | Log: setup and teardown tested in a container (checksum refusal, user, modes, idempotence, removal) | `runner/tests/container-test.sh` | Appendix B.11 | The setup is reproducible and refuses a bad download |
| E7 | JSON: repository settings before and after (token default, PR approval, fork approval policy, registered runners) | `gh api`, `runner/settings.sh` | Appendix A.3; threats to validity | Least privilege (principle V) |
| E8 | Record: the decommissioning of the old runner (found 2026-12-09, removed 2026-12-10: what it was, the commands, the result) and the removal of the credential files | `evidence/decommission.md` from the session's command output | Ch. 6 threats to validity (disclosure) | The earlier exposure existed, was closed, and how |
| E9 | Terminal rendering of the runs; environment manifest; CI run | `term_shot.py`, `env_manifest.py`, `collect-ci-run.sh` | Appendix B | Reproducibility |

## Technical Context
Bash (`set -euo pipefail`, shellcheck clean), Python 3 (checks), systemd, Docker (container test only), GitHub CLI (settings, environments). Runner `actions/runner` v2.338.2, linux-x64, SHA-256 from the release notes and the API (identical).
No package installation in any script; no `curl | sh`; the registration token only in the environment.

## Constitution Check
I the runner version, URL and SHA-256 pinned and verified; II the workflow and scripts are push-only files, the constitution text identical in both repositories; III n/a (no desired state here); IV failures stop the scripts, the negative job fails the workflow,
no `|| true`; **V amended (v1.3.0)**: credentials as runner-readable files plus Environments as the gate, runner without privileges, registered to one repository, never on pull requests; VI static checks with self-test, container test, isolation test;
VII evidence from the tools; VIII names `kind-<env>-cluster`, `dev/qa/prod` unchanged; IX the runner user can never read another user's kubeconfig (E1), and only loopback kubeconfigs are published. One principle amended with owner approval (V).

## Design decisions
- **D1 Dedicated system user.** `gh-runner`: system account, home `/srv/gh-runner/home`, shell `nologin`, no sudo, not in `docker`. Rejected: the owner's account (the defect found), a container runner (needs the Docker socket to build, which is root-equivalent).
- **D2 Credentials as files, not secrets.** `/srv/gh-runner/kubeconfig/<env>-cluster.kubeconfig`, owner-writable, `gh-runner`-readable (0640, setgid directory). Reason in the spec (certificates change at every re-creation; the clusters are loopback-only). Environments keep the approval gate and the branch policy.
- **D3 Environments.** `dev` unrestricted (branches may test), `qa` and `prod` deploy from `main` only, `prod` requires the owner as reviewer (`runner/environments.sh`, idempotent).
- **D4 Registration.** Repository-level, labels `self-hosted,linux,kind`, `--disableupdate` (the version is a pin; GitHub refusing it is a recorded change, not a silent update), persistent (not ephemeral: one trusted repository, one owner; an ephemeral runner would need a long-lived token to re-register).
  The registration token (valid one hour) goes through the environment into `config.sh`'s arguments for the moment of the call, which is visible to local users in the process list: accepted and documented (two local users).
- **D5 Hardened unit.** Own unit, not the runner's `svc.sh`: `User`, `NoNewPrivileges`, `ProtectHome`, `ProtectSystem=strict`, `PrivateTmp`, `PrivateDevices`, `ProtectKernel*`, `RestrictSUIDSGID`, empty `CapabilityBoundingSet`, `ReadWritePaths=/srv/gh-runner/runner`, `ReadOnlyPaths=/srv/gh-runner/kubeconfig`.
- **D6 Triggers.** A workflow with a self-hosted job has no `pull_request` or `pull_request_target` trigger (static check) and the repository requires approval for all external contributors.
- **D7 Test without risk.** The setup logic is exercised in a throw-away Ubuntu container with `--no-register --no-service` and a small fake tarball; the host is changed only by the owner's explicit go-ahead.
- **D8 Hosted negative job.** Proves the absence of credentials and routes from `ubuntu-latest`; it is a job of the smoke workflow so that every run re-proves it.
- **D9 Old runner.** Not rebuilt: decommissioned (stopped, disabled, deregistered, files deleted) before this spec; recorded as evidence.

## Files
```
runner/{versions.env,setup-runner.sh,teardown-runner.sh,publish-kubeconfigs.sh,environments.sh,settings.sh,gh-runner.service.tmpl,lib/common.sh,tests/{static-checks.sh,static_checks.py,forbidden-patterns.txt,container-test.sh,isolation.sh}}
.github/workflows/runner-smoke.yaml   docs/runner.md   AGENTS.md   .gitignore   .specify/memory/constitution.md (v1.3.0, both repositories)
specs/004-runner-and-credentials/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- Installing on the host needs root: the owner decides when; until then E1, E2, E4 (runner side) and E3 (approval) cannot exist and the PR says so.
- WSL2: the runner talks to GitHub and to loopback only; systemd is PID 1 on this host, verified.
- The hosted negative job depends on the hosted image having no process on 6443: it asserts the absence of a listener, not of a cluster in general.
- A runner version refused by GitHub stops the pipeline: a maintenance cost, accepted for a reproducible environment.
