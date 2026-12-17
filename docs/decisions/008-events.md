# Decision 008: the timing of a change is read from the system's own records, in one shared schema

**Status**: proposed (the author's choices, for the owner's review) | **Spec**: `specs/008-push-instrumentation/` | **Issue**: #10

## Context
The thesis compares how long a change takes from the commit to running pods in the push and the pull scenario. v13 had no instrument for it: Appendix D queried six metric names that nothing produces ([events.md](../events.md)). The latencies are a few seconds to a few minutes; the Prometheus scrape interval is 15 s. The push pipeline runs on two clocks (GitHub-hosted jobs, the host), ArgoCD on the host's.

## D1: observe from outside, do not instrument the pipeline
| | Option | For | Against |
|---|---|---|---|
| A | **Read GitHub's run, job, step and log times and the pods' `Ready` times after the run** (chosen) | The measured pipeline is the deployed one (no observer effect, no extra step in the path); the same idea serves ArgoCD, which cannot be instrumented from inside; nothing to maintain in the workflows | 1-s resolution for API times; the names of jobs, steps and log lines become a contract (a static check) |
| B | Emit events from the workflow steps and `apply-env.sh` | Millisecond timestamps for the host's events | Every phase gets code that is not in the real pipeline; hosted jobs and the runner would need a way to hand the events over (artifacts); ArgoCD still needs option A |
| C | Prometheus metrics (push gateway, custom exporter) | Fits Appendix D | Scrape interval 15 s; a new component to deploy in both scenarios; nothing to say about the hosted phases |

## D2: the schema is defined here, shared with the pull repository
Issue #10 planned it in spec 010, which depends on 013, which depends on 008 and 009. The schema, the validator and the reading of the cluster are shared files (parity); spec 010 adds scenarios and orchestration, spec 009 fills the same schema from ArgoCD.

## D3: two clocks, windows of uncertainty, "provably out of order"
Each source has a resolution; an event's true time is in `[ts, ts + resolution)` on its clock; GitHub's clock is mapped to the host's with a measured interval (the intersection of the windows of N samples of the `Date` header of an uncached endpoint). A sequence is rejected only when an event is provably before its cause, and every interval carries the uncertainty of its two ends. No number is more precise than the instrument that produced it. The alternative, assuming the clocks agree, would put an error of 0.2 to 0.7 s (measured) inside the deploy latency without saying so.

The check is also the guard against a broken host clock, and it fired in a real attempt (2026-12-17): the clock of the virtual machine ran about 5 % slow (50 ms per second, measured against NTP and against GitHub; the kernel's tick was 9844 us instead of 10000) and was stepped by about 1.7 s every 32 s, so the windows of the samples did not intersect and the first real run pushed nothing worth keeping (its change was reverted by the abort phase; main moved by four commits and holds the same sources). Everything that was measured points to a disagreement of two sources of time as the cause: the Windows host was 0.5 s behind NTP (1.7 s earlier that day) and the VM was pulled towards it, while `systemd-timesyncd` stepped the VM to NTP at every poll (it could reach its server only from about 15:27 on); the rate error was proportional to the offset (5 % at 1.7 s, 1.6 % at 0.5 s). A restart of WSL did not cure it (1.6 %); a switch of the clocksource did not either (so it was not the TSC page); stopping `systemd-timesyncd` did (tick 10000, rate error 0.00 % over 119 s, no steps), and the offset to GitHub was then stable at 0.34 to 0.98 s. The real-run script therefore checks the clock in its pre-flight, before the cluster exists, and exits before the push when the offset cannot be measured. Without the check, the durations measured on the host (the `ready` times, and the `change_pushed` of the harness) would have been wrong by up to 5 % and by up to 1.7 s at each step, silently.

## D4: the vocabulary is the chain of the issue
`change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished` (per application), `ready` (per application), `all_ready`, plus the meta event `clock_offset`. The meaning in each scenario is in [events.md](../events.md), with the asymmetries (the push script validates before it applies; ArgoCD renders and diffs before its operation starts). The comparable intervals are the deploy latency (`manifest_committed` to `all_ready`) and the total.

## D5: no Prometheus metric is an instrument
The monitoring observes the cost and the health of the clusters (resource overhead of spec 010 comes from the real cAdvisor metrics). A static check fails if a file of the repository uses one of the six names that Appendix D invented.

## Consequences
- The thesis replaces Appendix D with the definition of the events, the intervals derived from them and their uncertainty; every number of Chapter 6 about time comes from a validated file of events.
- A change of a job name, a step name or a log line of the pipeline must change the collector in the same pull request.
- Failed and incomplete runs are not collected here; the failure scenarios of spec 010 define what they record.
