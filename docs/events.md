# Timing events of a change (`gitops-events/1`, spec 008)

How the thesis measures the time a change takes from the commit to running pods, **in the same way in the push and in the pull scenario**. The schema, the validator and the reading of the cluster are shared files (`scripts/events/`); what is read from the pipeline is scenario-specific (`scripts/events/push_events.py` in the push repository, `scripts/events/argocd_events.py` in the pull repository). Decision records: `docs/decisions/008-events.md` (push repository) and `docs/decisions/009-pull-events.md` (pull repository).

**No Prometheus metric is an instrument of these measurements.** The scrape interval (15 s, [monitoring.md](monitoring.md)) is coarser than the latencies measured, and nothing in either repository produces the metrics that Appendix D of the thesis (v13) queries (table at the end). ArgoCD does export metrics (`argocd_app_info{sync_status}`, `argocd_app_sync_total`): they show the state and count the syncs, and the same scrape interval is far coarser than a sync that takes seconds, so they are not the instrument either. The monitoring observes resource use and health; the latencies are *events*, read from the timestamps that GitHub, the cluster and ArgoCD already keep.

## The file: JSON Lines

One JSON object per line, UTF-8, `\n`-terminated, no blank lines. One file holds **one run**: one `run_id`, one `scenario`, one `treatment`.

