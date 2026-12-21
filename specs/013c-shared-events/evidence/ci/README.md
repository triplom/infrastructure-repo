# Hosted CI of pull request #58 (spec 013c, the pause of the control plane, push side)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the two workflows that ran on the pull request, both on commit `8e1cc76` (the head with the regenerated evidence of `../`; the code and the tests are those of `18909e3`).

| Directory | Workflow | Conclusion |
|---|---|---|
| `cd-checks/` | CD checks (the events tests, the collector's tests, the static checks, the stub tests of the apply scripts and the acceptance test on a throw-away cluster, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`).
