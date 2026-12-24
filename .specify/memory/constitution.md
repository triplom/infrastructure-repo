# infrastructure-repo Constitution

**Scope of this repository:** the **push-based GitOps scenario** of the MSc thesis "GitOps
efficiency with ArgoCD automation" (ISCTE). A CI/CD pipeline commits the desired state to Git and
then applies it to the Kubernetes clusters with `kubectl`/`kustomize`. There is no in-cluster
reconciliation controller. This repository is the *control* treatment of the experiment; its
counterpart is `triplom/infrastructure-repo-argocd`.

Cross-repository specs and the umbrella issues (research design, SLR, experiments, thesis writing)
live in `triplom/infrastructure-repo-argocd`.

## Core Principles

### I. Reproducibility by Pinning (NON-NEGOTIABLE)
Every version that influences behaviour MUST be pinned and recorded in one place (`docs/versions.md`
or `versions.env`): kind, `kindest/node` image, Kubernetes, ArgoCD, Helm and every chart version,
kustomize, GitHub Actions (by major version or SHA), base images. `latest`, `stable`, `HEAD` and
`main` are forbidden as deployment inputs. Container images are referenced by an immutable
`sha-<short>` tag. Scripts MUST be idempotent and MUST be runnable from an empty host.
*Rationale:* thesis v13 mixed Kubernetes 1.29/1.30/1.32, `latest` tags and unpinned installs.

### II. Scenario Parity
The push-based and pull-based scenarios MUST differ only in the delivery mechanism (who applies the
desired state to the cluster, and when). Applications, images, overlays, namespaces
(`<app>-<env>`), cluster topology (1 control-plane + 2 workers), platform components, versions,
runner, monitoring stack and resource limits MUST be identical. Any difference that is not the
delivery mechanism is a defect. A parity check script MUST exist and run in CI.

### III. Git Is the Single Source of Truth
Desired state lives in Git, declaratively. Pipelines MUST NOT hold hidden state or apply anything
that is not committed. In the push scenario the pipeline MUST commit the new image tag to Git
*before* applying it. Environment promotion is a Git change (commit or pull request) in both
scenarios.

### IV. Fail Loudly
No `|| true`, no `continue-on-error`, no "simulation mode", no `exit 0` on a missing secret, no
silently swallowed rollout timeout on any path that is measured or that produces a thesis claim.
Every `kubectl wait`/`rollout status`/`argocd app wait` has an explicit timeout and its failure
fails the job. Shell scripts use `set -euo pipefail` and pass `shellcheck`.

### V. Least Privilege, No Secrets in Git
Credentials never enter Git (enforced by gitleaks). The kubeconfigs of the throw-away KIND clusters are
files readable only by the dedicated user of the self-hosted runner (`/srv/gh-runner/kubeconfig`, published
by the cluster owner after each cluster creation): not GitHub secrets, because KIND certificates change at
every re-creation and the clusters listen on loopback only. GitHub Environments carry the approval gate
(production requires a reviewer; qa and production deploy from `main` only) and no credential. A
self-hosted runner MUST run as a dedicated user without sudo, without Docker group membership and without
access to any other user's home; be registered to one repository; never execute pull-request workflows;
and be installed and removed by scripts. A job on a hosted runner never uses a kubeconfig. PATs are
fine-grained and repository-scoped. The default workflow token is read-only and workflows may not approve
pull requests. ArgoCD AppProjects list explicit source repos, destinations and resource kinds (no `'*'`).
Workflow `permissions:` are declared and minimal. Grafana/ArgoCD admin credentials are generated per
install, not committed.
*Rationale:* on 2026-12-09 a runner was found under the owner's own account (Docker group, real AKS
kubeconfig in reach) registered to a public repository, with its credentials inside the repository tree.

### VI. Verifiable by Automated Gates
A spec is complete only when its acceptance checks pass. Mandatory gates in CI: `actionlint`,
`shellcheck`, `yamllint`, `kustomize build` for every overlay, `kubeconform` on rendered manifests,
`helm lint`/`helm template` for every chart, and a KIND smoke test on a GitHub-hosted runner.
Acceptance checks are written before the implementation (test-first for scripts and manifests).

