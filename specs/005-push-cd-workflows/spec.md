# Feature Specification: Push CD for the applications (commit-then-apply, fail loudly, promotion)

**Feature Branch**: `005-push-cd-workflows`

**Created**: 2026-12-14

**Status**: Implemented and merged (PR #39); the real-workflow evidence is in `evidence/real/` (evidence PR)

**Input**: Issue triplom/infrastructure-repo#7 (rewritten 2026-12-14); baseline findings P-04, P-05, P-07, P-19, P-20 for the two application workflows; constitution III (the pipeline commits the tag to Git BEFORE applying it; promotion is a Git change), IV (fail loudly), V (self-hosted runner and Environments; hosted jobs never see a cluster), IX (explicit kubeconfig files, loopback only); owner decisions of 2026-12-14: **D-1** a promotion is committed directly to `main` by an Environment-approved job, then applied; **D-2** no pruning; owner rule: every deployment, test and metric needs evidence (`docs/evidence.md`), planned before implementing.

**Milestone**: M1 Artefacts | **Depends on**: 003 (images, immutable tags), 004 (runner, Environments), 005a (manifests that render), pull spec 007 (shared `scripts/promote/promote.py`) | **Counterpart**: the pull scenario's `ci-pipeline.yaml` (commits the dev tag, no apply) and `promote.yaml` (opens a pull request, no apply): what differs is who applies

## Facts that shape this spec (checked on 2026-12-14)
- The legacy `deploy-apps.yaml` runs its deploy job on a **hosted runner** with "simulation mode" when `KUBECONFIG` is empty (exit 0 without deploying), `|| true` after `rollout status`, `kubectl config use-context`, an unguarded `pull_request` trigger and **no commit of the tag**. The legacy `promote-apps.yaml` resolves `latest` to a git SHA, commits with `[skip ci]` using a PAT, has an automatic `workflow_run` trigger and also ends in simulation mode. Neither can reach a cluster: the clusters listen on loopback of the host (baseline P-03/P-04).
- The runner of spec 004 exists: `[self-hosted, linux, kind]`, user `gh-runner`, kubeconfigs `/srv/gh-runner/kubeconfig/<env>-cluster.kubeconfig` (loopback API servers), Environments `dev`/`qa`/`prod` (prod needs the owner; qa and prod from `main` only). `runner/tests/static_checks.py` lists the legacy workflows that still use a kubeconfig on a hosted runner; the list only shrinks.
- Spec 005a made `apps/app1`, `apps/app2`, `apps/php-web-app` render (all nine overlays). Their rendered objects are a `Deployment`/`Service`/`Ingress`/`ConfigMap` and, for `app1` and `app2`, a `ServiceMonitor` (a CRD installed by the monitoring stack, specs 007 here and 008 in the pull repository, not yet present): applying them to a cluster without that CRD fails. The pull repository's tests use a stub of the CRD as a fixture; so does this spec.
- The rendered manifests contain no `Namespace`; the overlays only set `namespace: <app>-<env>`.
- `build-images.yaml` (shared) reports `images.json` (name, ref, tag, digest, state); `scripts/images/update-dev-overlay.sh` commits the dev tags to Git (pull's `ci-pipeline.yaml` already does this in a hosted job with `contents: write`); the tags are content-addressed `sha-<7 hex>` and the two repositories deploy the same digest.
- A push by `GITHUB_TOKEN` does not trigger `push` workflows (no build loop); a job that needs approval holds no resource until approved.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Apply exactly what Git says, or fail (Priority: P1)
As the maintainer I want one script that applies the application manifests of an environment from a checked-out commit, so that what runs in a cluster is always what a published commit says, and every problem stops the job.

**Independent Test**: on throw-away KIND clusters: `scripts/cd/apply-env.sh --env dev --all` renders, validates, applies and waits until every Deployment of every selected application is rolled out; the running image digests are the registry's digests of the tags in the overlays; a second run changes nothing.

**Acceptance Scenarios**:
1. **Given** a clean checkout of a commit that is on `origin/main`, **When** the script runs for `dev`, **Then** it prints the commit it applies, `kustomize build` succeeds, a client-side then a server-side dry run succeed, the objects are applied server-side, every Deployment reports a finished rollout within the timeout, and the exit code is 0; run again it changes nothing (idempotent).
2. **When** the tracked tree is dirty, or HEAD is not contained in `origin/<branch>`, **Then** exit 2 before any call to a cluster ("nothing is applied that is not committed and published").
3. **When** a rendered image is not `ghcr.io/triplom/<image>:sha-<7 hex>` of the image list (`latest`, a branch tag, a digest-less name, an unknown image), **Then** exit 2 naming it, before any call to a cluster.
4. **When** a rendered manifest is invalid, **Then** the job fails (exit 1) at the dry run, before anything is applied, and the objects already in the cluster are unchanged.
5. **When** a promoted tag does not exist in the registry (`--verify-registry`), **Then** exit 1 naming it, before anything is applied.
6. **When** the kubeconfig is not the one of the environment (the cluster is not `kind-<env>-cluster`), is not loopback, is unreadable, or its certificate no longer matches the cluster, **Then** the script refuses or fails with the cause, never silently.
7. **When** a Deployment does not become ready within `--rollout-timeout`, **Then** exit 1 and the job is red (no `|| true`).
8. **When** `--images images.json` is given, **Then** the digest of every running image of the application equals the digest the build reported.

### User Story 2 - `deploy-apps`: build, commit the tag, then apply (Priority: P1)
As the experimenter I want the push pipeline to commit the new tag to Git first and apply it second, on the self-hosted runner, so that Git is the source of truth for what was applied (P-07).

**Acceptance Scenarios**:
1. **Given** a push to `main` that changes `src/**`, **Then** the shared build runs on a hosted runner, a hosted job commits the new tags to the dev overlays and to nothing else, then a job on `[self-hosted, linux, kind]` in the Environment `dev` checks out **that commit**, applies the dev overlays and waits for the rollouts; the commit applied is on `main` and contains the tag that runs.
2. **Given** nothing changed, **Then** no commit is made and the apply is idempotent.
3. **Given** the workflow file, **Then** it has no `pull_request` trigger on a self-hosted job, declares minimal `permissions`, explicit `timeout-minutes`, a `concurrency` group for the environment, no kubeconfig on a hosted job, and none of: simulation mode, `|| true`, `use-context`, `[skip ci]` for a promotion, `latest`.

### User Story 3 - `promote-apps`: approve, commit, apply (Priority: P1)
As the owner I want a promotion to wait for the Environment's approval (qa from `main`; prod needs me) and then commit the promoted tags to `main` and apply them to the target cluster in one job, so that production changes only with my approval and Git and cluster cannot silently disagree.

**Acceptance Scenarios**:
1. **When** `promote-apps` runs for `dev` to `qa`, **Then** (after the Environment gate) `scripts/promote/promote.py` copies the tags of the dev overlays to the qa overlays (only dev to qa and qa to prod, only immutable tags, checked in GHCR), exactly the target overlays are committed and pushed to `main` (no `[skip ci]`, no PAT), the qa overlays of that commit are applied to `qa-cluster`, and the rollouts finish; `dev` and `prod` are untouched.
2. **When** the order is wrong or a source tag is mutable, **Then** exit 2 and nothing is committed or applied.
3. **When** the apply fails after the commit was pushed (the failure model: Git ahead of the cluster), **Then** the job is red and a re-run finds nothing to promote and **applies the commit of `main`**: it converges.
4. There is no automatic trigger: a promotion is a deliberate act (`workflow_dispatch`).

### User Story 4 - Evidence for the thesis (Priority: P2)
The scripts' behaviour, the live sequence on three clusters, the negative tests, the Git-ahead recovery, the workflow properties and the real runs from `main`, in the evidence format (`docs/evidence.md`), for Chapter 5 §5.2 to §5.5 and §5.8.7 and Appendix B.1 to B.4.

## Edge Cases
- Two runs at once: a `concurrency` group per environment serialises applies; commits to `main` are serialised and rebased (as `update-dev-overlay.sh` does).
- An application directory without an overlay for the environment (monitoring components) is skipped when `--all`, refused when named.
- A Deployment that is replaced while another rollout is in progress: `rollout status` follows the latest generation.
- The `ServiceMonitor` CRD is missing: the dry run fails loudly naming the kind; the stub fixture is a documented prerequisite of the tests until the monitoring stack exists.
- Objects removed from Git stay in the cluster (**D-2, no pruning**): stated as a difference to ArgoCD (which prunes), not hidden.
- `main` has no branch protection (owner decision): the promotion commit is a direct push of the workflow token; the approval is the Environment's.
- A push by the workflow token does not start other workflows: the deploy of a promotion is the same job that committed it.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `scripts/cd/apply-env.sh` MUST implement User Story 1: pre-flight (environment, tools, kubeconfig identity and loopback, clean tracked tree, HEAD on `origin/<branch>`), render, immutable-image guard, `--verify-registry`, client dry run, namespace creation, server dry run, server-side apply, rollout wait with a timeout for every workload, optional digest check; exit 0, 1 (a step failed) or 2 (usage or refusal before any cluster call); every kubectl call names the kubeconfig file; never `use-context`, never `KUBECONFIG` of the user, never `|| true`.
- **FR-002**: `scripts/cd/promote-apply.sh` MUST implement User Story 3 around the shared `promote.py` and `apply-env.sh`: promote, commit only the target overlays, push with rebase retry (no force), then apply from the pushed commit; nothing to promote still applies; the push credential never appears in an argument list.
- **FR-003**: `.github/workflows/deploy-apps.yaml` and `promote-apps.yaml` MUST be rebuilt as in User Stories 2 and 3 (thin: they call the scripts), replacing the legacy ones; no automatic promotion trigger; inputs reach scripts through the environment only; actions pinned by commit.
- **FR-004**: Static checks with a deliberate-drift self-test MUST cover both workflows and the scripts' safety; a stub test (fake `kubectl`, `kustomize`, local bare repository) MUST cover the order of calls and every refusal without a cluster; an acceptance test on KIND clusters MUST cover User Stories 1 and 3 including the negative tests; CI MUST run the static checks, the self-test and the stub test, and the acceptance test on one hosted KIND cluster.
- **FR-005**: `runner/tests/static_checks.py` MUST drop `deploy-apps.yaml` and `promote-apps.yaml` from its legacy list; `docs/cd.md` and decision record `docs/decisions/005-*.md` (D-1 direct commit after approval, D-2 no pruning, the Git-ahead failure model) MUST state the limits.
- **FR-006**: Evidence per `docs/evidence.md` in `specs/005-push-cd-workflows/evidence/` (clean committed tree, no host or account name, `~/.kube/config` untouched).

## Success Criteria *(mandatory)*
- **SC-001**: the acceptance test on three clusters passes: apply to dev, promote to qa and to prod, each target cluster runs the registry digest of the promoted tag, the others did not move; a repeat changes nothing.
- **SC-002**: every negative test refuses or fails with the documented exit code and leaves the cluster unchanged where the spec says so; a failed apply after a promotion commit is recovered by a re-run.
- **SC-003**: the static properties of both workflows hold and each has a deliberate drift in the self-test that is caught.
- **SC-004**: the real workflows run from `main` on the runner after the merge (an evidence PR, as in 003b and 004): a deploy, a qa promotion and a production promotion approved by the owner; the clusters run the promoted digests; nothing else on GitHub or on the host changed.
- **SC-005**: `~/.kube/config` is unchanged, no cluster of the owner is touched, no secret is stored.

## Assumptions
- The monitoring CRD is a prerequisite stubbed by a fixture until specs 007 (here) and 008 (pull) install the real stack; both scenarios use the same stub.
- Timing events are spec 008's; this spec leaves the steps where they will be emitted.
- The thesis' automatic promotion after a deploy is not reproduced: promotion is a deliberate act (documented).
