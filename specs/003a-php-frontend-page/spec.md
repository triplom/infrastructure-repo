# Feature Specification: PHP demo front page (infrastructure-repo, push scenario)

**Feature Branch**: `003a-php-frontend-page`

**Created**: 2026-12-09

**Status**: Draft (awaiting owner review)

**Input**: Owner, 2026-12-09: "the php app is only a demo to prove that automation works; make it smaller and simpler: an up-and-running simple front-end page,
deployable by GitHub Actions and ArgoCD on our local KIND clusters"

**Issue**: triplom/infrastructure-repo#19 | **Counterpart**: triplom/infrastructure-repo-argocd#37 | **Milestone**: M1 Artefacts | **Depends on**: 003

**Baseline findings**: P-24 (the PHP app); the Sylius alternative was investigated and rejected (see the issue).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - The page shows what is deployed (Priority: P1)

As the repository owner, I want the PHP app to show a simple HTML page with its name, its **image version (the tag)**, the environment, the pod hostname and the
PHP version, so that after a deployment I can see in a browser that the new version is running.

**Why this priority**: the demo exists to prove that the delivery automation works; a visible version is the proof.

**Independent Test**: start the published image pair, open `/`: the page shows the image tag as version; start a pod with another tag: the page shows that one.

**Acceptance Scenarios**:

1. **Given** the pair running, **When** `GET /` is requested, **Then** it returns 200 `text/html` and the page contains the app name, the version, the environment, the hostname and the PHP version (all HTML-escaped).
2. **Given** `ENVIRONMENT=qa`, **Then** the page shows `qa` in an environment badge; each of `dev`, `qa`, `prod` has its own badge colour.
3. **Given** any other path, **Then** the answer is 404 (not the page).
4. **Given** the page, **Then** it needs no JavaScript and no external file: one response, inline style, readable on a phone.

---

### User Story 2 - The same facts as JSON for scripts (Priority: P1)

As the experiment harness, I want `GET /api/info` to return the same facts as JSON, so that scripts can read the deployed version without parsing HTML.

**Acceptance Scenarios**:

1. **Given** the pair running, **When** `GET /api/info` is requested, **Then** it returns 200 JSON with `app`, `version`, `environment`, `php` and `hostname`.
2. **Given** the old stand-in contract (`GET /` JSON), **Then** it is replaced: `/` is HTML, `/api/info` is JSON (documented in `docs/app-contract.md`).

---

### User Story 3 - The pair runs as one pod in a KIND cluster (Priority: P2)

As the repository owner, I want proof that the two containers work together as one pod (nginx reaches php-fpm on `127.0.0.1:9000`) in a KIND cluster, so that the manifests of the delivery specs can use that topology.

**Acceptance Scenarios**:

1. **Given** a cluster and the published images, **When** the cluster test runs a pod with both containers, **Then** the pod becomes Ready and the page, fetched through the pod, shows the image tag and the environment given to the pod.
2. **Given** the page fetched from the pod, **Then** the fetch time and the version are recorded as evidence.

---

### User Story 4 - Evidence for the thesis (Priority: P2)

As the author, I want screenshots of the page (from the images and from a KIND pod), tables and CI runs in the evidence format, so that chapter 4 and 6 can show the demo application.

### Edge Cases

- `APP_VERSION`, `APP_NAME`, `ENVIRONMENT` unset -> defaults `dev`, `php-web-app`, `development` (the page still renders).
- Values containing HTML characters -> escaped.
- php-fpm down -> `/health` fails (readiness), `/healthz` stays 200 (liveness).
- The nginx image is unchanged by this feature; its tag stays and the image is reused.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `GET /` MUST return 200 `text/html; charset=utf-8` with app name, version, environment, hostname, PHP version and the render time (UTC); every value HTML-escaped; inline CSS only; no JavaScript, no external request.
- **FR-002**: The page MUST show the environment as a badge with a colour per `dev`, `qa`, `prod` (neutral for any other value) and MUST refresh itself every 5 seconds so a rollout can be watched.
- **FR-003**: `GET /api/info` MUST return 200 JSON with `app`, `version`, `environment`, `php`, `hostname`; any other path except `/health` and `/healthz` MUST return 404.
- **FR-004**: `docs/app-contract.md` MUST describe the new endpoints; `scripts/images/smoke.sh` MUST check the page (status, content type, name, version, environment) and the JSON; the build workflow therefore blocks a broken page.
- **FR-005**: `scripts/images/tests/cluster-pull.sh` MUST run the pair as one pod with two containers, wait for Ready, fetch the page through `kubectl port-forward`, require the image tag and environment in it and record `cluster-pull-page.csv`.
- **FR-006**: The sources of the app MUST stay byte-identical in both repositories; the new fpm tag MUST be published once and reused by the other repository; the nginx image MUST be unchanged.
- **FR-007**: Evidence per `docs/evidence.md` in `specs/003a-php-frontend-page/evidence/`.

### Key Entities
- **Front page**: the HTML answer of `/`. **Info endpoint**: `/api/info`. **Pair pod**: one pod, containers `nginx` and `php-fpm`.

## Success Criteria *(mandatory)*

- **SC-001**: The smoke test passes for the page and the JSON; a deliberate break of either (wrong version, missing name) fails it.
- **SC-002**: In a KIND cluster the pair pod is Ready and the fetched page shows the image tag (recorded for dev, qa and prod with their environment names).
- **SC-003**: The second repository reuses the new fpm tag (identical digest) and the nginx image.
- **SC-004**: The evidence directory holds screenshots of the page from the images and from a pod, tables, CI runs, figure map, and its checksums verify.
- **SC-005**: The page works with the pod's own `ENVIRONMENT` value, so the delivery specs can show dev, qa and prod side by side.

## Assumptions

- The delivery by GitHub Actions (push) and ArgoCD (pull) is built in specs 004 to 007; this feature provides the application they deploy and the visible proof.
- Images, tags, registry and pipeline are those of spec 003; the Sylius app of `triplom/k8s-web-app-php` is not used.
