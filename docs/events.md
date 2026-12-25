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

The **delivery chain** is nine events in the order in which a change travels; an event may not be provably before one that precedes it. Spec 013b adds four events for the scenarios that are not a delivery (`manual_action`, `drift_injected`, `drift_detected`, `drift_corrected`), spec 013c three for the faults (`fault_reported`, `outage_started`, `outage_ended`), and there is one meta event (`clock_offset`). **Every scenario has a chain** (the table after the vocabulary): `validate` reads the scenario of the file, refuses an event that is not in its chain and, with `--complete`, requires the events the chain does not mark optional. A scenario that has no row there has the delivery chain.

<!-- vocabulary:start -->
| Event | Push | Pull | Source (push) | Source (pull) |
|---|---|---|---|---|
| `change_pushed` | The commit of the change reaches `origin/main`: the harness records the time `git push` returns | same | `harness` | `harness` |
| `build_started` | The build job of `build-images.yaml` starts (GitHub-hosted runner) | same: the pull repository calls the same workflow | `github-api` | `github-api` |
| `image_pushed` | The step `Build, smoke-test and publish` ends: every image is in GHCR | same | `github-api` | `github-api` |
| `manifest_committed` | The step that commits the new tags to the dev overlays ends: the commit is on `origin/main` (after the verification jobs of `build-images.yaml`); a promotion (`promote-apps.yaml`): the `PUSHED` line of the log of its one job (millisecond time stamp) | same; a promotion: the merge of the pull request that `promote.yaml` opened (`merged_at`, whole seconds from GitHub's API) | `github-api` | `github-api` |
| `change_detected` | The runner picks up the apply job (`started_at` of the job); a promotion: the start of its one job, which is before it commits the tags | ArgoCD has resolved, rendered and compared the new revision: the first record of the Application's watch that names it (its status, its operation request or its operation state); polling: ArgoCD's next refresh finds it; webhook: the refresh that the relay asks for (`detail.trigger`) | `github-api` | `argocd-api` |
| `apply_started` | The apply step starts: `scripts/cd/apply-env.sh` begins, and its validation is part of the interval; a promotion: the `TARGET` line of the log (the same moment, from the log) | ArgoCD's sync operation for the revision starts (`status.operationState.startedAt`; the earliest of the applications of the change) | `github-api` | `argocd-api` |
| `apply_finished` | Per application: the last `APPLIED` line of the step's log (the server-side apply returned; a promotion: of the job's log) | Per application: its sync operation for the revision ended Succeeded (`status.operationState.finishedAt`): the resources are applied, not yet Ready | `github-log` | `argocd-api` |
| `ready` | Per application: the latest `Ready` transition of its pods, once the rollout is complete | same | `kubernetes-api` | `kubernetes-api` |
| `all_ready` | The latest `ready` of the change | same | `kubernetes-api` | `kubernetes-api` |
| `manual_action` | What a person has to do after the stimulus, started by the harness: the dispatch of `deploy-apps` on `main` (the time before the request is sent); a promotion: the dispatch of `promote-apps`; `detail.action` names it | same, with the action of this treatment: `argocd/root.sh` for a first deploy, the dispatch of `promote.yaml` for a promotion (the merge of its pull request is a second action, recorded in `result.json` and not an event of its own); a drift needs none (self-heal), so the event does not exist there | `harness` | `harness` |
| `drift_injected` | The harness changes a live object of dev by hand: the time the `kubectl` command (`scale`, `set image` or `delete` of a Deployment) returned; `detail.kind` and `detail.object` | same | `harness` | `harness` |
| `drift_detected` | Does not exist in push: nothing looks at the live objects between two applies (`docs/cd.md`, "No continuous reconciliation"); its absence is the finding | The first record of the Application's watch after the injection that reports `OutOfSync` or an operation not seen before: the controller saw the live object differ from Git | none | `argocd-api` |
| `drift_corrected` | The first one-second sample of the Deployment at which its replicas and image equal the baseline and the rollout is complete (during the apply of the manual action: the sampler does not wait for the run to end); `detail.call_ms` is the duration of the read | same, after ArgoCD's self-heal | `kubernetes-api` | `kubernetes-api` |
| `fault_reported` | The first moment the run says that something is wrong: the end (`completed_at`) of the first step of the run that failed, whole seconds from GitHub's API (`detail.signal` is `step-failed`; `detail.job` and `detail.step` name it); a run that succeeded has none | The first record of the Application, after the stimulus and once it names the revision, that shows a signal (`detail.signal`, and `detail.signals` for every one the record shows): `operation-failed` (the sync operation ended Failed or Error), `sync-retried` (`retryCount` of at least 1: an attempt failed and another is scheduled) or `health-degraded` (for a Deployment, `progressDeadlineSeconds` passed without progress). A sync that succeeded and a health that is Progressing are no signal | `github-api` | `argocd-api` |
| `outage_started` | The harness pauses the control-plane node container of the throw-away cluster (`docker pause`) at the delivery moment of the treatment: the time the command returned; `detail.seconds` is the requested duration, `detail.container` the container. The API server, etcd, the scheduler and the controller manager stop; the worker nodes, their kubelets and the pods on them go on, and so does the runner of this treatment, outside the cluster, which finds the API unreachable | same: ArgoCD runs on the worker nodes and goes on, but every read and write of the API server fails until the pause ends | `harness` | `harness` |
| `outage_ended` | The time `docker unpause` of the same container returned | same | `harness` | `harness` |
| `clock_offset` | The interval in which GitHub's clock minus the host's lies (meta event, not part of the chain) | same | `harness` | `harness` |
<!-- vocabulary:end -->

