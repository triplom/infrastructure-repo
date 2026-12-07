# Spec 000 — SDD bootstrap (infrastructure-repo)

**Status:** In review | **Milestone:** M0 Bootstrap | **Labels:** sdd, scenario:push

## Problem
Thesis v13 (Chapters 4-6 and Appendices A-D) describes artefacts that do not match this repository
and could not have produced the reported results (see `baseline.md`). Rebuilding them needs a
traceable, reviewable process before any code changes.

## Scope of this change (no functional change)
- Initialise spec-kit (`.specify/`, `.opencode/commands/`, spec-kit 1.2.0)
- Ratify the project constitution (`.specify/memory/constitution.md`, v1.0.0)
- Record the brownfield baseline (`baseline.md`) and its must-not-change list
- Add issue and pull-request templates and a short `AGENTS.md`
- Nothing under `apps/`, `infrastructure/`, `kind/`, `.github/workflows/` is modified

## Acceptance criteria
1. `specify check` runs and `.specify/init-options.json` records `speckit_version: 1.2.0`.
2. Constitution has no unresolved placeholders; principles I-VIII and governance are present.
3. `baseline.md` lists every finding with file/line evidence and the spec that fixes it.
4. `git diff main --stat` shows only new files (no modified or deleted tracked files).
5. Counterpart repository: `triplom/infrastructure-repo-argocd` has the equivalent bootstrap.

## Out of scope
Any fix listed in `baseline.md` (each has its own spec), thesis text changes, experiments.

## Follow-up specs
See the milestones M1-M3 and the umbrella issues in `triplom/infrastructure-repo-argocd`.
