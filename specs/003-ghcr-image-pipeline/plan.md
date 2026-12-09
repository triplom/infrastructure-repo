# Implementation Plan: GHCR image pipeline (infrastructure-repo)

**Branch**: `003-ghcr-image-pipeline` | **Date**: 2026-12-09 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-ghcr-image-pipeline/spec.md`

## Summary
Create one canonical source tree for the standard app set (`src/app1`, `src/app2`, `src/php-web-app/{fpm,nginx}`), identical in both
repositories, and one build workflow that gives every image a content-addressed immutable tag (`sha-` + 7 hex of the Git tree hash of its
build context), builds only what is missing, smoke-tests before publishing, and publishes public images to GHCR with the built-in
`GITHUB_TOKEN`. The second repository computes the same tags and reuses the images, so both scenarios run the same digests. Bash scripts
under `scripts/images/` hold all logic (local == CI); the workflow is a thin wrapper. In this repository `deploy-apps.yaml` becomes a caller of the build workflow (its deploy mechanics stay with spec 005).

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: image facts (tag, digest, compressed size, layers, base digest, state `built`/`reused`) from the registry | `scripts/images/image-facts.sh` + `scripts/evidence/images_tables.py` | Ch. 5 §5.2.1.3; Appendix A.4 | Which images exist, that tags are content addresses, and what they cost to pull |
| E2 | Table: build and publish seconds per image (CI job and local), reuse run | `images.json`, CI `run.json` | Ch. 5 §5.2.1.3; Appendix B | Cost of the build stage; a second run builds nothing |
| E3 | Table: tag derivation (tree hash per repository, tag, equal?) and digests used by both scenarios | `scripts/images/image-tag.sh` in both repos, `images.json` of both runs | Ch. 4 §4.x (same applications); Ch. 6 threats to validity | Both scenarios deploy identical sources and the same digest |
| E4 | Table + log: smoke test per image (endpoint, status, non-root) and the failing-PR run (no push) | `scripts/images/smoke.sh`, CI run of a deliberately broken branch | Appendix A.4 / B | Images are tested before publish; a broken image never reaches the registry |
| E5 | Table: static checks and self-test (drift detection), parity result | `scripts/images/static-checks.sh`, `scripts/parity-check.sh` | Appendix A.4 | Pins and contract cannot drift; sources are identical |
| E6 | Table: pod image pull per cluster and image (pull seconds, ready seconds, image size) and the negative test (`ImagePullBackOff` reason and time) | `scripts/images/tests/cluster-pull.sh` | Ch. 5 §5.2.1.3; Ch. 6 fault scenario "bad image" | Anonymous pull works in dev, qa, prod; a bad tag has a defined failure signature |
| E7 | Screenshots: GHCR package pages (public, tags), Actions run page; terminal pages of the evidence run | headless browser (anonymous), `term_shot.py` | Appendix A.4; Ch. 5 figure | The registry shows public packages with `sha-` tags; the CI run is green |
| E8 | CI run data and job logs (build, reuse, broken PR), environment manifest | `gh run view`, `env_manifest.py` | Appendix E (data availability) | Reproducibility of the run |
| E9 | `figure-map.md`, `SHA256SUMS`, `screenshots/README.md` | by hand / `sha256sum` | Appendix E | Every number has a place and a source |

Runs, in order: (1) CI on pull requests in both repositories (build, no publish); (2) the deliberately broken branch (fails, nothing pushed);
(3) first publish from the push repository branch (`workflow_dispatch`, `publish=true`); (4) the same in the pull repository (all `reused`); (5) a second
run in the push repository (all `reused`); (6) the local evidence run (`make images-evidence`: static checks, local timed build, smoke, public pull,
three clusters, negative test) in each repository, from a clean committed tree, one after the other.

## Technical Context

**Language/Version**: Bash 5 (`set -euo pipefail`, shellcheck-clean), Python 3 stdlib for tables, Python 3.13 and PHP 8.4 inside images
**Primary Dependencies**: Docker Engine (host tool), curl, pinned `kind`/`kubectl`/`kustomize` (`scripts/ci/install-tools.sh`), base images pinned by digest in the Dockerfiles
**Storage**: GHCR (public packages), `images.json` per run
**Testing**: `scripts/images/static-checks.sh` (+ `--self-test`), `scripts/images/smoke.sh`, `scripts/images/tests/cluster-pull.sh`, CI workflow
**Target Platform**: Linux amd64 (GitHub `ubuntu-latest`, WSL2 host)
**Project Type**: infrastructure repository with small sample applications
**Performance Goals**: cold build < 10 min on a hosted runner, all reused < 2 min (SC-006)
**Constraints**: no PAT, no Docker Hub account, no cluster credentials in build or commit jobs, no `sudo`, public images, never overwrite a tag
**Scale/Scope**: 4 images, 3 applications, 2 repositories

## Constitution Check

| Principle | How this plan complies |
|---|---|
| I Reproducibility by pinning | base images by digest; exact dependency pins (full freeze); actions by commit SHA; tags are content addresses; `docs/versions.md` generated; static check finds drift |
| II Scenario parity | `src/`, workflow, scripts, contract and docs byte-identical (parity manifest); second repo reuses the first repo's images, so the digest is shared |
| III Git is the source of truth | the tag in the overlay is the only deployment input and is written by one tool (`set-overlay-tag.sh`) (the deploy workflow that commits and applies it is spec 005) |
| IV Fail loudly | registry errors are not "missing"; no `|| true`; smoke test blocks publish; explicit timeouts |
| V Least privilege, no secrets | `GITHUB_TOKEN` only, `packages: write` only on the publishing job, no PAT, no Docker Hub, non-root images, no pull secret needed (public) |
| VI Verifiable gates | static checks and self-test in `quality-gates`; smoke test before every publish; registry and cluster verification after |
| VII Measurement integrity | all numbers come from the scripts and CI (`images.json`, `docker`/`kubectl` events); evidence plan above |
| VIII Brownfield safety | names `app1`, `app2` and namespaces unchanged; repository names unchanged; registry path `ghcr.io/triplom/<image>` as in the constitution |
| IX Local-only blast radius | the cluster test runs the spec 002 scripts in a sandbox `HOME`, `--kubeconfig` everywhere, loopback guard; nothing touches `~/.kube/config` |

No violations. Deviations to confirm in review: content-addressed tags (D-TAG) and the PHP stand-in (D-PHP), both in the spec.

## Findings from the baseline check (2026-12-09)

| Finding | Evidence |
|---|---|
| P-23 | the two repositories build different programs called `app1` (gunicorn:8000 `ENV` versus Flask dev server:8080 + metrics:9090 `ENVIRONMENT`); `app2` differs as well; manifests assume their own variant |
| P-24 | `triplom/k8s-web-app-php` (the thesis' PHP app): Sylius 1.7.0 RC, PHP ^7.3, MySQL, 151 packages; the images hold no application code (source mounted at runtime) |
| P-25 | `apps/*/overlays/*` of the standard apps carry stale or placeholder tags (`pipeline-test`, `main-dcdaf90`) or no `images:` entry at all; the deploy `sed ... newTag` is then a silent no-op |
| registry state | `ghcr.io/triplom/app1` and `php-web-app` are public with legacy tags (`latest`, `main`, old `sha-*`); `app2` is not publicly readable |

## Design decisions

- **D1 Scripts hold the logic.** `scripts/images/{build,smoke,image-tag,registry-exists,set-overlay-tag,verify-public,image-facts}.sh`; the workflow only installs nothing, checks out, logs in and
  calls `build.sh`. Same code locally and in CI; testable without a runner.
- **D2 Content-addressed tag (D-TAG).** `image-tag.sh` = `sha-` + `git rev-parse HEAD:<context>` cut to 7 characters. Contexts contain only built files. Collision odds are negligible (28 bits over a handful of
  tags) and the existence check would reveal one.
- **D3 Existence check without ambiguity.** `registry-exists.sh` asks the registry API (`HEAD /v2/<name>/manifests/<tag>`) with an anonymous or a `GITHUB_TOKEN` bearer token; 200 -> 0, 404 -> 1, anything else
  (401 for a missing package is treated as 1 only when the token endpoint itself accepted the scope; otherwise 2) -> 2. `build.sh` aborts on 2. The check repeats right before `docker push`.
- **D4 Build once, in order.** `build.sh` plans (tags, states), builds missing images with `docker build` (BuildKit), runs all smoke tests, then pushes. No matrix and no artifacts between jobs: four small images
  build faster sequentially than the job start-up of a matrix, and a failure leaves the registry untouched.
- **D5 Labels at build time.** `--label` sets `org.opencontainers.image.{title,source,revision,version}` from the building repository and commit; they are not part of the tag (the tag is the source address), so the second
  repository reuses the image whose labels name the first builder (honest provenance).
- **D6 Dockerfile shapes.** `app1`/`app2`: `python:3.13-slim@sha256:...`, `pip install --no-cache-dir -r requirements.txt` from a full freeze, `USER 10001`, `gunicorn --workers 1 --threads 4 --bind 0.0.0.0:8080`, one port for the
  application and `/metrics` (a single worker keeps `prometheus_client` counters correct). PHP: `php:8.4-fpm-alpine@sha256:...` with `public/` baked in, `clear_env = no`, `USER 10001`, port 9000 (probe: TCP);
  `nginxinc/nginx-unprivileged:...-alpine@sha256:...` with a template `default.conf.template` (`FPM_UPSTREAM`, default `127.0.0.1:9000`), port 8080, `/healthz` (nginx alive) and `/health` (end to end through php-fpm).
- **D7 App contract** (`docs/app-contract.md`): environment `APP_NAME` (default = image name), `APP_VERSION` (baked: the image tag), `ENVIRONMENT` (default `development`), `LOG_LEVEL`; same for every app so the harness can run `app1` as `app3..app10`.
- **D8 Overlay tags via one tool.** `set-overlay-tag.sh <image> <tag> [env...]` runs `kustomize edit set image` in each overlay (pinned kustomize), so the key is the real image name and the format is always `newName` + `newTag`.
- **D9 Public images, owner UI step.** GHCR has no API to change visibility or Actions access; the first publish creates the package (private) when it does not exist; the owner switches each of four packages to public and adds both repositories with
  Write access (documented in `docs/images.md`). `verify-public.sh` fails until that is done.
- **D13 Callers own the push trigger.** `build-images.yaml` triggers on `pull_request` (build and smoke test), `workflow_dispatch` and `workflow_call`, not on `push`; `deploy-apps.yaml` (push repository) and
  `ci-pipeline.yaml` (pull repository) call it on pushes, so a source change never starts two builds. Publishing: caller on a push to `main`, dispatch with `publish=true`, or a pull request of this repository labelled
  `publish-images` (the way to publish before the merge: tags are content addresses, so what a branch publishes is exactly what `main` would publish). `workflow_dispatch` of a workflow file that is only on a branch is not possible.
- **D14 Existence answers.** Observed on GHCR (2026-12-09): a missing tag of a public package answers 404; a private or non-existent package answers 403 anonymously; authenticated with push scope a non-existent package answers 404 and an
  unreadable one 403. Hence `registry-exists.sh` exit 3 (denied): the build stops when publishing, and builds without reuse when not publishing.
- **D10 Node 24 actions pinned by commit SHA** (`actions/checkout`, `actions/upload-artifact`); no `docker/*` actions (plain `docker` CLI, one dependency less). `quality-gates.yaml` moves to the same pins (closes P-22 / L-25).
- **D11 Evidence run** `scripts/images/tests/images-evidence.sh --evidence DIR` (same wrapper pattern as spec 002: refuse a dirty tree, manifest first, tee, tables, screenshots, sums).
- **D12 Push deploy seam.** `deploy-apps.yaml` keeps its `deploy` job but its `build` job is `uses: ./.github/workflows/build-images.yaml` and the deploy job reads `needs.build.outputs.images` (fixes P-02); everything else in that job is spec 005.

## Interfaces

```
scripts/images/image-tag.sh <image>                       prints sha-<7hex>
scripts/images/registry-exists.sh [--auth] <image> <tag>  exit 0 exists | 1 not found | 2 error | 3 denied
scripts/images/build.sh [--plan] [--publish] [--rebuild-local] [--out DIR]   exit 0 | 1 failed | 2 pre-flight or registry error; writes images.json
scripts/images/smoke.sh app <name> <ref> | php <fpm-ref> <nginx-ref>
scripts/images/verify-public.sh [--json images.json]
scripts/images/image_facts.py <image> <tag>               JSON: digest, compressed size, layers, labels
scripts/images/set-overlay-tag.sh <image> <tag> [env ...] edit overlays (default: all environments)
scripts/images/static-checks.sh [--self-test]
scripts/images/tests/cluster-pull.sh [--json images.json] [--evidence DIR] [dev qa prod]   needs Docker; sandboxed (default: dev)
scripts/images/tests/images-evidence.sh --evidence DIR [--other DIR]
Exit codes: 0 ok | 1 check or build failed | 2 usage, pre-flight or registry error
```

## Files

```
src/app1/ src/app2/ src/php-web-app/fpm/ src/php-web-app/nginx/        (Dockerfile, .dockerignore, code, pins)
scripts/images/*.sh  scripts/images/images.tsv  scripts/images/tests/*.sh  scripts/evidence/images_tables.py
.github/workflows/build-images.yaml  .github/workflows/quality-gates.yaml (Node 24, static checks)
docs/app-contract.md  docs/images.md  docs/versions.md (generated)  scripts/gen-versions-doc.sh (base images, pins)
scripts/parity-files.txt  .quality-gates/*  Makefile (images-*)  versions.env (none new: base pins live in the Dockerfiles)
specs/003-ghcr-image-pipeline/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
.github/workflows/deploy-apps.yaml (build job replaced by a call)  apps/{app1,app2}/base (image without tag) and overlays (images:)
removed: apps/{app1,app2}/{Dockerfile,app.py,requirements.txt,README.md} (moved to src/)
```

## Baseline impact (ratchet)
Expected to disappear from `.quality-gates/known-failures.txt`: the `I-mutable-reference` entries of the base deployments of `app1` and `app2` and of `deploy-apps.yaml` (Docker Hub, `latest`), and the `SC2086` entry of `deploy-apps.yaml` if its lines are replaced. The exact numbers are recorded in the evidence run after the change.

## Orphaned trigger (outside this spec)
None in this repository: `promote-apps.yaml` is triggered by hand.

## Risks
- The first publish needs the owner's GHCR package settings (D9); until then CI cannot publish new tags from the second repository -> documented, `verify-public.sh` fails loudly, nothing silent.
- Docker Hub rate limits on a hosted runner when pulling base images -> failure is visible; re-run is the remedy (no fallback registry).
- Two repositories publishing the same new tag at the same moment -> pre-push check and the parity check on digests; the procedure publishes from one repository first (evidence run order).
- Python wheels for the pinned freeze must exist for linux/amd64 on 3.13 -> verified by the build itself (`pip install` from the freeze) before pinning.
