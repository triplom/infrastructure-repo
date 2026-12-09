# Feature Specification: GHCR image pipeline (infrastructure-repo, push scenario)

**Feature Branch**: `003-ghcr-image-pipeline`

**Created**: 2026-12-09

**Status**: Draft (awaiting owner review)

**Input**: User description: "Content-addressed, immutable, public GHCR images for the standard app set (app1, app2,
dual-container PHP app) built by one workflow, with canonical sources identical in both scenarios"

**Issue**: triplom/infrastructure-repo#5 | **Counterpart**: triplom/infrastructure-repo-argocd#5 | **Milestone**: M1 Artefacts | **Depends on**: 001, 002

**Baseline findings**: P-01, P-02, P-12 and the new P-23 to P-25 (see `specs/000-sdd-bootstrap/baseline.md`); P-16 (overlay `kustomize build`) stays with spec 005

## Clarifications (owner decisions of 2026-12-09, and design decisions to confirm in review)

- **Owner**: the standard app set is `app1`, `app2` and a dual-container PHP app; sources live in `src/<app>` and manifests in
  `apps/<app>` in both repositories; images are **public** on GHCR (no pull secret).
- **To confirm (D-PHP)**: the PHP app is a small purpose-built **stand-in** (nginx + php-fpm), not the Sylius shop of
  `triplom/k8s-web-app-php`. Facts checked on 2026-12-09: that repository is Sylius 1.7.0 on PHP ^7.3 (end of life), 151
  Composer packages, needs MySQL and a persistent volume, and its two images contain no application code (source is mounted at
  runtime), so it cannot be deployed as an immutable image pair. The experiment compares delivery mechanisms, not
  applications; a stand-in keeps the dual-container architecture (two images, FastCGI between them) without a database, an
  unsupported runtime or image-size noise in the measured deployment time. The thesis text names the stand-in in v14.
- **To confirm (D-TAG)**: image tags are content addresses: `sha-` plus the first 7 hex characters of the Git tree hash of the
  image's build context (`git rev-parse HEAD:src/app1`). Identical sources in both repositories give identical tags, so the
  second repository finds the image already published and **reuses it**: both scenarios deploy the same digest (constitution II).
  It is still an immutable `sha-<short>` tag (constitution I).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One application source, identical in both scenarios (Priority: P1)

As the repository owner, I want `app1`, `app2` and the PHP app to exist once, in `src/`, byte-identical in the push and
the pull repository, with one documented contract (ports, endpoints, environment variables), so that the two
scenarios deploy the same applications and only the delivery mechanism differs.

**Why this priority**: v13 builds two different programs under the same name `app1` (gunicorn on port 8000 with `ENV` in the
push repository; the Flask development server on 8080 plus a metrics server on 9090 with `ENVIRONMENT` in the pull repository).

**Independent Test**: `scripts/parity-check.sh --other <other repo>` reports 0 differences for `src/` and
`docs/app-contract.md`; `scripts/images/static-checks.sh` passes.

**Acceptance Scenarios**:

1. **Given** both repositories on this feature, **When** the parity check runs from either side, **Then** every file under
   `src/` is identical.
2. **Given** a source file changed in one repository only, **When** the parity check runs, **Then** it fails and names the file.
3. **Given** `docs/app-contract.md`, **When** the static checks run, **Then** the ports, user and image names in it equal the
   Dockerfiles and `scripts/images/images.tsv`.

---

### User Story 2 - Immutable, content-addressed images, built once (Priority: P1)

As the repository owner, I want every image tagged by a hash of its own source and never rebuilt or overwritten, so that a tag always
means the same bytes and the push and pull scenarios run the same digest.

**Why this priority**: v13 published `latest` and a build tag that the deploy step did not use (`sha-$(git rev-parse --short HEAD)`
versus `sha-${{ github.sha }}`), so the deployed tag did not exist.

**Independent Test**: build and publish twice from the same commit; the second run builds nothing and reports every image `reused`
with the same digest; running the workflow in the other repository (same sources) also reuses it.

**Acceptance Scenarios**:

