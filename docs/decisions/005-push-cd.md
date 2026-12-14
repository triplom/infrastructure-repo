# Decision 005: the push pipeline commits first, applies from the commit, and promotes in one approved job

**Status**: accepted (owner, 2026-12-14: D-1 and D-2 recommended) | **Spec**: `specs/005-push-cd-workflows/` | **Issue**: #7

## Context
Constitution III: "the pipeline MUST commit the new image tag to Git before applying it; environment promotion is a Git change (commit or pull request)". The legacy workflows applied without committing (P-07), ended in "simulation mode" (P-04), masked every failure (P-05) and could not reach a cluster (P-03). The pull scenario promotes with a pull request opened by a workflow (pull spec 007).

## D-1: how a promotion reaches Git in the push scenario
| | Option | For | Against |
|---|---|---|---|
| A | **One job, approved by the Environment, commits to `main` and applies** (chosen) | The approval is the Environment's (the owner in the Actions UI, no repository setting changed); Git and cluster change together or the job is red and a re-run converges; no bot-opened pull request with red checks (pull spec 007 found that GitHub creates the pull-request runs of a pull request opened by the workflow token and they end as failures without a job) | A direct push to `main` by a self-hosted job (`contents: write`): bounded by the Environment's branch policy (qa and prod run from `main` only), the approval for prod and the runner's isolation; no reviewable diff before the merge (the commit and the job log are the record) |
| B | A hosted job commits, a second self-hosted job applies | The write token never reaches the runner | Two Environments: two approvals for prod, and Git would change before the owner approved |
| C | The pull-request flow of the pull repository | Same mechanism in both scenarios | Needs the repository setting "workflows may create pull requests"; a second approval when the merge triggers the deploy; red checks on bot pull requests |

The difference to the pull scenario (a reviewed pull request versus an approved pipeline job) is a property of the delivery mechanism and part of the comparison, stated in Chapter 6.

## D-2: no pruning
Objects removed from Git stay in the cluster. `kubectl apply --prune` needs label selectors that must never match unrelated objects, and a wrong selector deletes things; the experiment compares the delivery of changes, not garbage collection. Stated as a limit (ArgoCD prunes), not hidden.

## The failure model
The only way Git and a cluster can disagree is a failed apply after a promotion was pushed ("Git is ahead of the cluster"); `apply-env.sh` refuses to apply anything that is not on `origin/main`, so the reverse (the cluster ahead of Git) cannot be produced by the pipeline. A re-run of the failed promotion finds nothing to promote and applies `origin/main`.

## Consequences
- `deploy-apps` and `promote-apps` are thin; the logic is in `scripts/cd/` and is tested without GitHub (stub test) and on real KIND clusters (acceptance test).
- The promotion commit has no `[skip ci]` and no PAT: a push by the workflow token does not start other workflows, and the deploy is the same job.
- `main` stays unprotected (owner decision, pull spec 007): the Environment is the only gate on a promotion.
- The `ServiceMonitor` CRD of the monitoring stack is a prerequisite of the apps (a stub in the tests until specs 007/008).