### The chain of each scenario

<!-- chains:start -->
| Scenario | Chain, in order (an event marked optional may be absent; every other one is required by `validate --complete`) | Not ordered with each other |
|---|---|---|
| `incremental-change` | `change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `rollback` | `change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `first-deploy` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `drift-scale` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` | `apply_finished` and `drift_corrected` |
| `drift-edit` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` | `apply_finished` and `drift_corrected` |
| `drift-delete` | `drift_injected`, `drift_detected` (optional), `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected` (optional), `apply_started` (optional), `apply_finished` (optional), `drift_corrected` | `apply_finished` and `drift_corrected` |
| `bad-image` | `change_pushed`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `fault_reported` | - |
| `invalid-manifest` | `change_pushed`, `manual_action` (optional), `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started` (optional), `fault_reported` | - |
| `api-outage` | `change_pushed`, `build_started`, `image_pushed`, `manifest_committed`, `change_detected`, `outage_started`, `outage_ended`, `fault_reported` (optional), `manual_action` (optional), `apply_started`, `apply_finished`, `ready`, `all_ready` | `apply_finished` and `all_ready`; `apply_finished` and `ready`; `fault_reported` and `apply_finished`; `fault_reported` and `apply_started`; `manual_action` and `apply_finished`; `manual_action` and `apply_started`; `outage_ended` and `all_ready`; `outage_ended` and `apply_finished`; `outage_ended` and `apply_started`; `outage_ended` and `fault_reported`; `outage_ended` and `ready`; `outage_started` and `apply_finished`; `outage_started` and `apply_started` |
| `scale-3` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `scale-5` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `scale-10` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | - |
| `promotion` | `manual_action`, `build_started` (optional), `image_pushed` (optional), `manifest_committed` (optional), `change_detected`, `apply_started`, `apply_finished`, `ready`, `all_ready` | `manifest_committed` and `change_detected` (push only) |
<!-- chains:end -->

`first-deploy` starts with `manual_action` (what the person does: push, the dispatch of `deploy-apps`; pull, `argocd/root.sh`); the build events exist only where the action starts a build job (push: the dispatch builds nothing new and commits no tag, but the steps run and end). A drift has no `ready` and no `all_ready`: the pod that survives a drift keeps its old `Ready` time, so the pods' transition says nothing about the correction; `drift_corrected` is a one-second sample of the Deployment (`detail.call_ms` is the duration of the read, which is inside the resolution). **`drift_corrected` is ordered after `apply_started` but not with `apply_finished`**: the operation corrects the object, an independent instrument (the sampler) sees it, and the line that marks the end of the operation says nothing about when the object was patched (in push the log line comes when the apply of the application returns; in pull `operationState.finishedAt` has a resolution of one second). The interval `apply_started` to `drift_corrected` is the one to read; `apply_finished` to `drift_corrected` would be negative if the correction were seen before the operation reported its end. This is a design decision and not something the data needed: in the real runs of spec 013b the correction was seen after that line every time. `drift_detected` does not exist in push: the absence is the finding, not a missing record. The intervals of a scenario are the pairs of its chain that exist in the file (`events.py intervals`). `scale-3`, `scale-5` and `scale-10` (spec 013d) are first deploys of that many applications and have the chain, the pairs and the intervals of `first-deploy` under their own names: the raw data name the scenario that was run, and the harness groups by it.