| Key | Required | Meaning |
|---|---|---|
| `schema` | yes | `gitops-events/1` |
| `run_id` | yes | a plain token chosen by the harness (`[A-Za-z0-9][A-Za-z0-9._-]*`) |
| `scenario` | yes | a plain token (`incremental-change`, `first-deploy`, ... defined by spec 010) |
| `treatment` | yes | `push`, `pull-polling` or `pull-webhook` |
| `event` | yes | an event of the vocabulary |
| `ts` | yes | UTC with exactly milliseconds, `2026-12-17T10:03:19.712Z` |
| `clock` | yes | `local` (this host) or `github` (GitHub's service); it must fit the source |
| `source` | yes | where the time was read (table below) |
| `env` | no | `dev`, `qa` or `prod` |
| `app` | no | the application (`apply_finished` and `ready` are per application) |
| `detail` | no | an object: the run, job, step, line, commit the time was read from |

```json
{"schema":"gitops-events/1","run_id":"r-0001","scenario":"incremental-change","treatment":"push","event":"apply_started","ts":"2026-12-17T10:03:12.000Z","clock":"github","source":"github-api","env":"dev","detail":{"run":777,"attempt":1,"job":"Apply to dev","step":"Apply the dev overlays and wait for the rollouts (...)"}}
```

## The vocabulary

An ordered **chain** of nine events and one meta event. The chain is the order in which a change travels; an event may not be provably before one that precedes it.

<!-- vocabulary:start -->
| Event | Push | Pull | Source (push) | Source (pull) |
|---|---|---|---|---|
| `change_pushed` | The commit of the change reaches `origin/main`: the harness records the time `git push` returns | same | `harness` | `harness` |
| `build_started` | The build job of `build-images.yaml` starts (GitHub-hosted runner) | same: the pull repository calls the same workflow | `github-api` | `github-api` |
| `image_pushed` | The step `Build, smoke-test and publish` ends: every image is in GHCR | same | `github-api` | `github-api` |
| `manifest_committed` | The step that commits the new tags to the dev overlays ends: the commit is on `origin/main` (after the verification jobs of `build-images.yaml`) | same | `github-api` | `github-api` |
| `change_detected` | The runner picks up the apply job (`started_at` of the job) | ArgoCD has resolved, rendered and compared the new revision: the first record of the Application's watch that names it (its status, its operation request or its operation state); polling: ArgoCD's next refresh finds it; webhook: the refresh that the relay asks for (`detail.trigger`) | `github-api` | `argocd-api` |
| `apply_started` | The apply step starts: `scripts/cd/apply-env.sh` begins, and its validation is part of the interval | ArgoCD's sync operation for the revision starts (`status.operationState.startedAt`; the earliest of the applications of the change) | `github-api` | `argocd-api` |
| `apply_finished` | Per application: the last `APPLIED` line of the step's log (the server-side apply returned) | Per application: its sync operation for the revision ended Succeeded (`status.operationState.finishedAt`): the resources are applied, not yet Ready | `github-log` | `argocd-api` |
| `ready` | Per application: the latest `Ready` transition of its pods, once the rollout is complete | same | `kubernetes-api` | `kubernetes-api` |
| `all_ready` | The latest `ready` of the change | same | `kubernetes-api` | `kubernetes-api` |
| `clock_offset` | The interval in which GitHub's clock minus the host's lies (meta event, not part of the chain) | same | `harness` | `harness` |
<!-- vocabulary:end -->

The stretch `image_pushed` to `manifest_committed` includes the verification jobs of `build-images.yaml` (anonymous pull of every image, pull by a KIND cluster) because the tag job waits for the whole reusable workflow. It is the same in both scenarios.

**What is and is not comparable.** The push script validates before it applies (kustomize build, registry check, client and server dry runs): that time is inside `apply_started` to `apply_finished`. ArgoCD resolves, renders and diffs the new revision before anything shows it, so that time lies inside the detection (`manifest_committed` to `change_detected`), not between `change_detected` and `apply_started`; in the push scenario `change_detected` is the pick-up of the job, which has no such stage (a few seconds against a detection delay of tens to hundreds of seconds; pull spec 009 measures it). The honest comparisons are the **deploy latency** `manifest_committed` to `all_ready` and the total `change_pushed` to `all_ready`; the inner intervals explain them, and are not compared one to one.

## Sources, clocks and resolution

| Source | Clock | Resolution | Read from |
|---|---|---|---|
| `harness` | `local` | 1 ms | the process that makes the change (`git push` returned; the clock offset) |
| `github-api` | `github` | 1 s | `started_at` / `completed_at` of the jobs and steps of the Actions run |
| `github-log` | `github` | 1 ms | the timestamp of a line of the job log |
| `kubernetes-api` | `local` | 1 s | `lastTransitionTime` of the `Ready` condition of the pods |
| `argocd-api` | `local` | 1 s | the Application objects of ArgoCD (pull spec 009): the arrival of the first watch record that names the revision (milliseconds, declared as 1 s), and `status.operationState.startedAt` and `finishedAt` (1 s) |

The build and the tag commit run on GitHub's clock, the apply and the pods on the host's, and **the two clocks differ** (GitHub's was ahead by 0.24 to 0.70 s in the prototype of 2026-12-17). `events.py clock-offset` measures the interval in which *GitHub's clock minus the host's* lies: it takes N samples of the `Date` header of `gh api /rate_limit` (an endpoint GitHub does not cache), each of which says the server's time was in `[Date, Date + 1 s)` while the host's was between the moments before and after the call, and **intersects** the windows. An empty intersection is an error, not a number: it is also how a broken clock shows itself. On 2026-12-17 the clock of this host (a WSL2 virtual machine) ran 5 % slow and was stepped forward by about 1.7 s at every poll of `systemd-timesyncd` (32 s): the kernel's tick was 9844 us instead of 10000, and the samples did not intersect (for example 1.320 s > 0.661 s). The check refused, and the real run, which makes this check before it creates anything and again before it pushes, stopped. What was measured points to two sources of time that disagreed (the Windows host was 0.5 to 1.7 s behind NTP, `systemd-timesyncd` steps the VM to NTP); after `systemd-timesyncd` was stopped the tick went back to 10000, the rate error to 0.00 % and the steps ceased. The method assumes that the API front end and the Actions service keep the same time within a few tens of milliseconds.

**The order rule.** An event's true time is in `[ts, ts + resolution)` on its clock. An event on GitHub's clock compared with one on the host's is mapped with the offset interval; two events on one clock are compared as they are. `events.py validate` rejects a sequence only when an event is **provably before its cause** (its whole window lies before the other's); with `--complete` it also requires every event of the chain, one `apply_finished` and one `ready` per application of the change, and `all_ready` equal to the latest `ready`. Intervals (`events.py intervals`) carry the uncertainty of the two ends: `+-` is half of the sum of the two window widths, where the window of an event on GitHub's clock is widened by the width of the offset interval when it is mapped to the host's clock (so the offset adds half of its width to the `+-`).

## Recording a push run

```bash
EV=scripts/events/events.py; F=events.jsonl; ARGS="--file $F --run-id r-0001 --scenario incremental-change"
$EV clock-offset $ARGS --treatment push                                  # before
$EV emit $ARGS --treatment push --event change_pushed --source harness --env dev     # right after git push returns
scripts/events/push_events.py github --repo triplom/infrastructure-repo --commit <sha pushed> $ARGS --app app1   # after the workflow succeeded
$EV cluster $ARGS --treatment push --kubeconfig <dev kubeconfig> --env dev --app app1 --expect-image <ref>
$EV clock-offset $ARGS --treatment push                                  # after
$EV validate $F --complete && $EV intervals $F
```

`push_events.py` reads, without changing the pipeline: the job `Build images / build-images` (its start, and the end of the step `Build, smoke-test and publish`), the job `Commit the dev tags` (the end of its step of the same name), the job `Apply to dev` (its start, the start of the step `Apply the dev overlays...`, and from its log the last `APPLIED <app>` line of each application and the final `RESULT ok env=... commit=<sha>`). **These names are a contract**: a static check fails if `deploy-apps.yaml`, `build-images.yaml` or `scripts/cd/apply-env.sh` stop matching them.

## Recording a pull run

```bash
EV=scripts/events/events.py; AE=scripts/events/argocd_events.py; F=events.jsonl; ARGS="--file $F --run-id r-0001 --scenario incremental-change --treatment pull-polling"
$AE watch --kubeconfig <dev kubeconfig> --env dev --out watch.jsonl &          # BEFORE the change; SIGTERM after all_ready
$EV clock-offset $ARGS                                                         # before
$EV emit $ARGS --event change_pushed --source harness --env dev                # right after git push returns
$AE github --repo triplom/infrastructure-repo-argocd --commit <sha pushed> $ARGS   # after ci-pipeline.yaml succeeded; prints tag_commit=<C2>
$AE events --watch watch.jsonl --revision <C2> --since <ts of change_pushed> $ARGS --app app1
$EV cluster $ARGS --kubeconfig <dev kubeconfig> --env dev --app app1 --expect-image <ref>
$EV clock-offset $ARGS                                                         # after
$EV validate $F --complete && $EV intervals $F
```

`argocd_events.py github` reads, without changing the pipeline: the job `Build images / build-images` (its start, and the end of the step `Build, smoke-test and publish`) and the job `Update dev overlays` (the end of the step `Commit the dev tags`) of `ci-pipeline.yaml`. It finds the **tag commit** `C2` (the revision ArgoCD must follow) by its message, `chore: update dev image tags to <C1> sources [skip ci]`, with `C1` the commit that triggered the run, and refuses none, more than one, or one that does not descend from `C1`.

`argocd_events.py watch` records, with the arrival time in milliseconds on the host's clock, every event of `kubectl get applications --watch --output-watch-events` and nothing else: the name, the resource version, `status.sync.revision` and `status.sync.status`, `operation.sync.revision` (the operation request), `status.operationState.phase`, `startedAt`, `finishedAt`, `status.operationState.retryCount` and `syncResult.revision` (or the operation's own revision), the annotation `argocd.argoproj.io/refresh`, and `status.health.status`. ArgoCD keeps no timestamp for the moment it first sees a revision (`status.reconciledAt` and the `managedFields` times are overwritten by later work), so the watch is the only record of it. When the connection ends, the watch writes a **gap** record and starts again.

