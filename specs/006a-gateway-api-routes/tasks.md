# Tasks: Gateway API routes for the applications and a pinned Gateway API CRD bundle

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [ ] T001 [US1] `scripts/platform/tests/crds_test.sh` (local `file://` bundles: good, tampered, wrong version, non-loopback `--apply`) and its raw outputs; run and see them FAIL (no script yet)
- [ ] T002 [US2] `scripts/platform/tests/static-checks.sh` + `static_checks.py` with `--self-test` (deliberate defects: an Ingress, a wrong parent, a foreign hostname, a missing route, a changed pin); run and see them FAIL
- [ ] T003 [US2] Save the rendered objects of every overlay before the change (`evidence/raw/render-before.tsv`)
## Phase 2: Implementation
- [ ] T004 [US1] `versions.env` pins, `scripts/gen-versions-doc.sh`, `docs/versions.md`
- [ ] T005 [US1] `scripts/platform/gateway-api-crds.sh` (download, verify, cache, `--apply`)
- [ ] T006 [US2] The nine `httproute.yaml` files, the kustomizations, `docs/app-contract.md`
- [ ] T007 [US3] `acceptance.sh`, `real-runs.sh`: install the CRDs with the shared script; the route table in `evidence_tables.py`
- [ ] T008 `quality-gates.yaml` runs the new static checks; `parity-files.txt`; baseline entry P-26; ratchet
## Phase 3: Verification and delivery
- [ ] T009 Local: every CI step, parity against the pull repository, the acceptance test on three KIND clusters, evidence tables, figure map
- [ ] T010 Counterpart PR in the pull repository (shared files identical; AppProject, `argocd-cm`, root test); its real run
- [ ] T011 PRs (not merged); hosted CI; CI evidence and screenshots; owner's go-ahead