1. **Given** unchanged sources, **When** the workflow runs again, **Then** it reports `reused` for every image and pushes nothing.
2. **Given** a change inside `src/app1/`, **When** the workflow runs, **Then** only `app1` gets a new tag; the other images are `reused`.
3. **Given** the tag already exists in the registry, **When** a build would push it, **Then** the push is refused and the job fails.
4. **Given** the registry cannot be reached or answers with an error other than "not found", **When** the existence check runs,
   **Then** the job fails; it never assumes "missing".
5. **Given** identical sources in the other repository, **When** its workflow runs, **Then** it computes the same tags and reuses the images.

---

### User Story 3 - One workflow, tested before publish (Priority: P1)

As the repository owner, I want one workflow that builds every image, starts it, checks its endpoints and only then publishes, usable
from pull requests (no publish), from `main`, by hand and by other workflows, so that no broken image reaches the registry and no
caller recomputes a tag.

**Why this priority**: v13 had two competing CI pipelines on the pull side (GHCR and Docker Hub, concurrent commits to `main`) and a
build that was never tested.

**Independent Test**: a pull request that breaks `/health` of `app1` fails the workflow before any push; the same workflow on `main`
publishes only after the smoke test passed.

**Acceptance Scenarios**:

1. **Given** a pull request, **When** the workflow runs, **Then** images are built and smoke-tested and nothing is pushed.
2. **Given** an image whose `/health` fails, **When** the workflow runs, **Then** it fails and publishes no image of that run.
3. **Given** a successful publish, **When** a caller reads the workflow output, **Then** it holds each image's reference, tag, digest and
   `built` or `reused` state; callers use these values and never compute a tag.
4. **Given** any workflow that builds images, **Then** it contains no Docker Hub login, no personal access token, no kubeconfig,
   no `argocd` CLI and no self-hosted runner label.

---

### User Story 4 - Clusters pull the images anonymously; a bad tag fails visibly (Priority: P2)

As the repository owner, I want proof that pods in the dev, qa and prod clusters pull every image without credentials and that a
missing tag ends in `ImagePullBackOff`, so that the fault-injection scenario "bad image" of the experiment has a defined failure.

**Why this priority**: the experiment's reliability metric (false success under a bad image) needs a known failure signature.

**Independent Test**: `scripts/images/tests/cluster-pull.sh` creates the clusters with the spec 002 scripts, runs one pod per image, then a
pod with a nonexistent tag, and tears everything down.

**Acceptance Scenarios**:

1. **Given** a cluster and the published images, **When** a pod per image is created without `imagePullSecrets`, **Then** each reaches
   Running (Ready for apps and nginx) and the pull duration is recorded from the pod events.
2. **Given** a tag that does not exist, **When** a pod uses it, **Then** it shows `ErrImagePull` then `ImagePullBackOff` and never becomes Ready.
3. **Given** a clean Docker configuration, **When** `docker pull` runs for each image, **Then** it succeeds anonymously.

---

### User Story 5 - The deploy workflow takes its tag from the build output (Priority: P2)

As the repository owner, I want `deploy-apps.yaml` to call the build workflow and use its output, so that the tag deployed is the tag
built (finding P-02). What the deploy job does to the cluster stays with spec 005.

**Why this priority**: removes the Docker Hub path and the build/deploy tag mismatch without waiting for the full deploy redesign.

**Independent Test**: `actionlint` and the static checks pass; `deploy-apps.yaml` has no `docker.io`, `latest` or `github.sha` tag logic.

**Acceptance Scenarios**:

1. **Given** `deploy-apps.yaml`, **Then** its build job is a call to `.github/workflows/build-images.yaml` and its deploy job reads `needs.build.outputs.images`.
2. **Given** the repository, **Then** no workflow or manifest references Docker Hub for the standard apps.

---

### User Story 6 - Evidence for the thesis (Priority: P2)

As the author, I want every build, publish, pull and test of this feature to leave evidence in the format of `docs/evidence.md`, so
that chapter 5, appendix A.4 and appendix B can cite tables, figures and screenshots that were produced, not typed.

**Independent Test**: the evidence directory holds every file of FR-014 and `sha256sum -c SHA256SUMS` passes.

---

### Edge Cases