`argocd_events.py events` then writes, for the applications of the change (`<app>-<env>`):
- `change_detected`: the arrival of the first record that **names `C2`** (by the status, by the operation request or by the operation state; `detail.named_by` says which). It comes after ArgoCD resolved, rendered and compared the revision. `detail.trigger` is `refresh-annotation` if a refresh request (the webhook's) was on the Application between the change and that record, else `periodic`.
- `apply_started`: the earliest `status.operationState.startedAt` of the operation for `C2`.
- `apply_finished` per application: `status.operationState.finishedAt` of that operation; only the phase `Succeeded` (anything else, or an operation still `Running`, is an error). It is the end of ArgoCD's **sync operation** (the resources are applied), not readiness: `ready` comes from the pods as in the push scenario.

It refuses, saying why: a gap between the change and the first record that names the revision (the true first record may be missing), a watch that started after the change, an application with no record naming `C2`, an operation of another revision, a missing time.

## Limits

- Two clocks and 1-s timestamps: the intervals that cross them are known to a few tenths of a second, not better; stated with each number.
- `ready` is the transition time of the pods' `Ready` condition (1 s), read after the rollout; a pod that restarts later would move it, so the cluster is read right after the run.
- A run that did not succeed is not collected (exit 1): the failure scenarios of spec 010 define what they record.
- One run per file, collected from one workflow run of one commit; a rerun's latest attempt is read and named in `detail`.

## The queries of Appendix D (v13) that nothing produces, and what replaces them

| Query of v13 | Why it cannot be an instrument | Replaced by |
|---|---|---|
| `deployment_duration_seconds{deployment_type="initial"}` | no component of either repository emits `deployment_duration_seconds` | `manifest_committed` to `all_ready` and `change_pushed` to `all_ready` of the scenario `first-deploy` |
| `deployment_duration_seconds{deployment_type="incremental"}` | the same | the same intervals of `incremental-change` |
| `pipeline_duration_seconds` | no component emits it | `change_pushed` to `all_ready` |
| `recovery_duration_seconds` | no component emits it | the intervals of the scenarios `drift` and `rollback` (spec 010) |
| `deployment_status_total` | no component emits it | the conclusion of each run, recorded by the harness |
| `argocd_app_synchronisation_total`, `argocd_app_reconcile_count` | the first name does not exist (ArgoCD's metric is `argocd_app_sync_total`, the word was mangled); counters over 24 h do not measure a latency | `apply_started` and `apply_finished` from the operation state of ArgoCD (pull spec 009) |
| the label `deployment_method` | no exporter sets it | the `treatment` field of the events |

The resource metrics of Appendix D (`container_cpu_usage_seconds_total`, `container_memory_usage_bytes`) are real (the kubelet's cAdvisor, scraped by the monitoring of spec 007) and stay the instrument of the resource overhead (spec 010), grouped by namespace, not by a label that nothing sets.
