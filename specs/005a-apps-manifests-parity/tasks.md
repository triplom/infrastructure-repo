# Tasks: Application manifests that render and match the pull repository

**Rule**: acceptance checks are written before what they check (constitution VI).

## Phase 1: Checks first
- [ ] T001 [US2] Parity self-test cases (tag masked, patch/namespace/extra file reported) and the entry `~apps/`; run and see them FAIL (no masking yet)
- [ ] T002 [US1] Save the differences of `apps/` before the change (`raw/parity-before.txt`) and the render result before (`raw/render-before.tsv`)
## Phase 2: Implementation
- [ ] T003 [US2] `parity-check.sh`: `~dir/` entries with the tag mask
- [ ] T004 [US1] Replace `apps/app1`, `apps/app2`, `apps/php-web-app` with the pull repository's; fix what the gates find
- [ ] T005 [US1] Remove the P-16 (and the P-17 of these files) from the baseline with `--update-baseline`
## Phase 3: Verification and delivery
- [ ] T006 Local: all CI steps, parity against the pull repository (before and after), evidence tables, figure map
- [ ] T007 Counterpart PR in the pull repository (identical `parity-check.sh` and `parity-files.txt`); PRs (not merged); owner's go-ahead
