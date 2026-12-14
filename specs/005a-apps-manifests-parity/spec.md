# Feature Specification: Application manifests that render and match the pull repository

**Feature Branch**: `005a-apps-manifests-parity`

**Created**: 2026-12-14

**Status**: Draft (awaiting owner review)

**Input**: Issue triplom/infrastructure-repo#37; baseline findings P-16, P-17, P-25 (push side); constitution II (scenario parity: applications, images, overlays identical; a parity check script MUST exist and run in CI); owner rule: every deployment, test and metric needs evidence (`docs/evidence.md`), planned before implementing.

**Milestone**: M1 Artefacts | **Prerequisite of**: 005 (push CD workflows: the pipeline can only apply what renders) | **Depends on**: 003 (images), pull spec 003 (its repaired manifests, merged) | **Counterpart**: the pull repository receives only the identical `scripts/parity-check.sh` and `scripts/parity-files.txt`

## Facts that shape this spec (checked on 2026-12-14)
- **No application overlay of this repository renders**: `kustomize build apps/<app>/overlays/<env>` fails for all six (`configMapGenerator` with `behavior: merge` for `<app>-config`, which the base does not define). They are the 12 P-16 entries (6 `kustomize`, 6 `kind-smoke`) of `.quality-gates/known-failures.txt`. The legacy `deploy-apps` never noticed: it ends in "simulation mode" and `|| true`.
- **The manifests of the two repositories differ in every file** (base deployments: replicas, probes, ports, labels, annotations, resource limits; overlays: patches, ingress, `images:`), and `apps/php-web-app` does not exist here. The pull repository repaired and live-tested its manifests in its spec 003 (all overlays render, immutable tags, the three KIND clusters run them).
- The experiment premise is "the same applications in both scenarios; only the delivery mechanism differs" (constitution II). A tag is the promoted *release* of an environment, i.e. state: the two repositories may legitimately differ in the `newTag:` values of their overlays at a given moment, and nowhere else.
- The monitoring components of the pull repository (`apps/alertmanager`, `grafana`, `prometheus`) are not applications of the experiment; they belong to #9 (007) here and to pull 008.
- `scripts/parity-check.sh` compares files byte for byte; it has no way to say "identical except the image tags".

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Every application overlay renders (Priority: P1)
As the maintainer I want `apps/app1`, `apps/app2` and `apps/php-web-app` to render for dev, qa and prod, so that the CD of spec 005 has something to apply.

**Independent Test**: `kustomize build` of each of the nine overlays exits 0; the rendered Deployments reference only `ghcr.io/triplom/<image>:sha-<7 hex>` images listed in `scripts/images/images.tsv`; kubeconform and the KIND server-side dry run accept them.

**Acceptance Scenarios**:
1. **Given** the manifests of the pull repository, **When** they are copied here, **Then** all nine overlays build, the 12 P-16 entries and the P-17 entries of these files leave `.quality-gates/known-failures.txt` (the ratchet only deletes) and no new failure appears.
2. **Then** no rendered image uses `latest` or a placeholder tag, and every image name is one of `images.tsv` (the existing images static checks stay green and cover the new overlays).

### User Story 2 - Parity is enforced, with tags allowed to differ (Priority: P1)
As the experimenter I want the parity check to prove the applications are the same in both scenarios while letting the tags of the overlays differ, so that the premise of the comparison is checked, not assumed.

**Independent Test**: with `~apps/` in the manifest, `parity-check.sh --self-test` shows: identical copies pass; a different `newTag:` is not a difference; a different patch, namespace, port or file is; an extra application directory is reported.

**Acceptance Scenarios**:
1. **When** `parity-check.sh --other <pull repo>` runs after the pull repository received the identical script and list, **Then** it reports no difference.
2. **When** an overlay's `kustomization.yaml` differs in anything but the value of a `newTag:` line, **Then** it is reported; every other file under `apps/` is compared byte for byte.

### User Story 3 - Evidence for the thesis (Priority: P2)
What differed, that nothing differs now, that everything renders, in the evidence format.

## Edge Cases
- An overlay with several images (`php-web-app`: fpm and nginx): every `newTag:` line is masked, nothing else.
- A tag that differs because one repository promoted a release the other did not yet: allowed by design; the parity check does not hide *which* image, it hides only the value.
- The self-test must not depend on the pull repository being present.

## Requirements *(mandatory)*

### Functional Requirements
- **FR-001**: `apps/app1`, `apps/app2` and `apps/php-web-app` (base, dev, qa, prod) MUST be taken from the pull repository; no file of the old push manifests that the pull repository does not have may remain in those directories.
- **FR-002**: `scripts/parity-check.sh` MUST support a manifest entry `~<dir>/` meaning every file below the directory, compared byte for byte except that in `kustomization.yaml` files the value of every `newTag:` line is masked; the entry `~apps/` MUST be in `scripts/parity-files.txt`; `--self-test` MUST cover the cases of User Story 2.
- **FR-003**: Every overlay MUST pass `kustomize build`, kubeconform and the KIND server-side dry run (the existing gates); the corresponding known failures MUST be removed from the baseline.
- **FR-004**: The images static checks MUST cover the new overlays (names from `images.tsv`, immutable tags, no `latest`).
- **FR-005**: Evidence per `docs/evidence.md` in `specs/005a-apps-manifests-parity/evidence/`.

## Success Criteria *(mandatory)*
- **SC-001**: nine of nine overlays render; the known-failures baseline loses at least the 12 P-16 entries and gains none.
- **SC-002**: `parity-check.sh --other <pull>` finds no difference once both repositories carry the change; before it, it lists every differing file.
- **SC-003**: the parity self-test passes with the four new cases and fails when the masking is broken.

## Assumptions
- Applying the manifests to a cluster (the ServiceMonitor CRD they need, rollout, health) is spec 005's evidence; this spec proves rendering, validation and parity.
- The two repositories keep the same `src/` (shared files), so the same tags name the same images.