- Base image digest not resolvable or Docker Hub rate limit during a build -> the build fails with the cause (retry is a CI re-run, never a silent fallback).
- A tag exists but was pushed by the other repository at the same moment (race) -> the pre-push check refuses; the parity check compares registry digests afterwards.
- Pull request from a fork: the token is read-only; the workflow builds and tests, skips publishing, needs no secret.
- A file added to a build context (for example a README) changes the tree hash and therefore the tag: contexts hold only what is built; documentation lives in `docs/`.
- Legacy tags in the existing public packages (`latest`, `main`, `sha-<old commit>`) stay untouched by automation and are never referenced; deleting them is an owner decision.
- `external-app1` and `external-app2` are not in the standard set: their sources stay where they are and are not built here.
- Linux amd64 only (same scope as the rest of the toolchain).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The repository MUST contain the canonical sources `src/app1`, `src/app2`, `src/php-web-app/fpm` and
  `src/php-web-app/nginx`, byte-identical in both repositories (listed in `scripts/parity-files.txt`; the Dockerfiles and sources of
  `app1` and `app2` move out of `apps/`).
- **FR-002**: Every Dockerfile MUST pin its base image by digest, install only exactly pinned dependency versions, run as a non-root
  user, have a `.dockerignore`, contain no secret and no `latest` reference, and receive OCI labels (title, source, revision, version) at build time.
- **FR-003**: `docs/app-contract.md` MUST define for each image: name, base, port, user, endpoints, environment variables and probes; the static
  checks MUST compare it with the Dockerfiles and `scripts/images/images.tsv`.
- **FR-004**: `scripts/images/images.tsv` MUST be the only list of images (name, build context); `scripts/images/image-tag.sh <image>`
  MUST print `sha-` plus the first 7 hex characters of `git rev-parse HEAD:<context>` and nothing else.
- **FR-005**: A tag that exists in the registry MUST never be pushed again. `scripts/images/registry-exists.sh` MUST exit 0 (exists), 1
  (not found) or 2 (any other answer) and the build MUST fail on 2; the existence check MUST run again immediately before each push.
- **FR-006**: `.github/workflows/build-images.yaml` (identical in both repositories) MUST run on pull requests (no publish), on `main`
  pushes that touch `src/**`, `scripts/images/**` or the workflow, on `workflow_dispatch` (input `publish`) and on `workflow_call`; it MUST declare
  `permissions: contents: read` with `packages: write` only on the publishing job, a `concurrency` group, a timeout and
  actions pinned by commit SHA that run on Node 24; it MUST call `scripts/images/build.sh` so that local and CI builds are the same code.
- **FR-007**: `scripts/images/build.sh` MUST, for every image: compute the tag, skip the image if the tag exists (`reused`), otherwise build it,
  start it and check its endpoints (`scripts/images/smoke.sh`), and only after all smoke tests passed publish the new images
  (when publishing is enabled). It MUST write `images.json` (name, reference, tag, digest, `built` or `reused`, build seconds,
  compressed size) and print one `IMAGE <name> <tag> <state>` line per image.
- **FR-008**: The workflow MUST expose `images.json` as the output `images` and as an artifact; callers MUST use it and never compute a tag.
- **FR-009**: `scripts/images/smoke.sh` MUST check, for `app1` and `app2`: `/` returns JSON with `app`, `version` and `environment`, `/health` returns
  200 with status `ok`, `/metrics` returns Prometheus text, and the process does not run as root; for the PHP pair: `/` and `/health` through nginx and php-fpm return 200.
- **FR-010**: The images MUST be public. `scripts/images/verify-public.sh` MUST pull each published image with an empty Docker configuration; no manifest of
  the standard apps may contain `imagePullSecrets`.
- **FR-011**: `scripts/images/tests/cluster-pull.sh` MUST, for the clusters it is given, create them with `kind/setup-kind.sh` in a sandbox, run one pod per image
  without pull secrets, record pull duration and readiness, run a pod with a nonexistent tag and require `ImagePullBackOff` without Ready, record
  everything as evidence and tear the clusters down.
- **FR-012**: Base Deployments of `app1` and `app2` MUST reference `ghcr.io/triplom/<image>` without a tag; every overlay MUST set
  `newTag: sha-<7 hex>` for every image of its base; no `latest`, `main`, placeholder or Docker Hub reference MAY remain for the standard
  apps; `scripts/images/set-overlay-tag.sh` MUST be the only tool that writes these tags. The initial tags of all environments are the first published tags.
