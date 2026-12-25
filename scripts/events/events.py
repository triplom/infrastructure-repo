#!/usr/bin/env python3
"""Timing events of a change, in the schema `gitops-events/1` (spec 008; docs/events.md). Shared by the push and the pull repository: the same schema, the same validator, the same
reading of the cluster, so that the two scenarios are measured with the same instrument.

  events.py emit --file F --run-id R --scenario S --treatment T --event E --source SRC [--ts TS] [--env ENV] [--app APP] [--detail JSON]
  events.py validate FILE [--complete]                 exit 1 if a line is malformed or an event is provably before its cause
  events.py intervals FILE                             CSV: the standard intervals with their uncertainty
  events.py clock-offset --file F --run-id R --scenario S --treatment T [--samples N] [--pause S] [--raw CSV]
  events.py cluster --kubeconfig K --env ENV --app APP [--app APP ...] --file F --run-id R --scenario S --treatment T [--expect-image REF ...]
  events.py vocabulary                                 the Markdown table of docs/events.md
  events.py chains                                     the Markdown table of the chain of each scenario (docs/events.md)

An event's true time lies in [ts, ts + resolution of its source) on its own clock; GitHub's clock is mapped to the host's with the measured offset interval. A sequence is rejected
only when an event is PROVABLY before its cause. Exit codes: 0 | 1 invalid data or a failed read | 2 usage or a refused precondition.
"""
import argparse
import calendar
import datetime
import email.utils
import json
import os
import re
import subprocess
import sys
import time

SCHEMA = "gitops-events/1"
CHAIN = ["change_pushed", "build_started", "image_pushed", "manifest_committed", "change_detected", "apply_started", "apply_finished", "ready", "all_ready"]
META = ["clock_offset"]
EXTRA = ["manual_action", "drift_injected", "drift_detected", "drift_corrected", "fault_reported", "outage_started", "outage_ended"]
DRIFT_KINDS = ("scale", "edit", "delete")
# What the delivery mechanism said when it first reported that something is wrong (spec 013c): a step of the push run that failed, or one of the three signals of an Application.
FAULT_SIGNALS = ("step-failed", "operation-failed", "sync-retried", "health-degraded")
VOCABULARY = CHAIN + EXTRA + META
PER_APP = ("apply_finished", "ready")
# The chain of a scenario (spec 013b): its events in the order a cause precedes its effect, and whether each is required. A scenario that has none here has the chain of a delivery (CHAIN).
DELIVERY = [("build_started", False), ("image_pushed", False), ("manifest_committed", False), ("change_detected", True), ("apply_started", True), ("apply_finished", True)]
DRIFT = [("drift_injected", True), ("drift_detected", False), ("manual_action", False)] + [(n, False) for n, _ in DELIVERY] + [("drift_corrected", True)]
# The faults (spec 013c). A bad release is delivered (the sync or the apply says so) and never becomes ready; a refused manifest is detected and never applied; a pause of the control plane is a delivery with two more events.
BAD_IMAGE = [("change_pushed", True), ("build_started", False), ("image_pushed", False), ("manifest_committed", False), ("change_detected", True), ("apply_started", True), ("apply_finished", True),
             ("fault_reported", True)]
INVALID_MANIFEST = [("change_pushed", True), ("manual_action", False), ("build_started", False), ("image_pushed", False), ("manifest_committed", False), ("change_detected", True),
                    ("apply_started", False), ("fault_reported", True)]
