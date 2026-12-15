# Push CD of the applications (spec 005)

In the push scenario **a pipeline applies the desired state**; there is no controller in the cluster. This page describes what the two pipelines do, what they guarantee and what they do not.

## The two workflows
| Workflow | Trigger | What it does |
|---|---|---|
| `deploy-apps.yaml` | push to `main` that changes `src/**`, `scripts/images/**` or the workflows; by hand | **build** the images (shared workflow, hosted) -> **commit** the new tags to the dev overlays on `main` (hosted, `contents: write`, only the dev overlays) -> **apply** the dev overlays *of that commit* on the self-hosted runner in the Environment `dev` and wait for the rollouts; the running digests must be the built ones |
| `promote-apps.yaml` | by hand only (`dev`->`qa`, `qa`->`prod`) | after the **Environment gate** (qa from `main`; prod needs the owner) **one job** copies the tags of the source overlays to the target overlays (`scripts/promote/promote.py`, shared with the pull repository), **commits** exactly the target overlays to `main`, **pushes**, then **applies** the overlays of that commit to the target cluster and waits for the rollouts |

Neither has a `pull_request` trigger (a self-hosted job must never run for a pull request), neither has an automatic trigger for a promotion, and neither can go green without deploying: no simulation mode, no `|| true`, every wait has a timeout. A hosted job never sees a cluster; the self-hosted jobs read the kubeconfig *file* of their environment (`/srv/gh-runner/kubeconfig/<env>-cluster.kubeconfig`, spec 004).

## The scripts (`scripts/cd/`)
- **`apply-env.sh --env E (--all | --app A ...)`**: refuses unless the tracked tree is clean and HEAD is contained in `origin/main` (nothing is applied that is not committed and published), and the kubeconfig names exactly `kind-<E>-cluster` on a loopback API server; renders every selected overlay and refuses any image that is not `ghcr.io/triplom/<image>:sha-<7 hex>` of `scripts/images/images.tsv` (`--verify-registry` also asks GHCR); the cluster must answer; client dry run and server dry run of **every** application before **any** is applied; server-side apply (field manager `push-cd`) into the namespace `<app>-<env>`; `kubectl rollout status` of every workload with a timeout; with `--images`, the digest of every running image must equal the one the build reported. Exit 0, 1 (a step failed) or 2 (usage or refusal before any call to the cluster).
- **`promote-apply.sh --from S --to T --applications all|a,b`**: the same pre-flight, then `promote.py` (only dev->qa and qa->prod, only immutable tags, tags checked in GHCR), commit of the target overlays only (no `[skip ci]`), push to `origin/main` with rebase and retry (never forced; the workflow token reaches git through the environment, never an argument, and is not stored in the checkout), then `apply-env.sh` of the pushed commit. **Nothing to promote still applies.**

## The failure model, stated
- **Git is ahead of the cluster** when the apply fails after a promotion was pushed: the job is red and says so. Re-running the workflow finds nothing to promote and applies `origin/main`: it converges (tested on real clusters). Before the push nothing has changed; after the apply Git and cluster agree.
- A failure *before* the apply (invalid manifest, mutable or missing tag, wrong or stale kubeconfig, not-published commit) leaves the objects of the cluster unchanged: at most an empty namespace was created.
- A **rollout that does not finish** (for example a tag that does not exist and the pods cannot start) fails the job after the timeout; the Deployment has been applied and stays as it is until the next apply of a good commit.

## What push CD does **not** do (the difference to the pull scenario)
- **No continuous reconciliation**: a change made in the cluster by hand stays until the next deploy; ArgoCD would revert it. Drift is not corrected, not even detected, between two pipeline runs.
- **No pruning** (decision D-2): objects removed from Git stay in the cluster; ArgoCD prunes. Nothing here deletes anything.
- Only what a pipeline applies is applied: merging a change to a qa or prod overlay does nothing until `promote-apps` (or a manual dispatch) applies it; ArgoCD would apply it by itself.
- The apps render an `HTTPRoute` (a CRD of the Gateway API, installed by the platform: `scripts/cd/apply-platform.sh`, [platform.md](platform.md)); on a cluster without the CRDs the apply fails at the server-side dry run naming the kind. The platform is applied before the applications and by its own workflow (`deploy-infrastructure`).
- The apps ship a `ServiceMonitor`, a CRD installed by the monitoring stack (spec 007, not yet present): until then the apply fails loudly naming the kind; the tests install a stub (`scripts/cd/tests/fixtures/servicemonitor-crd.yaml`, the same as the pull repository's).

## Tests
`scripts/cd/tests/static-checks.sh` (the workflows and scripts, with a deliberate drift per property), `stub_test.py` (the real scripts, the real kustomize and manifests, a local bare repository as `origin`, a fake `kubectl`: the order of calls and every refusal), `acceptance.sh` (real KIND clusters and GHCR images: one cluster in CI, `--all` three clusters on the host: the live sequence, the negative tests, the Git-ahead recovery). Decision record: [decisions/005-push-cd.md](decisions/005-push-cd.md). `platform_stub_test.py` does the same for `apply-platform.sh` (fake `kubectl` and `helm`, the real kustomize and manifests: the order of the steps, every refusal, a chart that does not match its pin, every failure, a second run), with its own self-test; the acceptance test also installs the platform on every cluster, proves that a second run changes nothing, serves every application over HTTPS and tests the refusals of the platform.