- **FR-013**: `deploy-apps.yaml` MUST call `build-images.yaml` for its build job, take the tags from `needs.build.outputs.images`, and contain no Docker Hub,
  `latest` or `github.sha` tag logic. Deployment mechanics, `|| true` and simulation paths remain with spec 005.
- **FR-014**: Every build, publish, pull and test of this feature MUST leave evidence in `specs/003-ghcr-image-pipeline/evidence/` as defined in `docs/evidence.md`:
  transcripts, raw CSV/TSV/JSON (image facts, build and pull durations, digests, parity), environment manifest from a clean committed tree,
  generated tables, terminal and browser screenshots (CI run, GHCR package pages), CI run evidence, `figure-map.md` and `SHA256SUMS`.
- **FR-015**: `docs/versions.md` MUST list the base image digests and dependency pins (generated from the Dockerfiles and requirement files);
  `scripts/images/static-checks.sh` MUST fail on drift and have a self-test with deliberate drifts.
- **FR-016**: The ratchet baseline MUST shrink by every entry this feature fixes and the gates MUST pass; `quality-gates.yaml` MUST use Node 24 actions and run
  the new static checks and their self-test.

### Key Entities

- **Image**: a named build context (`app1`, `app2`, `php-web-app-fpm`, `php-web-app-nginx`) with a content-addressed tag and a digest.
- **Content-addressed tag**: `sha-` + 7 hex of the Git tree hash of the build context.
- **images.json**: the machine-readable result of one workflow run.
- **App contract**: `docs/app-contract.md`, the interface between the images and every manifest.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: `scripts/parity-check.sh` reports 0 differences between the repositories; the static checks pass and detect each of at least six deliberate drifts.
- **SC-002**: Running the workflow twice from the same commit builds nothing the second time (every image `reused`, same digests); the other repository computes the same tags
  and reuses the images; the registry digest of each tag equals the digest recorded by the run that built it.
- **SC-003**: A pull request with a broken endpoint fails before any push; evidence shows the failure log and the registry unchanged.
- **SC-004**: Anonymous `docker pull` of every image succeeds; pods in dev, qa and prod start every image with no pull secret; the nonexistent tag ends in `ImagePullBackOff`; pull durations are tabulated.
- **SC-005**: No workflow or manifest of the standard apps references Docker Hub, `latest`, `main`, a placeholder tag, `KUBECONFIG` in a build or commit job, or `imagePullSecrets`.
- **SC-006**: The build workflow completes in under 10 minutes on a GitHub-hosted runner (cold) and in under 2 minutes when everything is reused.
- **SC-008**: The evidence directory contains every file of FR-014 and its SHA-256 sums verify; `figure-map.md` assigns every table and screenshot to a thesis location.
- **SC-009**: The known-failure baseline shrinks by the entries this feature fixes and the gates pass.

## Assumptions

- Images are public: no pull secret exists. The visibility of a GHCR package, and which repositories may write to it ("Manage Actions access"), can only be
  changed in the GitHub web interface; the owner does this once per package (`app1`, `app2`, `php-web-app-fpm`, `php-web-app-nginx`) and the spec's
  owner checklist lists it. Until then a repository that lacks write access can still reuse images that already exist.
- Pins at the time of writing: Python 3.13 slim, PHP 8.4 FPM alpine, `nginxinc/nginx-unprivileged` stable alpine; digests are in the Dockerfiles. Updating a base image is a
  deliberate source change, which produces a new tag.
- Single platform (linux/amd64); no signing or SBOM in this spec (recorded as a follow-up for the security analysis, RQ3).
- Docker Hub is used only to read official base images; no Docker Hub account or secret is involved.
- Overlay contents other than the image tags (`configMapGenerator` defects P-16, promotion, per-environment settings) belong to specs 005 and 007.
- The harness (spec 010) deploys `app1` several times under different names for N = 3, 5, 10 applications; the contract therefore lets `APP_NAME` be set at run time.
- Manifests of the PHP app in this repository (base, overlays, namespaces) are created by spec 005; here only its images exist.