API_OUTAGE = [(n, True) for n in CHAIN[:5]] + [("outage_started", True), ("outage_ended", True), ("fault_reported", False), ("manual_action", False)] + [(n, True) for n in CHAIN[5:]]
SCENARIO_CHAINS = {
    "first-deploy": [("manual_action", True)] + DELIVERY + [("ready", True), ("all_ready", True)],
    "drift-scale": DRIFT,
    "drift-edit": DRIFT,
    "drift-delete": DRIFT,
    "bad-image": BAD_IMAGE,
    "invalid-manifest": INVALID_MANIFEST,
    "api-outage": API_OUTAGE,
}
# The scale scenarios (spec 013d) are first deploys of 3, 5 and 10 applications: the chain of `first-deploy` under their own names (the raw data name the scenario that was run, and the harness groups by it).
SCALES = (3, 5, 10)
SCENARIO_CHAINS.update({f"scale-{n}": SCENARIO_CHAINS["first-deploy"] for n in SCALES})
# The promotion of dev to qa (spec 013e) has the chain of a first deploy: a person's action, a commit that moves the tags, the delivery of it, the Ready pods. The one thing that differs between the two
# mechanisms is the order of two events: in push the ONE job of `promote-apps` starts (change_detected, the runner picks it up) and then commits the tags (manifest_committed, the PUSHED line), in pull
# the merge of the pull request (manifest_committed) comes first and ArgoCD notices it afterwards (change_detected). The pair is therefore not ordered in push, and is ordered in pull.
SCENARIO_CHAINS["promotion"] = SCENARIO_CHAINS["first-deploy"]
# Pairs of a chain that are not ordered: the correction of a drift is seen by an independent instrument (the one-second sampler) while the operation runs, and the line that marks the end of the
# operation says nothing about when the object was patched (a push apply logs it when the apply of the application returns; ArgoCD's finishedAt has a resolution of one second). A design decision,
# not something the data needed: in the eleven real runs of spec 013b the correction was seen after that line every time.
NOT_ORDERED = {s: {("apply_finished", "drift_corrected")} for s in ("drift-scale", "drift-edit", "drift-delete")}
NOT_ORDERED_IN_PUSH = {"promotion": {("manifest_committed", "change_detected")}}
# The pause of the control plane begins (the live detection) before or after the apply starts, a refused apply reports during the pause, the apply that finally applies comes after the retry of a person,
# and a pod that the control plane made just before the pause becomes ready on its worker node during it (the time is the kubelet's; the API server learns of it when it is back).
NOT_ORDERED["api-outage"] = ({(a, b) for a in ("outage_started", "outage_ended", "fault_reported", "manual_action") for b in ("apply_started", "apply_finished")} | {("outage_ended", "fault_reported")}
                             | {("outage_ended", "ready"), ("outage_ended", "all_ready")})
# A pause that begins while an operation is still open, its manifests already applied: the pod becomes ready during the pause and the operation is recorded as finished only when the API server is back.
NOT_ORDERED["api-outage"] |= {("apply_finished", "ready"), ("apply_finished", "all_ready")}
DEFAULT_CHAIN_SCENARIOS = ("incremental-change", "rollback")
DELIVERY_PAIRS = [("change_pushed", "build_started"), ("build_started", "image_pushed"), ("image_pushed", "manifest_committed"), ("manifest_committed", "change_detected"), ("change_detected", "apply_started"),
                  ("apply_started", "apply_finished"), ("apply_finished", "all_ready"), ("manifest_committed", "all_ready"), ("change_pushed", "all_ready")]
FIRST_DEPLOY_PAIRS = [("manual_action", "build_started"), ("build_started", "image_pushed"), ("image_pushed", "manifest_committed"), ("manifest_committed", "change_detected"), ("manual_action", "change_detected"),
                      ("change_detected", "apply_started"), ("apply_started", "apply_finished"), ("apply_finished", "all_ready"), ("manual_action", "all_ready")]
DRIFT_PAIRS = [("drift_injected", "drift_detected"), ("drift_detected", "apply_started"), ("apply_started", "apply_finished"), ("apply_started", "drift_corrected"), ("apply_finished", "drift_corrected"), ("drift_injected", "manual_action"),
               ("manual_action", "drift_corrected"), ("drift_injected", "drift_corrected")]
BAD_IMAGE_PAIRS = [("change_pushed", "build_started"), ("build_started", "image_pushed"), ("image_pushed", "manifest_committed"), ("manifest_committed", "change_detected"), ("change_detected", "apply_started"),
                   ("apply_started", "apply_finished"), ("apply_finished", "fault_reported"), ("change_detected", "fault_reported"), ("apply_started", "fault_reported"), ("change_pushed", "fault_reported")]
INVALID_MANIFEST_PAIRS = [("change_pushed", "manual_action"), ("manual_action", "build_started"), ("build_started", "image_pushed"), ("image_pushed", "manifest_committed"),
                          ("manifest_committed", "change_detected"), ("manual_action", "change_detected"), ("change_pushed", "change_detected"), ("change_detected", "apply_started"),
                          ("change_detected", "fault_reported"), ("apply_started", "fault_reported"), ("manual_action", "fault_reported"), ("change_pushed", "fault_reported")]
API_OUTAGE_PAIRS = DELIVERY_PAIRS + [("change_detected", "outage_started"), ("outage_started", "outage_ended"), ("outage_ended", "all_ready"), ("outage_ended", "manual_action"), ("manual_action", "all_ready"),
                                     ("change_detected", "fault_reported"), ("fault_reported", "manual_action")]
SCENARIO_PAIRS = {"first-deploy": FIRST_DEPLOY_PAIRS, "drift-scale": DRIFT_PAIRS, "drift-edit": DRIFT_PAIRS, "drift-delete": DRIFT_PAIRS, "bad-image": BAD_IMAGE_PAIRS, "invalid-manifest": INVALID_MANIFEST_PAIRS,
                  "api-outage": API_OUTAGE_PAIRS}
