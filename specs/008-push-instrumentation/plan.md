# Implementation Plan: Timing events of the push scenario

**Branch**: `008-push-instrumentation` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

## Summary
A shared JSON Lines schema for the timing events of a change (`change_pushed` to `all_ready`), a validator that rejects what cannot be true (the order rule uses the resolution of each source and the measured offset between GitHub's clock and the host's), a collector for the push pipeline that reads the records GitHub already keeps (run, job and step times, the job log) and the cluster (the `Ready` times of the pods), and a real run on a throw-away cluster. The pipeline itself is not changed.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | The vocabulary table (events, meaning in push and pull, source, clock, resolution) and the replacement table of the Appendix D queries | `events.py vocabulary` (generated), `docs/events.md` | Ch. 6 metric definitions; Appendix D | What is measured is defined once, for both scenarios, and nothing claims a metric that no component produces |
| E2 | Tables: the cases of `events_test.py` (validator, order rule, offset arithmetic, GitHub mapping, cluster readiness, refusals) and the deliberate defects of the code, each caught | `events_test.py [--report]`, `--self-test` | Appendix B | The instruments are tested before they are used |
| E3 | Table: static checks and their deliberate drifts (the contract lines of `apply-env.sh`, the step names of `deploy-apps.yaml`, the six unproduced names, parity of the shared files) | `scripts/events/tests/static-checks.sh`, `scripts/cd/tests/static-checks.sh` (extended) | Appendix B | A change of the pipeline that would silently blind the instruments fails a check |
| E4 | Table: the clock-offset samples of the real run, before and after (round trip, window of each sample, the intersection) | `events.py clock-offset` (`clock.csv`) | Ch. 6 threats to validity | The two clocks are compared with a measured, bounded offset |
| E5 | The real run: `events.jsonl`, `intervals.csv`, the run record and the job logs of `deploy-apps` and of the revert, the validation output, the table of the sequence with the uncertainty of each interval | `real-events-run.sh`, `events_tables.py` | Ch. 5 §5.9; Ch. 6 (definitions, example of a run) | One change, from commit to Ready pods, as a complete ordered sequence on the real runner and a real cluster |
| E6 | Screenshot: the run page of the workflow (jobs and durations), taken anonymously, with the author hidden | Playwright | Ch. 5 §5.9 | The pipeline whose phases are timed |
| E7 | CI runs | `collect-ci-run.sh` | Appendix B | Hosted CI green |

## Technical Context
Python 3.12 standard library, Bash, `gh` (2.45: no `--slurp`), `kubectl` 1.32, `jq`; the clusters of spec 002 with the platform of 006 (Gateway API CRDs) and a stub of the `ServiceMonitor` CRD (as the real runs of spec 005); the runner of spec 004. Loopback clusters only, explicit kubeconfig files.

## Constitution Check
I the sources and the tools are pinned; II the schema, the validator and the documents are identical in both repositories (parity), the collectors are scenario-specific; III nothing of the pipeline changes; VI the checks and tests exist before the code; VII every number of the thesis about timing comes from these events, with the uncertainty of each; IX explicit kubeconfig files, loopback only, `~/.kube/config` asserted unchanged; no `|| true`, no simulation mode (the real run is the proof, the fakes are only for the tests of the code).

## Design decisions (the owner reviews D1 to D5, `docs/decisions/008-events.md`)
- **D1 Observe from outside; do not instrument the pipeline.** The events are read afterwards from GitHub's own records and the cluster; no step, script or workflow of the deployment path gets a line of instrumentation. The measured pipeline is the deployed pipeline (no observer effect), and the same method (read the system's own timestamps) serves ArgoCD in spec 009, which cannot be instrumented from inside either.
- **D2 The schema lives here, shared.** Issue #10 planned it in spec 010, but 010 depends on 013, which depends on 008 and 009. 010 adds scenarios and orchestration; it does not redefine events (additions are new event names under the same schema version).
- **D3 Two clocks, windows of uncertainty, "provably out of order".** Every event has a source with a resolution (harness and job-log lines 1 ms; GitHub API, Kubernetes, ArgoCD 1 s). An event's true time is in `[ts, ts + resolution)` of its clock; GitHub's clock is mapped to the host's with the measured offset interval. A sequence is rejected only when an event is provably before its cause; the interval between two events is reported with its uncertainty. No number is more precise than its instrument.
- **D4 The vocabulary** is the chain of the issue: `change_pushed` (the harness, when `git push` returns), `build_started`, `image_pushed`, `manifest_committed` (the tag commit is pushed), `change_detected` (push: the runner picks up the apply job; pull: ArgoCD sees the new revision), `apply_started` (push: the apply step starts, which includes the script's validation; pull: the sync operation starts), `apply_finished` (per application: the last `APPLIED` line; pull: the sync operation finished), `ready` (per application) and `all_ready`; plus `clock_offset`. The asymmetries between the two scenarios (the push script validates before applying; ArgoCD's refresh and diff come before its operation) are documented in `docs/events.md`, not hidden.
- **D5 No Prometheus metric is an instrument.** The scrape interval (15 s) is coarser than the latencies measured; the monitoring is there to observe resource use and health. Appendix D is replaced by the events and the intervals derived from them; `docs/events.md` lists each of the six unproduced names and its replacement.

## Files
```
scripts/events/events.py  scripts/events/tests/{events_test.py,static_checks.py,static-checks.sh}  docs/events.md      (shared)
scripts/events/push_events.py                                                                                          (push)
scripts/cd/tests/{real-events-run.sh,events_tables.py,static_checks.py}  .github/workflows/cd-checks.yaml            (push)
docs/{cd.md,decisions/008-events.md}  scripts/parity-files.txt
specs/008-push-instrumentation/{spec,plan,tasks}.md checklists/requirements.md evidence/
```

## Risks
- The step and job names are the collector's contract: a rename blinds it (the static check).
- Reusable-workflow job names are `<caller job> / <called job>` in the API; asserted by the tests with canned data and by the real run.
- The real run commits to `main` (a source change, its revert, and the pipeline's own two tag commits) and publishes one new public image: it needs the owner's go-ahead, and it restores `main`.
- The offset estimate rests on the assumption that the API front end and the Actions service share a clock within a few tens of milliseconds; stated as an assumption.
