# Hosted CI of pull request #60 (spec 013d, the scale scenarios, push side)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the two workflows that ran on the pull request, both on commit `a729361` (the head with the evidence of `../`; the code and the tests are those of `dd15b97`).

| Directory | Workflow | Conclusion |
|---|---|---|
| `cd-checks/` | CD checks (the events tests, the collector's tests, the static checks, the stub tests of the apply scripts and the acceptance test on a throw-away cluster, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`).