SCENARIO_PAIRS.update({f"scale-{n}": FIRST_DEPLOY_PAIRS for n in SCALES})
SCENARIO_PAIRS["promotion"] = FIRST_DEPLOY_PAIRS + [("manual_action", "manifest_committed"), ("manifest_committed", "apply_started")]
TREATMENTS = ("push", "pull-polling", "pull-webhook")
ENVS = ("dev", "qa", "prod")
# source -> (clock, resolution in seconds)
SOURCES = {
    "harness": ("local", 0.001),
    "github-api": ("github", 1.0),
    "github-log": ("github", 0.001),
    "kubernetes-api": ("local", 1.0),
    "argocd-api": ("local", 1.0),
}
REQUIRED = ("schema", "run_id", "scenario", "treatment", "event", "ts", "clock", "source")
OPTIONAL = ("env", "app", "detail")
TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VOCAB = {
    "change_pushed": ("The commit of the change reaches `origin/main`: the harness records the time `git push` returns", "same"),
    "build_started": ("The build job of `build-images.yaml` starts (GitHub-hosted runner)", "same: the pull repository calls the same workflow"),
    "image_pushed": ("The step `Build, smoke-test and publish` ends: every image is in GHCR", "same"),
    "manifest_committed": ("The step that commits the new tags to the dev overlays ends: the commit is on `origin/main` (after the verification jobs of `build-images.yaml`); a promotion (`promote-apps.yaml`): the `PUSHED` line of the log of its one job (millisecond time stamp)",
                           "same; a promotion: the merge of the pull request that `promote.yaml` opened (`merged_at`, whole seconds from GitHub's API)"),
    "change_detected": ("The runner picks up the apply job (`started_at` of the job); a promotion: the start of its one job, which is before it commits the tags", "ArgoCD has resolved, rendered and compared the new revision: the first record of the Application's watch that names it (its status, its operation request or its operation state); polling: ArgoCD's next refresh finds it; webhook: the refresh that the relay asks for (`detail.trigger`)"),
    "apply_started": ("The apply step starts: `scripts/cd/apply-env.sh` begins, and its validation is part of the interval; a promotion: the `TARGET` line of the log (the same moment, from the log)", "ArgoCD's sync operation for the revision starts (`status.operationState.startedAt`; the earliest of the applications of the change)"),
    "apply_finished": ("Per application: the last `APPLIED` line of the step's log (the server-side apply returned; a promotion: of the job's log)", "Per application: its sync operation for the revision ended Succeeded (`status.operationState.finishedAt`): the resources are applied, not yet Ready"),
    "ready": ("Per application: the latest `Ready` transition of its pods, once the rollout is complete", "same"),
    "all_ready": ("The latest `ready` of the change", "same"),
    "manual_action": ("What a person has to do after the stimulus, started by the harness: the dispatch of `deploy-apps` on `main` (the time before the request is sent); a promotion: the dispatch of `promote-apps`; `detail.action` names it",
                      "same, with the action of this treatment: `argocd/root.sh` for a first deploy, the dispatch of `promote.yaml` for a promotion (the merge of its pull request is a second action, recorded in `result.json` and not an event of its own); a drift needs none (self-heal), so the event does not exist there"),
    "drift_injected": ("The harness changes a live object of dev by hand: the time the `kubectl` command (`scale`, `set image` or `delete` of a Deployment) returned; `detail.kind` and `detail.object`", "same"),
    "drift_detected": ("Does not exist in push: nothing looks at the live objects between two applies (`docs/cd.md`, \"No continuous reconciliation\"); its absence is the finding",
                       "The first record of the Application's watch after the injection that reports `OutOfSync` or an operation not seen before: the controller saw the live object differ from Git"),
    "drift_corrected": ("The first one-second sample of the Deployment at which its replicas and image equal the baseline and the rollout is complete (during the apply of the manual action: the sampler does not wait for the run to end); `detail.call_ms` is the duration of the read",
                        "same, after ArgoCD's self-heal"),
    "fault_reported": ("The first moment the run says that something is wrong: the end (`completed_at`) of the first step of the run that failed, whole seconds from GitHub's API (`detail.signal` is `step-failed`; `detail.job` and `detail.step` name it); a run that succeeded has none",
                       "The first record of the Application, after the stimulus and once it names the revision, that shows a signal (`detail.signal`, and `detail.signals` for every one the record shows): `operation-failed` (the sync operation ended Failed or Error), `sync-retried` (`retryCount` of at least 1: an attempt failed and another is scheduled) or `health-degraded` (for a Deployment, `progressDeadlineSeconds` passed without progress). A sync that succeeded and a health that is Progressing are no signal"),
    "outage_started": ("The harness pauses the control-plane node container of the throw-away cluster (`docker pause`) at the delivery moment of the treatment: the time the command returned; `detail.seconds` is the requested duration, `detail.container` the container. The API server, etcd, the scheduler and the controller manager stop; the worker nodes, their kubelets and the pods on them go on, and so does the runner of this treatment, outside the cluster, which finds the API unreachable",
                       "same: ArgoCD runs on the worker nodes and goes on, but every read and write of the API server fails until the pause ends"),
    "outage_ended": ("The time `docker unpause` of the same container returned", "same"),
    "clock_offset": ("The interval in which GitHub's clock minus the host's lies (meta event, not part of the chain)", "same"),
}


