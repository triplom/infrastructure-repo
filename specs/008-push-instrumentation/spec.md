# Feature Specification: Timing events of the push scenario in the shared schema (`gitops-events/1`)

**Feature Branch**: `008-push-instrumentation`

**Created**: 2026-12-17

**Status**: Draft (awaiting owner review)

**Input**: Issue triplom/infrastructure-repo#10; baseline finding P-13 (thesis Appendix D queries nothing produces). The schema was planned as a product of spec 010 (the harness); 010 depends on 013, which depends on 008 and 009: **the schema is therefore defined here and shared** (decision D2).

**Milestone**: M1 Artefacts | **Depends on**: 005 (the push pipeline), 006/007 (the platform and the monitoring of the cluster the real run needs) | **Counterpart**: pull spec 009 (the same schema, filled from ArgoCD)

## Facts that shape this spec (checked on 2026-12-17)
- Appendix D of the thesis (v13) has queries on `deployment_duration_seconds`, `pipeline_duration_seconds`, `recovery_duration_seconds`, `deployment_status_total`, `argocd_app_synchronisation_total` and the label `deployment_method`: **nothing in any repository or cluster produces them** (the ArgoCD metric is `argocd_app_sync_total`; "synchronisation" is a spelling accident). No Prometheus metric can be the instrument of a latency of a few seconds when the scrape interval is 15 s (spec 007, D4).
- The push pipeline already leaves authoritative, timestamped records of every phase: GitHub Actions run, job and step times (resolution 1 s, the service's clock); the job log, whose every line has a timestamp with sub-millisecond digits; and the cluster, whose pods carry the time of their `Ready` condition (resolution 1 s, the host's clock). `scripts/cd/apply-env.sh` prints `APPLIED <app> ...`, `ROLLOUT ok ...` and `RESULT ok ...` lines.
- The host's clock and GitHub's differ. Prototype (2026-12-17, 20 samples of the `Date` header of `gh api /rate_limit`, which GitHub does not cache): **GitHub's clock is ahead of the host's by 0.24 to 0.70 s**. The build and the tag commit run on GitHub's clock, the apply and the pods on the host's: the intervals that matter cross the two clocks.
- `build-images.yaml` is a reusable workflow that `deploy-apps.yaml` calls with `needs: build`: the tag job starts only after **both** its jobs (build and `verify-published`, the anonymous-pull and cluster-pull checks) are done. The pull scenario uses the same workflow: this stretch is identical in both scenarios.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - One schema, one validator (Priority: P1)
As the experimenter I want every run to be written as JSON Lines in one documented schema, and a validator that rejects what cannot be true, so that a table of the thesis is derived from events that were checked.

**Acceptance Scenarios**:
1. **Given** a file of events, **Then** `scripts/events/events.py validate FILE` accepts it only if every line is a JSON object of the schema (`schema`, `run_id`, `scenario`, `treatment`, `event`, `ts` in UTC with milliseconds, `clock`, `source`, optional `env`, `app`, `detail`), the event is in the vocabulary, the clock fits the source, and the file has one run id, one scenario and one treatment.
2. **Given** a sequence, **Then** it is rejected when an event is **provably before its cause** (the uncertainty window of an event, from the resolution of its source and, across the two clocks, from the measured clock offset, lies entirely before the window of an event that must precede it); a sequence with events on the GitHub clock and no clock offset is rejected.
3. **Given** `--complete`, **Then** the file must hold every event of the chain for the treatment (`change_pushed` to `all_ready`) and at least one `ready` and one `apply_finished` per application of the change; `all_ready` must be the latest `ready`.
4. **Then** the vocabulary and the schema are in `docs/events.md`, which names no Prometheus metric as an instrument, lists the six names of Appendix D that nothing produces and what replaces each.

### User Story 2 - The events of a push run are collected, the pipeline is not touched (Priority: P1)
As the experimenter I want the events of a `deploy-apps` run to be read from the records GitHub and the cluster already keep, so that what is measured is the pipeline that is deployed, and the same method can be used for ArgoCD.

