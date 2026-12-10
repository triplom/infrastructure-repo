# Agent guide — infrastructure-repo

Part of the MSc thesis "GitOps efficiency with ArgoCD automation" (ISCTE). Scenario: **push-based GitOps**.
Counterpart repository: `triplom/infrastructure-repo-argocd`. Umbrella issues and experiments:
`triplom/infrastructure-repo-argocd`.

## Spec-driven development
- Constitution: `.specify/memory/constitution.md` — read it first; it is binding.
- Brownfield baseline and must-not-change list: `specs/000-sdd-bootstrap/baseline.md`.
- Cycle: `/speckit.specify` -> `/speckit.clarify` -> `/speckit.plan` -> `/speckit.tasks` ->
  `/speckit.analyze` -> `/speckit.implement` -> `/speckit.converge`.
- One issue, one branch (`NNN-short-name`), one pull request per spec. Never merge without the owner.
- Current feature: `SPECIFY_FEATURE=NNN-short-name` (spec-kit 1.2.0 does not read the Git branch).

## Hard rules
- No `|| true`, no simulation mode, no secrets in Git, no `latest` tags (see constitution I, IV, V).
- Local-only blast radius (constitution IX): always `--context kind-<env>-cluster` or an isolated `KUBECONFIG`;
  never `kubectl config use-context`; refuse non-loopback API servers. This machine has AKS contexts.
- No runner or credential file belongs inside the repository tree (no `actions-runner/`, `.env`, runner credentials, kubeconfig outside `.kube/`): the runner lives in
  `/srv/gh-runner` under its own user (docs/runner.md). `runner/tests/static-checks.sh` fails if such a file appears. Never use `sudo` unless the owner says so for that command.
- Verify tool versions with `<tool> --version`; do not trust version numbers in documents.
