# Specification quality checklist: PHP demo front page

**Created**: 2026-12-09 | **Spec**: [spec.md](../spec.md) | **Repository**: infrastructure-repo

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers
- [x] All mandatory sections completed
- [~] Technology-agnostic: PHP, nginx and Kubernetes are the subject of the feature, so the requirements name them; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (FR-001 to FR-007; see the coverage list below)
- [x] Success criteria are measurable (SC-001 to SC-005)
- [x] Edge cases identified (unset variables, HTML characters, php-fpm down, unchanged nginx image)
- [x] Scope bounded (the delivery by GitHub Actions and ArgoCD, and the PHP manifests of the push repository, belong to specs 004 to 007; the Sylius app was investigated and rejected)
- [x] Dependencies and assumptions identified (spec 003 pipeline and tags; spec 002 clusters)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `scripts/images/smoke.sh` (page, JSON, 404, refresh, no external file, escaping, non-root), `scripts/images/tests/build-flow.sh` (section 9: a broken page blocks the publish), `scripts/images/tests/cluster-pull.sh` (pair pod, page through the pod), `scripts/images/static-checks.sh`
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-09)
Coverage, requirement to executable check:
- FR-001 page content: smoke (HTML, name, version, environment), no script and no external file, escaping of every value (hostile values through the PHP CLI of the image); cluster test (tag and environment in the page of a pod).
- FR-002 badge and refresh: refresh checked by smoke; environment badge checked by the cluster test (`<span class="env">` with the environment); **the colour per environment has no executable check** and is verified only by the screenshots (dev blue, qa amber, prod green). Accepted: it is cosmetic.
- FR-003 JSON and 404: smoke. FR-004 contract and smoke: `docs/app-contract.md`, smoke, build workflow gate. FR-005 pair pod: cluster test and `cluster-pull-page.csv` (also on hosted runners, `CPAGE` lines). FR-006 identical sources and reuse: parity check, tags in both repositories, `ci/reuse-*`. FR-007: this directory.
- SC-001 deliberate break fails the build: build-flow section 9 (escaping removed, exit 1, tag not published). SC-002 to SC-005: `cluster-pull-page.csv`, `registry-facts.jsonl`, `SHA256SUMS`.

Findings that changed the work (all fixed, each with a check):
1. The first version of the smoke test checked only the content type, name, version and environment: FR-001 and FR-002 promised HTML escaping, a 5 s refresh and no external file, none of them tested. Three checks were added and proven by a throw-away mutation (page without escaping, with an external stylesheet and without the refresh tag: exactly those three checks failed, all others passed), then kept as a permanent test (build-flow section 9).
2. The new smoke checks called `report` with three arguments and crashed under `set -u` (`$4: unbound variable`, found by the first run); they now pass a detail.
3. The plan E1 (a second version of the page) cannot be shown before a delivery spec rolls a change out; amended in `plan.md` and `evidence/figure-map.md`.
4. Residual, not fixed on purpose: the Dockerfile header comment of `php-web-app-fpm` still says "stand-in"; editing it would change the image tag and invalidate the published image and the screenshots. It is corrected the next time the source changes.