**Acceptance Scenarios**:
1. **When** `scripts/events/push_events.py github --commit SHA ...` runs after the workflow ended, **Then** it finds exactly one `deploy-apps.yaml` run of that commit and writes `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started` and, per application, `apply_finished`, each with the run, job and step it comes from; a run that did not succeed, a missing job or step, or a log without an `APPLIED` line ends with exit 1 naming what is missing (nothing is guessed).
2. **When** `scripts/events/events.py cluster --kubeconfig K --env E --app A ...` runs, **Then** it refuses a kubeconfig that is not the loopback cluster `kind-E-cluster`, refuses a rollout that is not complete, and writes `ready` per application (the latest `Ready` transition of its pods) and `all_ready`; with `--expect-image REF` it refuses pods that run another image.
3. **When** `events.py clock-offset` runs, **Then** it writes the interval in which GitHub's clock minus the host's lies, computed from the `Date` header of an uncached endpoint (intersection of the 1-s windows of N samples); an empty intersection is an error, not a number.
4. **Then** no workflow and no script of the pipeline is changed: the log lines the collector reads (`APPLIED`, `ROLLOUT ok`, `RESULT ok`) and the step names it reads are a contract that a static check enforces.

### User Story 3 - A real run produces a complete, ordered sequence (Priority: P1)
As the experimenter I want proof on a real cluster and a real `deploy-apps` run from `main` that the events of one change are complete and in order.

**Acceptance Scenarios**:
1. **Given** a throw-away dev cluster that runs the current release, **When** a source change of `app1` is pushed to `main` and the workflow ends, **Then** the collected events pass `validate --complete`, the pods of `app1` run the new image (`--expect-image`), and the intervals are tabulated (build, verification, tag commit, runner pick-up, apply, rollout) with their uncertainty.
2. **Then** the change is reverted, the revert's run ends green (rollback to the old, existing image: no build), the cluster is removed and `main` holds the sources and the dev tags it held before.

### User Story 4 - Evidence for the thesis (Priority: P2)
The validator and collectors tested without network (fake `gh` and `kubectl`) with deliberate defects, the static checks with deliberate drifts, the clock samples, the real run (events, intervals, job logs, run records, screenshots) in the format of `docs/evidence.md`.

## Edge Cases
- A tag that exists is never rebuilt: a revert has no build to time; the events of a revert are not a complete chain (documented; scenarios of spec 010 say which events each needs).
- `kubectl rollout status` can finish before the last pod is `Ready` by a second: `ready` comes from the pods' own condition times, not from the script's output.
- The latest `Ready` time of the pods of an application includes pods that restarted for another reason; the collector runs right after the rollout.
- A rerun of a workflow has another attempt: the collector reads the latest attempt and says which.
- The `Date` header is 1 s coarse: the offset interval is as wide as the samples allow (a few tenths of a second); stated as the uncertainty, never narrowed by assumption.

## Requirements *(mandatory)*
### Functional Requirements
- **FR-001**: `scripts/events/events.py` (shared with the pull repository) MUST implement `emit`, `validate`, `clock-offset`, `cluster` and `intervals`, in the Python standard library, calling only `gh` and `kubectl`, with explicit kubeconfig files and no `|| true`.
- **FR-002**: `scripts/events/push_events.py` MUST implement User Story 2 scenario 1 for `deploy-apps.yaml`.
- **FR-003**: `docs/events.md` (shared) MUST define the schema, the vocabulary with its meaning for the push and the pull treatment, the clocks and resolutions, the order rule and the replacement of Appendix D.
- **FR-004**: The tests (`events_test.py` with fake `gh` and `kubectl`, a self-test that mutates the code one way at a time, static checks with deliberate drifts) MUST exist and run in hosted CI before the code they check was written (rule: checks first).
- **FR-005**: `scripts/cd/tests/real-events-run.sh --github --evidence DIR` MUST implement User Story 3 with the safety of the earlier real runs (one throw-away cluster, explicit kubeconfig, `~/.kube/config` asserted unchanged, main restored on any failure, never approves anything, refuses without `--github`).
- **FR-006**: No Prometheus metric is claimed anywhere that no component produces (a static check names the six).

### Key Entities
Event, run (`run_id`), treatment (`push`, `pull-polling`, `pull-webhook`), clock (`local`, `github`), source, clock offset, uncertainty window, chain.

## Success Criteria *(mandatory)*
- **SC-001**: The real run's events pass `validate --complete`; the offset interval is non-empty and narrower than one second; every interval has its uncertainty; the pods run the new image.
- **SC-002**: Every deliberate defect of the validator, the collectors and the static checks is caught; hosted CI is green.
- **SC-003**: `main` after the real run: sources and dev overlay tags as before (the revert), no cluster, no published kubeconfig, `~/.kube/config` untouched.
