#!/usr/bin/env python3
"""Tables of the REAL timing-events run (spec 008, evidence E4 and E5), generated from the raw files that scripts/cd/tests/real-events-run.sh wrote. Nothing is typed by hand
(constitution principle VII).

usage: events_tables.py DIR
Inputs in DIR: events.jsonl, intervals.csv, clock.csv, checks.tsv, state.csv, host.csv, ci/run-change/{run.json,images.json}, ci/run-revert/{run.json,images.json}, ci/run-promotion/{run.json,job.log}, settings-*.json.
Output: DIR/tables.md
"""
import collections
import datetime
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent / "events"))
from evidence_tables import load, read_csv, table  # noqa: E402
import events as E  # noqa: E402
import push_events as P  # noqa: E402

MEANING = {
    "change_pushed->build_started": "from the push to the start of the build job (GitHub queue and runner start)",
    "build_started->image_pushed": "build, smoke test and publish of the images",
    "image_pushed->manifest_committed": "verification jobs of the build workflow (anonymous pull, pull by a KIND cluster) and the tag commit",
    "manifest_committed->change_detected": "from the tag commit to the runner starting the apply job",
    "change_detected->apply_started": "the job's set-up, the checkout and the installation of the pinned tools until the apply step starts (the steps of the job are in a table below)",
    "apply_started->apply_finished": "the apply step until the last server-side apply returned (includes the script's validation)",
    "apply_finished->all_ready": "from the last apply to the last pod Ready (the rollout)",
    "manifest_committed->all_ready": "the deploy latency: from the tag commit to Ready pods (the interval comparable with the pull scenario)",
    "manual_action->build_started": "from the person's dispatch of the workflow to the start of its build job (the request, GitHub's queue and the runner start)",
    "manual_action->change_detected": "from the dispatch to the runner starting the apply job",
    "manual_action->all_ready": "a first deploy: from the person's dispatch to Ready pods of every application",
    "drift_injected->manual_action": "how long the drift stood before a person acted (the observation window)",
    "manual_action->drift_corrected": "from the person's dispatch to the first sample at which the live object equals the baseline and is Ready",
    "apply_started->drift_corrected": "from the start of the apply job to the first sample at which the live object equals the baseline and the rollout is complete: the correction as the sampler sees it",
    "apply_finished->drift_corrected": "from the last server-side apply (the log line of the end of the apply) to that sample; negative when the sampler saw the correction before the log line (the two are not ordered)",
    "drift_injected->drift_corrected": "how long the live state differed from Git",
    "change_pushed->manual_action": "from the push of the invalid change to the person's dispatch of the workflow (the quiet time that was waited to show that nothing started by itself)",
    "change_pushed->change_detected": "from the push of a change to the first record or log of the delivery that names it (a refused manifest has no tag commit)",
    "change_detected->fault_reported": "from the first sign that the delivery has the change to the first signal that something is wrong",
    "apply_started->fault_reported": "from the start of the apply or sync to the first signal that something is wrong",
    "change_pushed->fault_reported": "from the push to the first signal: how long a person waits before the mechanism says that something is wrong",
    "manual_action->fault_reported": "from the person's dispatch to the first signal that something is wrong",
    "fault_reported->manual_action": "from the first signal to the person's dispatch again (the retry)",
    "change_detected->outage_started": "from the first sign that the delivery has the change to the pause of the node: the lag of the live detection of the delivery moment",
    "outage_started->outage_ended": "how long the node was paused (docker pause to docker unpause)",
    "outage_ended->all_ready": "from the end of the pause to the last pod Ready: the recovery",
    "outage_ended->manual_action": "from the end of the pause to the person's dispatch again",
    "apply_finished->fault_reported": "from the last server-side apply of a run that failed to the end of the first failed step: the rollout that did not finish (the timeout of `--rollout-timeout`)",
    "change_pushed->all_ready": "the total: from the push to Ready pods",
}

# What differs in a promotion (spec 013e): ONE job of promote-apps.yaml starts (change_detected), commits the tags to main (the PUSHED line: manifest_committed), applies the target overlays (the TARGET
# line: apply_started) and waits for the rollouts.
MEANING_OF = {
    "promotion": {
        "manual_action->manifest_committed": "from the person's dispatch of promote-apps.yaml to the push of the promotion commit to main by the job (the `PUSHED` line of its log)",
        "change_detected->apply_started": "from the start of the job to the start of the apply of the target overlays (the `TARGET` line): the job's set-up, the checkout, the pinned tools, the plan, the commit and its push",
        "manifest_committed->apply_started": "from the push of the promotion commit to the start of the apply of the target overlays, in the same job",
        "manual_action->all_ready": "the promotion end to end: from the person's dispatch to Ready pods of the promoted application",
    },
}


def meaning(rows, interval):
    """What an interval covers: the text of the scenario of the run where it has one, else the general one."""
    scenario = rows[0]["scenario"] if rows else ""
    return MEANING_OF.get(scenario, {}).get(interval) or MEANING.get(interval, "")


def seconds(a, b):
    f = lambda s: datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return int((f(b) - f(a)).total_seconds())


