# Hosted CI of pull request #57 (spec 013c, part 1, push side)

`<workflow>/run.json` (commit, jobs with start and end times, conclusion; no actor) of the two workflows that ran on the pull request, both on commit `7722f51` (the head with the evidence of `../`; the code and the tests are those of `ab2452c`; the evidence of `../` was generated from the clean tree of `96914eb`, which `../env-manifest.json` names, and the commits after `ab2452c` change only the spec documents and the evidence).

| Directory | Workflow | Conclusion |
|---|---|---|
| `cd-checks/` | CD checks (the events tests, the collector's tests, the static checks, each with its self-test), with the log of the job `job.log` (read through the API) | success |
| `quality-gates/` | Quality gates (with `kind-smoke`, `kind-lifecycle`, `image-build-flow`) | success |

Collected with `scripts/evidence/collect-ci-run.sh` (`gh run view --json`).