### VII. Measurement Integrity and Traceability
Every number, figure and table in the thesis MUST be produced by the experiment harness
(`experiments/`) or by the acceptance tests of a spec, from raw data committed to the repository
together with an environment manifest (host, versions, commit SHAs). Every bootstrap, deployment,
test and metric that the thesis mentions MUST have evidence in `specs/NNN-short-name/evidence/` or
`experiments/runs/` (conventions in `docs/evidence.md`): raw data, generated tables and screenshots,
each listed in a `figure-map.md` with its thesis location and the claim it supports. A screenshot
is a presentation of the machine-produced text or data it shows (that text or data is the evidence);
ad-hoc scripts and manually copied values are never evidence. Scenarios run sequentially, each on
freshly created clusters, one run per scenario and treatment, with a documented start/stop event for
every metric. A single run is reported as an observation: never as a rate or an average, and never as
proof that a treatment is faster or more reliable in general. A run is repeated only when the host,
the network, GitHub or the instrument failed, never because of its result. Negative or
inconclusive results are reported as such. Recording rules must measure what their name claims.

### VIII. Brownfield Safety (Must Not Change)
The thesis cites these identifiers; they change only together with a thesis issue: repository
names and URLs; cluster names `dev-cluster`, `qa-cluster`, `prod-cluster`; kube contexts
`kind-<env>-cluster`; namespaces `<app>-<env>`; application names `app1`, `app2`. Existing
behaviour is recorded in `specs/000-sdd-bootstrap/baseline.md` before it is changed.

### IX. Local-Only Blast Radius (NON-NEGOTIABLE)
The developer machine also holds kubeconfig contexts for real AKS clusters (some with production
namespaces), and kind rewrites `~/.kube/config` on every create and delete. Scripts, workflows and
documentation of this project MUST therefore:
- address clusters explicitly (`--context kind-<env>-cluster`, or a dedicated `KUBECONFIG` file under the
  experiment directory) and never rely on the current context;
- never run `kubectl config use-context` and never change the user's current context; create kind clusters
  with `--kubeconfig <file>` (or restore the original context afterwards);
- refuse to run (non-zero exit) when the target API server is not loopback (`https://127.0.0.1:*` or
  `https://localhost:*`), unless a documented override variable names a non-local target;
- never read, print or modify the credentials of contexts that are not part of the experiment.
*Rationale:* during M0 the current context was found switched from an AKS cluster to a kind cluster while
exploring tooling, and deleting the kind cluster left kubectl without a current context.

## Technology and Environment Constraints
- Host: single workstation (4 CPU, 16 GB RAM). Only one scenario's three KIND clusters run at a
  time; the other scenario is torn down and the host reset between experimental blocks.
- Registry: `ghcr.io/triplom/<app>:sha-<short>`; Docker Hub is not used.
- CI: GitHub Actions. Jobs that reach a cluster run on the self-hosted runner co-located with the
  clusters; all other jobs run on GitHub-hosted runners.
- Commit style: Conventional Commits (`feat:`, `fix:`, `ci:`, `docs:`, `chore:`). `[skip ci]` only on
  bot manifest commits.

## Development Workflow
1. One tracked issue per spec, in the matching milestone and labelled `sdd`.
2. Spec-kit cycle per feature: `/speckit.specify` -> `/speckit.clarify` (if needed) ->
   `/speckit.plan` -> `/speckit.tasks` -> `/speckit.analyze` -> `/speckit.implement` ->
   `/speckit.converge`. The plan contains an evidence plan, written before implementing: for each
   claim the thesis will make, the artefact, what produces it and where it goes in the thesis.
3. Branch named like the spec directory (`NNN-short-name`); one pull request per spec containing
   `specs/NNN-short-name/` (with its `evidence/` directory, produced by a script from a clean
   committed tree, and its `figure-map.md`) and the code, with `Closes #<issue>`. The description
   lists deviations from the evidence plan and known gaps.
4. The repository owner reviews; nothing is merged without the owner's explicit go-ahead.
5. Writing and analysis tasks that are not code are tracked as issues with checklists and link to
   the spec that produces their evidence.

## Governance
This constitution supersedes other practices in this repository. Amendments require a pull request,
an explanation of the evidence that motivated them, and the owner's approval. Pull requests MUST
state which principles they touch. Complexity and deviations MUST be justified in `plan.md`.

**Version**: 2.0.0 | **Ratified**: 2026-12-07 | **Last Amended**: 2026-12-24