def main(d):
    d = pathlib.Path(d)
    parts = ["# Evidence tables: the real timing-events run (spec 008)", "",
             "Generated by `scripts/cd/tests/events_tables.py` from the raw files in this directory. Do not edit by hand.", ""]
    n = 0

    def add(caption, body, source):
        nonlocal n
        n += 1
        parts.extend([f"**Table {n}.** {caption}", "", body, "", f"Source: {source}", ""])

    checks = read_csv(d / "checks.tsv", "\t")
    if checks:
        per = collections.OrderedDict()
        for r in checks:
            c = per.setdefault(r["step"], [0, 0, 0])
            c[0] += 1
            c[1 if r["result"] == "ok" else 2] += 1
        add("Checks of the real run per step.", table(["Step", "Checks", "Passed", "Failed"], [[k, v[0], v[1], v[2]] for k, v in per.items()]), "`checks.tsv`")
    rows = []
    if (d / "events.jsonl").exists():
        rows = [json.loads(line) for line in (d / "events.jsonl").read_text().splitlines()]
        names = [n for n, _ in E.chain_of(rows[0]["scenario"])]
        order = {n: i for i, n in enumerate(names + E.META)}
        seq = sorted([r for r in rows if r["event"] in names], key=lambda r: (order[r["event"]], r.get("app", "")))
        body = []
        for r in seq:
            det = r.get("detail", {})
            src = f"job `{det['job']}`" + (f", step `{det['step'][:40]}`" if det.get("step") else "") if "job" in det else f"{det.get('pods', '')} pod(s)" if "pods" in det else ""
            if "action" in det:
                src = f"the person's action: {det['action']}"
            elif "kind" in det:
                src = f"{det['kind']} of `{det['object']}`"
            body.append([f"`{r['event']}`", r.get("app", "-"), r["ts"], f"{r['clock']} / {r['source']}", E.SOURCES[r["source"]][1], src])
        add("The events of the run in the order of the chain (the file is `events.jsonl`, one JSON object per line).", table(["Event", "Application", "Time (UTC)", "Clock / source", "Resolution (s)", "Read from"], body), "`events.jsonl`")
    iv = read_csv(d / "intervals.csv")
    if iv:
        add("The intervals of the sequence with their uncertainty (half of the sum of the widths of the two windows; the window of an event on GitHub's clock is widened by the width of the clock-offset interval when it is mapped to the host's clock, so the offset adds half of its width).",
            table(["Interval", "Seconds", "+- seconds", "What it covers"], [[f"`{r['interval']}`", r["seconds"], r["plus_minus_seconds"], meaning(rows, r["interval"])] for r in iv]), "`intervals.csv`")
    clock = read_csv(d / "clock.csv")
    if clock:
        meas = collections.OrderedDict()
        for r in clock:
            meas.setdefault(r["measurement"], []).append(r)
        body = []
        for k, v in meas.items():
            lo, hi = max(int(r["window_lo_ms"]) for r in v), min(int(r["window_hi_ms"]) for r in v)
            body.append([k.split("@", 1)[1], len(v), min(int(r["rtt_ms"]) for r in v), max(int(r["rtt_ms"]) for r in v), lo, hi, hi - lo])
        add("The clock offset (GitHub's clock minus the host's), measured before and after the run: the intersection of the windows of the samples of the `Date` header.",
            table(["Measured at (UTC)", "Samples", "Round trip min (ms)", "Round trip max (ms)", "Offset from (ms)", "Offset to (ms)", "Width (ms)"], body), "`clock.csv`")
    for label, title in (("run-change", "the change"), ("run-revert", "its revert"), ("run-promotion", "the promotion")):
        promotion = label == "run-promotion"
        rj = load(d / "ci" / label / "run.json")
        if rj:
            body = [[j["name"], j["started_utc"], j["completed_utc"], seconds(j["started_utc"], j["completed_utc"]), j["conclusion"]] for j in rj["jobs"]]
            add(f"The jobs of the real {'promotion workflow' if promotion else '`deploy-apps`'} run{'' if promotion else f' that {title} started'} (run {rj['run_id']}, event `{rj['event']}`, conclusion `{rj['conclusion']}`).", table(["Job", "Started (UTC)", "Completed (UTC)", "Seconds", "Conclusion"], body), f"`ci/{label}/run.json`")
        jl = d / "ci" / label / "job.log"
        if jl.exists():
            add("Where the time of the job goes in the promotion run: the steps of the job, from the time stamps of its log (a step lasts until the next one starts)." if promotion else f"Where the time of the apply job goes in the run that {title} started: the steps of the job, from the time stamps of its log (a step lasts until the next one starts).",
                table(["Step", "First log line (UTC)", "Seconds"], [list(r) for r in P.step_seconds(jl.read_text(encoding="utf-8"))]), f"`ci/{label}/job.log`")
        im = load(d / "ci" / label / "images.json")
        if im:
            add(f"The images the build reported for the run of {title}.", table(["Image", "Tag", "State", "Digest"], [[i["name"], i["tag"], i["state"], (i.get("digest") or "-")[:19]] for i in im]), f"`ci/{label}/images.json`")
    state = read_csv(d / "state.csv")
    if state:
        add("Main and the cluster: the baseline, the preparation, the promotion and the end state." if rows and rows[0]["scenario"] == "promotion" else "Main and the cluster: the baseline, the change, the revert and the end state.", table(["What", "Value"], [[r["what"], f"`{r['value']}`"] for r in state]), "`state.csv`")
    host = read_csv(d / "host.csv")
    if host:
        add("Memory available and load of the host while the run was in progress.", table(["When", "Time (UTC)", "MemAvailable (MiB)", "Load (1 min)"], [[r["phase"], r["time_utc"], r["mem_available_mib"], r["load1"]] for r in host]), "`host.csv`")
    (d / "tables.md").write_text("\n".join(parts) + "\n")
    print(f"{n} tables written to {d / 'tables.md'}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: events_tables.py DIR")
    main(sys.argv[1])