The three fault scenarios (spec 013c) have chains of their own. **`bad-image`**: the release is delivered (`change_detected`, `apply_started`, `apply_finished`: the push apply applied it, or the sync of ArgoCD succeeded) and the new pod never becomes ready, so there is no `ready` and no `all_ready`; the chain ends with `fault_reported`. **`invalid-manifest`**: the change is detected and never applied, so there is no `apply_finished`; in push nothing starts until a person dispatches `deploy-apps` (`manual_action`, optional), and `apply_started` is optional because a refusal may come before or after the step starts to run. **`api-outage`**: the chain of a delivery with `outage_started` and `outage_ended`, the pause of the control plane, beginning after the detection and before the end of the delivery (so a pause that begins after the delivery has finished is an invalid sequence: it tested nothing); `fault_reported` and `manual_action` are optional (push: a refused apply reports during the pause and a person dispatches again afterwards). The pause is not ordered with `apply_started` and `apply_finished` (the live detection of the delivery moment may land before or after the apply step starts, and the apply that finally applies comes after the retry), nor `outage_ended` with `fault_reported` (a refused apply reports while the control plane is still paused), nor `outage_ended` with `ready` and `all_ready` (the worker nodes carry on: a pod that the control plane made just before the pause becomes ready during it; the time is the kubelet's and the API server learns of it when it is back).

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

`argocd_events.py watch` records, with the arrival time in milliseconds on the host's clock, every event of `kubectl get applications --watch --output-watch-events` and nothing else: the name, the resource version, `status.sync.revision` and `status.sync.status`, `operation.sync.revision` (the operation request), `status.operationState.phase`, `startedAt`, `finishedAt`, `status.operationState.retryCount` and `syncResult.revision` (or the operation's own revision), the annotation `argocd.argoproj.io/refresh`, `status.health.status` and `metadata.creationTimestamp` (spec 013b). ArgoCD keeps no timestamp for the moment it first sees a revision (`status.reconciledAt` and the `managedFields` times are overwritten by later work), so the watch is the only record of it. When the connection ends, the watch writes a **gap** record and starts again.