def chain_of(scenario):
    """[(event, required)] in order: the chain of the scenario, or the chain of a delivery."""
    return SCENARIO_CHAINS.get(scenario) or [(n, True) for n in CHAIN]


def fmt_ts(dt):
    dt = dt.astimezone(datetime.timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def now_ts():
    return fmt_ts(datetime.datetime.now(datetime.timezone.utc))


def parse_ts(s):
    return datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc).timestamp()


def from_github_ts(s):
    """'2026-12-17T10:03:08Z' (the API) or '2026-12-17T10:03:19.7123456Z' (a log line) -> the schema's timestamp (milliseconds, truncated)."""
    m = re.match(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?Z$", s or "")
    if not m:
        raise ValueError(f"not a GitHub timestamp: {s!r}")
    return f"{m.group(1)}.{(m.group(2) or '0')[:3].ljust(3, '0')}Z"


def make(run_id, scenario, treatment, event, source, ts=None, env=None, app=None, detail=None):
    if source not in SOURCES:
        raise ValueError(f"unknown source '{source}'")
    e = {"schema": SCHEMA, "run_id": run_id, "scenario": scenario, "treatment": treatment, "event": event, "ts": ts or now_ts(), "clock": SOURCES[source][0], "source": source}
    for k, v in (("env", env), ("app", app), ("detail", detail)):
        if v is not None:
            e[k] = v
    bad = check_event(e)
    if bad:
        raise ValueError("; ".join(bad))
    return e


def check_event(e):
    """The structural problems of one event."""
    if not isinstance(e, dict):
        return ["the line is not a JSON object"]
    out = []
    for k in REQUIRED:
        if k not in e:
            out.append(f"the key '{k}' is missing")
    for k in e:
        if k not in REQUIRED and k not in OPTIONAL:
            out.append(f"the key '{k}' is not in the schema")
    if out:
        return out
    if e["schema"] != SCHEMA:
        out.append(f"schema is '{e['schema']}', not '{SCHEMA}'")
    for k in ("run_id", "scenario"):
        if not isinstance(e[k], str) or not TOKEN_RE.match(e[k]):
            out.append(f"{k} '{e[k]}' is not a plain token")
    if e["treatment"] not in TREATMENTS:
        out.append(f"treatment '{e['treatment']}' is not one of {', '.join(TREATMENTS)}")
    if e["event"] not in VOCABULARY:
        out.append(f"the event '{e['event']}' is not in the vocabulary")
    if not isinstance(e["ts"], str) or not TS_RE.match(e["ts"]):
        out.append(f"ts '{e['ts']}' is not UTC with milliseconds (YYYY-MM-DDTHH:MM:SS.mmmZ)")
    else:
        try:
            parse_ts(e["ts"])
        except ValueError:
            out.append(f"ts '{e['ts']}' is not a calendar time")
    if e["source"] not in SOURCES:
        out.append(f"the source '{e['source']}' is not one of {', '.join(SOURCES)}")
    elif e["clock"] != SOURCES[e["source"]][0]:
        out.append(f"the clock '{e['clock']}' does not fit the source '{e['source']}' (its clock is '{SOURCES[e['source']][0]}')")
    if "env" in e and e["env"] not in ENVS:
        out.append(f"env '{e['env']}' is not one of {', '.join(ENVS)}")
    if "app" in e and (not isinstance(e["app"], str) or not TOKEN_RE.match(e["app"])):
        out.append(f"app '{e['app']}' is not a plain token")
    if "detail" in e and not isinstance(e["detail"], dict):
        out.append("detail is not an object")
    if e.get("event") == "clock_offset" and not out:
        d = e.get("detail") or {}
        if not all(isinstance(d.get(k), (int, float)) and not isinstance(d.get(k), bool) for k in ("lo_ms", "hi_ms", "samples")) or d["lo_ms"] > d["hi_ms"]:
            out.append("a clock_offset event needs detail {lo_ms, hi_ms, samples} with lo_ms <= hi_ms")
    if e.get("event") == "manual_action" and not out:
        action = (e.get("detail") or {}).get("action")
        if not isinstance(action, str) or not action:
            out.append("a manual_action event needs detail {action}: the text of what the person does")
    if e.get("event") == "drift_injected" and not out:
        d = e.get("detail") or {}
        if d.get("kind") not in DRIFT_KINDS or not isinstance(d.get("object"), str) or not d["object"]:
            out.append(f"a drift_injected event needs detail {{kind, object}} with kind one of {', '.join(DRIFT_KINDS)}")
    if e.get("event") == "fault_reported" and not out:
        signal = (e.get("detail") or {}).get("signal")
        if signal not in FAULT_SIGNALS:
            out.append(f"a fault_reported event needs detail {{signal}} with signal one of {', '.join(FAULT_SIGNALS)}")
    if e.get("event") in ("outage_started", "outage_ended") and not out:
        d = e.get("detail") or {}
        if not isinstance(d.get("container"), str) or not d["container"]:
            out.append(f"an {e['event']} event needs detail {{container}}: the name of the node container that was paused")
        seconds = d.get("seconds")
        if e["event"] == "outage_started" and (not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds <= 0):
            out.append("an outage_started event needs detail {seconds, container} with seconds a positive number: the duration that was asked for")
    return out


def offset_of(rows):
    """The hull of the clock_offset events, in seconds: (lo, hi) of GitHub's clock minus the host's; None without one."""
    spans = [(r["detail"]["lo_ms"] / 1000.0, r["detail"]["hi_ms"] / 1000.0) for r in rows if r["event"] == "clock_offset"]
    return (min(s[0] for s in spans), max(s[1] for s in spans)) if spans else None


def bounds(e, other_clock, off):
    """The window of an event on the clock it is compared on: its own; an event on GitHub's clock compared with one on the host's is mapped to the host's with the offset interval."""
    t = parse_ts(e["ts"])
    res = SOURCES[e["source"]][1]
    if e["clock"] == "github" and other_clock != "github":
        return t - off[1], t + res - off[0]
    return t, t + res


def label(e):
    return e["event"] + (f"[{e['app']}]" if "app" in e else "")


def not_ordered_pairs(scenario, treatment):
    """The pairs of a chain that are not ordered for this scenario and treatment (the events of the pair are of two independent instruments, or the mechanism makes one come first)."""
    pairs = set(NOT_ORDERED.get(scenario, ()))
    if treatment == "push":
        pairs |= NOT_ORDERED_IN_PUSH.get(scenario, set())
    return pairs


def validate_events(rows, complete=False):
    out = []
    for i, e in enumerate(rows, 1):
        out += [f"event {i}: {p}" for p in check_event(e)]
    if out:
        return out
    if not rows:
        return ["the file holds no event"]
    for k in ("run_id", "scenario", "treatment"):
        if len({r[k] for r in rows}) > 1:
            out.append(f"the file mixes several values of {k}: {', '.join(sorted({r[k] for r in rows}))}")
    chain_def = chain_of(rows[0]["scenario"])
    names = [n for n, _ in chain_def]
    for r in rows:
        if r["event"] not in META and r["event"] not in names:
            out.append(f"the event {label(r)} is not in the chain of the scenario {r['scenario']} (its chain: {', '.join(names)})")
    for r in rows:
        if r["event"] == "drift_injected" and r["scenario"].startswith("drift-") and r["detail"]["kind"] != r["scenario"][len("drift-"):]:
            out.append(f"the kind of the drift ({r['detail']['kind']}) is not the one of the scenario {r['scenario']}")
    seen = set()
    for r in rows:
        key = (r["event"], r.get("app"))
        if r["event"] in names and key in seen:
            out.append(f"duplicate event {label(r)}")
        seen.add(key)
    off = offset_of(rows)
    if off is None and any(r["clock"] == "github" for r in rows):
        out.append("events on the GitHub clock need a clock_offset event (the two clocks cannot be compared without it)")
    if out:
        return out
    chain = [r for r in rows if r["event"] in names]
    for i, a_name in enumerate(names):
        for b_name in names[i + 1:]:
            if (a_name, b_name) in not_ordered_pairs(rows[0]["scenario"], rows[0]["treatment"]):
                continue
            for a in (r for r in chain if r["event"] == a_name):
                for b in (r for r in chain if r["event"] == b_name):
                    if "app" in a and "app" in b and a["app"] != b["app"]:
                        continue
                    a_lo, _ = bounds(a, b["clock"], off)
                    _, b_hi = bounds(b, a["clock"], off)
                    if round(b_hi, 6) <= round(a_lo, 6):
                        out.append(f"{label(b)} ({b['ts']}) is before {label(a)} ({a['ts']}), its cause")
    if complete:
        present = {r["event"] for r in chain}
        for n, required in chain_def:
            if required and n not in present:
                out.append(f"the chain is incomplete: {n} is missing")
        if "ready" in names:
            applied = {r["app"] for r in chain if r["event"] == "apply_finished" and "app" in r}
            ready = {r["app"] for r in chain if r["event"] == "ready" and "app" in r}
            for a in sorted(ready - applied):
                out.append(f"the application {a} is ready but has no apply_finished")
            for a in sorted(applied - ready):
                out.append(f"the application {a} was applied but has no ready")
            readies = [r for r in chain if r["event"] == "ready"]
            alls = [r for r in chain if r["event"] == "all_ready"]
            if readies and alls and alls[0]["ts"] != max(readies, key=lambda r: parse_ts(r["ts"]))["ts"]:
                out.append(f"all_ready ({alls[0]['ts']}) is not the latest ready ({max(r['ts'] for r in readies)})")
    return out


def read_events(path):
    rows, out = [], []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                out.append(f"line {n} is blank")
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                out.append(f"line {n} is not JSON")
    return rows, out


def validate_file(path, complete=False):
    rows, out = read_events(path)
    if out:
        return out
    return validate_events(rows, complete)


def append(path, rows):
    """Append the events (one write each, O_APPEND): an existing file is extended, never rewritten."""
    data = "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows).encode()
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def intervals(rows):
    """The standard intervals of a sequence: {event: 'a->b', seconds, plus_minus}. The latest instance of an event that exists per application stands for it."""
    off = offset_of(rows)
    chain = [r for r in rows if r["event"] in VOCABULARY and r["event"] not in META]

    def local_mid(r):
        m = parse_ts(r["ts"]) + SOURCES[r["source"]][1] / 2
        return m - (off[0] + off[1]) / 2 if r["clock"] == "github" and off else m

    pairs = SCENARIO_PAIRS.get(rows[0]["scenario"], DELIVERY_PAIRS) if rows else DELIVERY_PAIRS
    out = []
    for a_name, b_name in pairs:
        if rows and rows[0]["treatment"] == "push" and (a_name, b_name) in NOT_ORDERED_IN_PUSH.get(rows[0]["scenario"], ()):
            continue
        a_any = [r for r in chain if r["event"] == a_name]
        b_any = [r for r in chain if r["event"] == b_name]
        if not a_any or not b_any:
            continue
        a, b = max(a_any, key=local_mid), max(b_any, key=local_mid)
        if a["clock"] != b["clock"] and off is None:
            raise ValueError("an interval across the two clocks needs a clock_offset event")
        a_lo, a_hi = bounds(a, b["clock"], off)
        b_lo, b_hi = bounds(b, a["clock"], off)
        pm = ((a_hi - a_lo) + (b_hi - b_lo)) / 2
        out.append({"event": f"{a_name}->{b_name}", "seconds": round((b_lo + b_hi) / 2 - (a_lo + a_hi) / 2, 3), "plus_minus": round(pm, 4)})
    return out


def offset_interval(samples):
    """samples: (t_before, t_after, date_header_seconds) on the host's clock. The server's time when it answered is in [D, D+1) and the host's in [t0, t1]: the offset (server minus host)
    is in [D - t1, D + 1 - t0). The intersection of the samples' windows; an empty intersection is an error."""
    lo = max(d - t1 for _, t1, d in samples)
    hi = min(d + 1 - t0 for t0, _, d in samples)
    if lo > hi:
        raise ValueError(f"the samples of the Date header do not agree (the intersection is empty: {lo:.3f} > {hi:.3f})")
    return lo, hi


def measure_offset(n=20, pause=0.17):
    samples = []
    for i in range(n):
        t0 = time.time()
        r = subprocess.run(["gh", "api", "-i", "/rate_limit"], capture_output=True, text=True, timeout=60)
        t1 = time.time()
        if r.returncode != 0:
            raise RuntimeError(f"gh api /rate_limit failed: {r.stderr.strip()[:200]}")
        date = next((line.split(":", 1)[1].strip() for line in r.stdout.splitlines() if line.lower().startswith("date:")), None)
        if not date:
            raise RuntimeError("the response has no Date header")
        samples.append((t0, t1, calendar.timegm(email.utils.parsedate(date))))
        time.sleep(pause * (1 + (i % 3) * 0.37))
    return offset_interval(samples), samples


def kubectl(kubeconfig, *args):
    r = subprocess.run(["kubectl", "--kubeconfig", kubeconfig, "--request-timeout=60s", *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args[:3])} failed: {r.stderr.strip()[:300]}")
    return r.stdout


class Refused(Exception):
    pass


def check_kubeconfig(kubeconfig, env):
    if not os.path.isfile(kubeconfig):
        raise Refused(f"the kubeconfig {kubeconfig} is not readable")
    c = json.loads(kubectl(kubeconfig, "config", "view", "--minify", "-o", "json"))["clusters"][0]
    if c["name"] != f"kind-{env}-cluster":
        raise Refused(f"the kubeconfig names the cluster '{c['name']}', not kind-{env}-cluster")
    if not re.match(r"^https://(127\.0\.0\.1|localhost|\[::1\]):", c["cluster"]["server"]):
        raise Refused(f"the API server '{c['cluster']['server']}' is not loopback (the experiment clusters listen on loopback only)")


def cluster_ready(kubeconfig, env, apps, expect_images=()):
    """One `ready` event per application and `all_ready`: read from the Deployments and the pods, refused unless every rollout is complete."""
    out, latest = [], 0.0
    for app in apps:
        ns = f"{app}-{env}"
        deps = json.loads(kubectl(kubeconfig, "get", "deployments", "-n", ns, "-o", "json")).get("items", [])
        if not deps:
            raise RuntimeError(f"{ns} has no Deployment")
        for d in deps:
            s, n = d.get("status", {}), d["spec"]["replicas"]
            if not (n > 0 and s.get("observedGeneration", 0) >= d["metadata"]["generation"] and s.get("updatedReplicas") == n and s.get("readyReplicas") == n and s.get("availableReplicas") == n and s.get("replicas") == n):
                raise RuntimeError(f"the rollout of {ns}/{d['metadata']['name']} is not complete (replicas {n}, updated {s.get('updatedReplicas')}, ready {s.get('readyReplicas')}, available {s.get('availableReplicas')})")
        pods = [p for p in json.loads(kubectl(kubeconfig, "get", "pods", "-n", ns, "-o", "json")).get("items", []) if not p["metadata"].get("deletionTimestamp") and p["status"].get("phase") != "Succeeded"]
        times = []
        for p in pods:
            cond = next((c for c in p["status"].get("conditions", []) if c["type"] == "Ready"), None)
            if p["status"].get("phase") != "Running" or not cond or cond["status"] != "True":
                raise RuntimeError(f"the pod {ns}/{p['metadata']['name']} is not Ready")
            times.append(cond["lastTransitionTime"])
        if not times:
            raise RuntimeError(f"{ns} has no running pod")
        images = sorted({c["image"] for p in pods for c in p["spec"]["containers"]})
        for ref in expect_images:
            same = [i for i in images if i.rsplit(":", 1)[0] == ref.rsplit(":", 1)[0]]
            if same and set(same) != {ref}:
                raise RuntimeError(f"the pods of {ns} run {', '.join(same)}, not {ref}")
        t = max(from_github_ts(x) for x in times)
        latest = max(latest, parse_ts(t))
        out.append((app, t, {"pods": len(pods), "images": images}))
    for ref in expect_images:
        repo = ref.rsplit(":", 1)[0]
        if not any(i.rsplit(":", 1)[0] == repo for _, _, d in out for i in d["images"]):
            raise RuntimeError(f"no pod runs the image {ref}")
    return out, fmt_ts(datetime.datetime.fromtimestamp(latest, datetime.timezone.utc))


def vocabulary_table():
    rows = ["| Event | Push | Pull | Source (push) | Source (pull) |", "|---|---|---|---|---|"]
    srcs = {"change_pushed": "harness", "build_started": "github-api", "image_pushed": "github-api", "manifest_committed": "github-api", "change_detected": "github-api", "apply_started": "github-api",
            "apply_finished": "github-log", "ready": "kubernetes-api", "all_ready": "kubernetes-api", "clock_offset": "harness", "manual_action": "harness", "drift_injected": "harness",
            "drift_detected": None, "drift_corrected": "kubernetes-api", "fault_reported": "github-api", "outage_started": "harness", "outage_ended": "harness"}
    from_argocd = ("change_detected", "apply_started", "apply_finished", "drift_detected", "fault_reported")
    for n in VOCABULARY:
        push = f"`{srcs[n]}`" if srcs[n] else "none"
        rows.append(f"| `{n}` | {VOCAB[n][0]} | {VOCAB[n][1]} | {push} | `{'argocd-api' if n in from_argocd else srcs[n]}` |")
    return "\n".join(rows)


def not_ordered(scenario):
    pairs = [(a, b, "") for a, b in sorted(NOT_ORDERED.get(scenario, ()))] + [(a, b, " (push only)") for a, b in sorted(NOT_ORDERED_IN_PUSH.get(scenario, ()))]
    return "; ".join(f"`{a}` and `{b}`{note}" for a, b, note in pairs) or "-"


def chains_table():
    """One row per scenario that has a chain: its events in order; an event that may be absent is marked; the pair that is not ordered is named."""
    rows = ["| Scenario | Chain, in order (an event marked optional may be absent; every other one is required by `validate --complete`) | Not ordered with each other |", "|---|---|---|"]
    chains = {n: [(e, True) for e in CHAIN] for n in DEFAULT_CHAIN_SCENARIOS}
    chains.update(SCENARIO_CHAINS)
    for scenario, chain in chains.items():
        rows.append(f"| `{scenario}` | " + ", ".join(f"`{e}`" + ("" if required else " (optional)") for e, required in chain) + f" | {not_ordered(scenario)} |")
    return "\n".join(rows)


def common(p):
    p.add_argument("--file", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--scenario", required=True)
    p.add_argument("--treatment", required=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="events.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("emit")
    common(p)
    p.add_argument("--event", required=True)
    p.add_argument("--source", required=True)
    p.add_argument("--ts")
    p.add_argument("--env")
    p.add_argument("--app")
    p.add_argument("--detail")
    p = sub.add_parser("validate")
    p.add_argument("file")
    p.add_argument("--complete", action="store_true")
    p = sub.add_parser("intervals")
    p.add_argument("file")
    p = sub.add_parser("clock-offset")
    common(p)
    p.add_argument("--samples", type=int, default=20)
    p.add_argument("--pause", type=float, default=0.17)
    p.add_argument("--raw", help="also write the samples (round trip, the window of each) to this CSV file")
    p = sub.add_parser("cluster")
    common(p)
    p.add_argument("--kubeconfig", required=True)
    p.add_argument("--env", required=True)
    p.add_argument("--app", action="append", required=True)
    p.add_argument("--expect-image", action="append", default=[])
    sub.add_parser("vocabulary")
    sub.add_parser("chains")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "emit":
            detail = json.loads(a.detail) if a.detail else None
            append(a.file, [make(a.run_id, a.scenario, a.treatment, a.event, a.source, a.ts, a.env, a.app, detail)])
        elif a.cmd == "validate":
            problems = validate_file(a.file, a.complete)
            for pr in problems:
                print(f"FAIL {pr}")
            if problems:
                return 1
            print(f"ok   {a.file}: valid" + (" and complete" if a.complete else ""))
        elif a.cmd == "intervals":
            rows, bad = read_events(a.file)
            if bad:
                raise ValueError("; ".join(bad))
            print("interval,seconds,plus_minus_seconds")
            for r in intervals(rows):
                print(f"{r['event']},{r['seconds']},{r['plus_minus']}")
        elif a.cmd == "clock-offset":
            (lo, hi), samples = measure_offset(a.samples, a.pause)
            append(a.file, [make(a.run_id, a.scenario, a.treatment, "clock_offset", "harness", detail={"lo_ms": round(lo * 1000), "hi_ms": round(hi * 1000), "samples": len(samples), "method": "date-header of gh api /rate_limit"})])
            if a.raw:
                with open(a.raw, "a", encoding="utf-8") as f:
                    if f.tell() == 0:
                        f.write("measurement,sample,rtt_ms,date_epoch,window_lo_ms,window_hi_ms\n")
                    tag = os.path.basename(a.file) + "@" + now_ts()
                    for i, (t0, t1, d) in enumerate(samples, 1):
                        f.write(f"{tag},{i},{round((t1 - t0) * 1000)},{d},{round((d - t1) * 1000)},{round((d + 1 - t0) * 1000)}\n")
            print(f"clock offset (GitHub minus host): [{lo * 1000:.0f}, {hi * 1000:.0f}] ms from {len(samples)} samples")
        elif a.cmd == "cluster":
            check_kubeconfig(a.kubeconfig, a.env)
            ready, latest = cluster_ready(a.kubeconfig, a.env, a.app, a.expect_image)
            rows = [make(a.run_id, a.scenario, a.treatment, "ready", "kubernetes-api", t, a.env, app, d) for app, t, d in ready]
            rows.append(make(a.run_id, a.scenario, a.treatment, "all_ready", "kubernetes-api", latest, a.env, None, {"apps": list(a.app)}))
            append(a.file, rows)
        elif a.cmd == "vocabulary":
            print(vocabulary_table())
        elif a.cmd == "chains":
            print(chains_table())
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2 if a.cmd == "emit" else 1
    except (RuntimeError, OSError, subprocess.SubprocessError, KeyError, IndexError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
