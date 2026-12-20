# Hosted CI of pull request #53 (spec 013b, push side)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the two workflows that ran on the pull request, both on commit `376f9c9` (the head with the evidence of `../`; the code and the tests are those of `82cc342`, the manifest commit of the evidence).

| Directory | Workflow | Conclusion |
|---|---|---|
| `cd-checks/` | CD checks (the events tests, the collector's tests, the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`).