`argocd_events.py events` then writes, for the applications of the change (`<app>-<env>`):
- `change_detected`: the arrival of the first record that **names `C2`** (by the status, by the operation request or by the operation state; `detail.named_by` says which). It comes after ArgoCD resolved, rendered and compared the revision. `detail.trigger` is `refresh-annotation` if a refresh request (the webhook's) was on the Application between the change and that record, else `periodic`.
- `apply_started`: the earliest `status.operationState.startedAt` of the operation for `C2`.
- `apply_finished` per application: `status.operationState.finishedAt` of that operation; only the phase `Succeeded` (anything else, or an operation still `Running`, is an error). It is the end of ArgoCD's **sync operation** (the resources are applied), not readiness: `ready` comes from the pods as in the push scenario.

It refuses, saying why: a gap between the change and the first record that names the revision (the true first record may be missing), a watch that started after the change, an application with no record naming `C2`, an operation of another revision, a missing time.

`argocd_events.py events --created` is the same reading for Applications that the stimulus itself creates (a first deploy): no record can precede the stimulus, so the rule "the watch started before the change" is replaced by "the first record of each Application is `ADDED` and arrived within 2.5 s of its `metadata.creationTimestamp`" (1-s resolution plus delivery), which a watch that connected late cannot satisfy; an Application created before the stimulus, or a record without the creation time, is refused.

`argocd_events.py drift --watch W --since TS --app APP ...` reads what the watch says about a live object that was changed by hand at `TS` (spec 013b): `drift_detected` is the arrival of the first record of the Application after `TS` that reports `OutOfSync`, a pending operation request, or an operation whose `startedAt` was not seen before `TS` (`detail.named_by`); `apply_started` and `apply_finished` are the start of the first and the end of the last of those operations (Succeeded only; `detail.operations` counts them). It writes only `drift_detected` and says so when no operation followed, and it refuses on a gap between `TS` and the detection, a watch that started after `TS`, an operation that failed or is still running. **Exit 3** means that no record after `TS` reports the drift at all: a finding about ArgoCD, not an error of the data (nothing is written).

## Recording a first deploy and a drift

```bash
# first deploy: pull (the Applications do not exist yet; the watch is running)
$AE watch --kubeconfig <dev kubeconfig> --env dev --out watch.jsonl &
$EV emit $ARGS --event manual_action --source harness --env dev --detail '{"action":"argocd/root.sh"}'     # right before the person starts it
argocd/root.sh ...                                                                                        # what the person does
$AE events --created --watch watch.jsonl --revision <main> --since <ts of manual_action> $ARGS --app app1 --app app2 --app php-web-app
$EV cluster $ARGS --kubeconfig <dev kubeconfig> --env dev --app app1 --app app2 --app php-web-app
# first deploy: push: the same manual_action (detail "workflow_dispatch deploy-apps"), then
scripts/events/push_events.py github --repo triplom/infrastructure-repo --commit <head of main> $ARGS --app app1 --app app2 --app php-web-app --workflow-run <id> --event workflow_dispatch
# a drift
$EV emit $ARGS --event drift_injected --source harness --env dev --app app1 --detail '{"kind":"scale","object":"deployment/app1"}'   # right after kubectl returned
$AE drift --watch watch.jsonl --since <ts of drift_injected> $ARGS --app app1                              # pull only
$EV emit $ARGS --event drift_corrected --source kubernetes-api --ts <the sample> --env dev --app app1      # the first sample that equals the baseline
```

## Recording a promotion (spec 013e)

A promotion (dev to qa) has the chain of `first-deploy`: the person's action (`manual_action`: the dispatch of `promote-apps` in push, of `promote.yaml` in pull; in pull the merge of the pull request that the workflow opens is a second action, recorded in `result.json` and not an event of its own), the commit that moves the tags (`manifest_committed`), the delivery of it, and the Ready pods of the application whose tag changed (push applies the others again and pull does not touch them: they have no events). **The order of two events differs between the mechanisms.** In push ONE job (`promote-apps.yaml`) starts on the runner (`change_detected`) and only then commits the tags and pushes them (`manifest_committed`, the `PUSHED` line of its log); in pull the merge comes first and ArgoCD notices it afterwards. The pair `manifest_committed`, `change_detected` is therefore not ordered in push and is ordered in pull (the last column of the table of the chains), and the intervals of a promotion in push leave it out.

```bash
# push: the run of promote-apps.yaml (ONE job `Promote <applications> <source> to <target>`: the API gives the times of the job, its log the rest)
scripts/events/push_events.py promotion --repo triplom/infrastructure-repo --commit <sha of main at the dispatch> $ARGS --source dev --env qa --app app2 [--applications all] [--workflow-run <id>]
```

`push_events.py promotion` writes `change_detected` (the start of the job, `github-api`), `manifest_committed` (the `PUSHED` line, `github-log`), `apply_started` (the `TARGET` line: `apply-env.sh` has begun and its validation is part of the interval) and, per named application, `apply_finished` (the last `APPLIED` line). It refuses a run whose log has no `PUSHED` line (nothing was promoted), one whose `RESULT ok` names another commit than the one that was pushed, and a source and target that are not `dev` and `qa`, or `qa` and `prod`. In pull the merge (`manifest_committed`) is `merged_at` of the pull request that `promote.yaml` opened, and the rest is read from the Application of `qa` as for any other change (`argocd_events.py events --env qa`).

## Recording a fault (spec 013c)

`fault_reported` is the first moment the mechanism said that something is wrong. In push it is the end (`completed_at`, whole seconds) of the first step of the run that failed. In pull it is the arrival of the first record of the Application, after it names the revision, that shows one of three **signals** (`detail.signal`; `detail.signals` lists every one the record shows, in this order): `operation-failed` (`status.operationState.phase` Failed or Error), `sync-retried` (`status.operationState.retryCount` of at least 1: an attempt failed and ArgoCD scheduled another, which is the first thing a person sees of a refused sync) and `health-degraded` (`status.health.status` Degraded). A sync that succeeded and a health that is Progressing are **no signal**: for a Deployment that cannot start, ArgoCD reports Degraded only when the Deployment's `progressDeadlineSeconds` (600 s unless the manifest sets it) has passed without progress, so the report of a bad release in pull comes about ten minutes after the sync that said it had succeeded. The watch keeps the operation's message (`status.operationState.message`, at most 300 characters; the event keeps 200) so that the reason of a failed sync is in the record.

```bash
# pull: a bad release (the sync succeeds, the health turns Degraded) or a refused manifest (the sync fails)
$AE events --watch watch.jsonl --revision <C2> --since <ts of change_pushed> $ARGS --app app1 [--allow-failed]    # --allow-failed: an operation that ended Failed or Error writes no apply_finished
$AE fault  --watch watch.jsonl --revision <C2> --since <ts of change_pushed> $ARGS --app app1                    # exit 3: the watch shows no signal (a finding, not an error)
# push: the apply job failed (a rollout that did not finish; an apply refused before it applied)
scripts/events/push_events.py github --failed --repo triplom/infrastructure-repo --commit <sha> $ARGS --app app1 [--workflow-run <id>] [--event workflow_dispatch]
scripts/events/push_events.py github --events apply_finished ...           # only the named events (the run of a retry adds the end of the apply that the first run lacks)
scripts/events/push_events.py fault --repo triplom/infrastructure-repo --commit <sha> $ARGS [--workflow-run <id>] [--event workflow_dispatch]   # exit 3: the run succeeded
# the pause of the node (api-outage), by the harness, right after docker pause / docker unpause return
$EV emit $ARGS --event outage_started --source harness --env dev --detail '{"seconds":60,"container":"dev-cluster-control-plane"}'
$EV emit $ARGS --event outage_ended   --source harness --env dev --detail '{"seconds":60,"container":"dev-cluster-control-plane"}'
```

`argocd_events.py events --allow-failed` reads the delivery of a revision whose operation ended Failed or Error (it writes `change_detected` and `apply_started`, no `apply_finished`; an operation still `Running` is refused, and so is every other refusal of `events`), and `argocd_events.py fault` writes `fault_reported` from the first signal. `push_events.py github --failed` reads a run whose conclusion is `failure` (any other is refused) and writes the events that exist: an apply that was refused before it applied has no `APPLIED` line, so no `apply_finished`; one that stopped halfway has it for the applications that have a line. Without `--failed` a run that did not succeed is refused as before. `fault` of either collector exits **3** when there is nothing to report (push: the run succeeded; pull: no signal in the watch), and 1 on data it cannot read exactly (a gap before the report, a watch that started after the stimulus, a failed job without a failed step).

**What a report means is a decision, not a fact.** The research design defines FalseSuccess as "the pipeline or the Sync reports success but the desired state is not reached within the timeout" and does not fix the timeout. The events keep both times: `apply_finished` (the sync or the apply says it applied) and `fault_reported` (the first signal), so the false-success proportion can be stated for any timeout; the class of a run in the validation matrix uses the window of its scenario.

**The pause of the control plane** (`outage_started`, `outage_ended`): `docker pause` of the container of the control-plane node freezes every process in it: the API server, etcd, the scheduler and the controller manager. The two worker nodes of the cluster are not paused: their kubelets, the pods on them (the applications, and ArgoCD, which runs there) go on, but nothing can read or write the API server until the pause ends, and a pod that was made just before it can become ready during it. A pause can also begin while a sync is still open, its manifests already applied: the pod is then ready before ArgoCD can record the end of the operation, so `ready` may be before `apply_finished` and the interval between them is negative (seen in the final pass, spec 010). The push runner, outside the cluster, finds the API unreachable. This is the fault "the cluster does not answer for a fixed time": an outage of the control plane, not of the data plane (a first version of this text and of the chain assumed that everything was frozen; the first real cell showed a pod becoming ready during the pause).

## Limits

- Two clocks and 1-s timestamps: the intervals that cross them are known to a few tenths of a second, not better; stated with each number.
- `ready` is the transition time of the pods' `Ready` condition (1 s), read after the rollout; a pod that restarts later would move it, so the cluster is read right after the run.
- A run that did not succeed is collected only with `--failed` (push, spec 013c) and its first failed step is read by `fault`; a run that was cancelled or is not finished is refused (exit 1).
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
