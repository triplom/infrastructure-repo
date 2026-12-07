# Specification quality checklist: CI quality gates

**Created**: 2026-12-07 | **Spec**: [spec.md](../spec.md)

## Content quality
- [x] Written for the repository owner; user stories are independently testable
- [x] No unresolved `[NEEDS CLARIFICATION]` markers (assumptions documented instead)
- [x] All mandatory sections completed
- [~] Technology-agnostic: the gate/tool names are inherent to the constitution (principle VI), so the requirements name them; success criteria are outcome-based

## Requirement completeness
- [x] Every functional requirement is testable (FR-001..FR-013 map to tasks T001..T024)
- [x] Success criteria are measurable (SC-001..SC-006)
- [x] Edge cases identified (missing tool, empty target set, offline schemas, forks, exclusions)
- [x] Scope bounded (fixing baseline defects is out of scope)
- [x] Dependencies and assumptions identified (spec 002 owns kind/node pins; network access)

## Feature readiness
- [x] Acceptance scenarios exist for every story
- [x] Acceptance checks are executable: `quality_gates.py --self-test`, `kind-smoke.sh`, ratchet scenarios
- [x] Constitution check in plan.md has no violations

## Analysis (/speckit.analyze equivalent, 2026-12-07)
- Coverage: FR-001..FR-012 implemented and verified locally; FR-013 (parity) and SC-004/SC-006 pending (T023/T024).
- Deviation fixed in documents: smoke scope is all `apps/**` and `templates/**` kustomizations, not only overlays.
- Finding added during implementation: P-15..P-20 (see `specs/000-sdd-bootstrap/baseline.md`).
- Defects found in the new files by the gates themselves: SC2337 in `kind-smoke.sh` and a YAML error in the new workflow;
  both fixed (the gates work on their own code).
