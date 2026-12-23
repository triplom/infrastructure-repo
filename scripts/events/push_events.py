#!/usr/bin/env python3
"""The timing events of a push run (spec 008): read, after the workflow ended, from the records GitHub keeps of a `deploy-apps.yaml` run (run, job and step times; the job log of the apply
job) and written in the schema of scripts/events/events.py. Nothing of the pipeline is changed: the job names, the step names and the log lines read here are a contract that
scripts/events/tests/static_checks.py enforces.

  push_events.py github --repo OWNER/REPO --commit SHA --file F --run-id R --scenario S --app APP [--app APP ...] [--env dev] [--workflow-run ID] [--event push|workflow_dispatch]
                         [--failed] [--events A,B]
  push_events.py fault   --repo OWNER/REPO --commit SHA --file F --run-id R --scenario S [--env dev] [--workflow-run ID] [--event push|workflow_dispatch]
  push_events.py promotion --repo OWNER/REPO --commit SHA --file F --run-id R --scenario S --source dev|qa --env qa|prod --app APP [--app APP ...] [--applications all] [--workflow-run ID]

Writes build_started, image_pushed, manifest_committed, change_detected, apply_started and, per application, apply_finished (GitHub's clock; whole seconds from the API, milliseconds from
the log). The events of the harness (change_pushed, clock_offset) and of the cluster (ready, all_ready: events.py cluster) come from their own commands. Exit 0 | 1 | 2 | 3.

`--failed` (spec 013c) reads a run whose conclusion is `failure` instead of one that succeeded and writes the events that exist: an apply refused before it applied has no APPLIED line, so no
apply_finished. `--events A,B` writes only those events (the run of a manual retry adds the apply_finished that the first run lacks). `fault` writes fault_reported: the end of the first step of
the run that failed; it exits 3, a finding and not an error, when the run succeeded.

`promotion` (spec 013e) reads a run of `promote-apps.yaml`: ONE job (`Promote <applications> <source> to <target>`) that commits the tags to main and applies them, so the API has no step times for
the commit or the apply and the log of the job has them. change_detected is the start of the job (API), manifest_committed the `PUSHED` line, apply_started the `TARGET` line and apply_finished,
per named application, its last `APPLIED` line (the lines carry GitHub's millisecond time stamps). A run whose log has no `PUSHED` line promoted nothing, and one whose `RESULT ok` names another
commit than the one that was pushed applied something else: both are refused and nothing is written.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import events as E  # noqa: E402

WORKFLOW = "deploy-apps.yaml"
BUILD_JOB, BUILD_STEP = "Build images / build-images", "Build, smoke-test and publish"
TAG_JOB, TAG_STEP = "Commit the dev tags", "Commit the dev tags"
APPLY_JOB, APPLY_STEP = "Apply to dev", "Apply the dev overlays"
PROMOTE_WORKFLOW = "promote-apps.yaml"
PROMOTE_JOB = "Promote {applications} {source} to {target}"
PROMOTE_STEP = "Promote, commit to main, push, apply the target overlays"
PROMOTIONS = (("dev", "qa"), ("qa", "prod"))
LOG_LINE = re.compile(r"^\ufeff?(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z) (.*)$")


class Fail(Exception):
    pass


class NotReported(Fail):
    """The run succeeded: there is nothing to report, a finding about the treatment and not an error of the data (exit 3)."""


def gh(*args):
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise Fail(f"gh api {args[-1] if args else ''} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def documents(text):
    dec, i, out = json.JSONDecoder(), 0, []
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        obj, i = dec.raw_decode(text, i)
        out.append(obj)
    return out


COLLECTED = ("build_started", "image_pushed", "manifest_committed", "change_detected", "apply_started", "apply_finished")


def find_run(repo, commit, run_id, event="push", accept=("success",), workflow=WORKFLOW):
    runs = json.loads(gh(f"repos/{repo}/actions/workflows/{workflow}/runs?head_sha={commit}&event={event}&per_page=20")).get("workflow_runs", [])
    if run_id is not None:
        runs = [r for r in runs if str(r["id"]) == str(run_id)]
    if not runs:
        raise Fail(f"no run of {workflow} for the commit {commit[:7]}" + (f" with the id {run_id}" if run_id is not None else ""))
    if len(runs) > 1:
        raise Fail(f"more than one run of {workflow} for the commit {commit[:7]} ({', '.join(str(r['id']) for r in runs)}): name one with --workflow-run")
    run = runs[0]
    if run.get("status") != "completed" or run.get("conclusion") not in accept:
        why = "a sequence is collected only from a run that succeeded" if accept == ("success",) else "this reads a run that failed" if accept == ("failure",) else "a run that was cancelled or is not finished says nothing"
        raise Fail(f"the run {run['id']} is {run.get('status')}/{run.get('conclusion')}, not completed/{' or '.join(accept)}: {why}")
    return run


def pick(jobs, name, step_prefix):
    job = next((j for j in jobs if j["name"] == name), None)
    if job is None:
        raise Fail(f"the job '{name}' is not in the run (jobs: {', '.join(j['name'] for j in jobs)})")
    step = next((s for s in job.get("steps", []) if s["name"].startswith(step_prefix)), None)
    if step is None:
        raise Fail(f"the step '{step_prefix}...' is not in the job '{name}'")
    for k in ("started_at", "completed_at"):
        if not job.get(k) or not step.get(k):
            raise Fail(f"the job '{name}' or its step '{step['name']}' has no {k}")
    return job, step


def applied_times(log, apps, failed=False):
    """The timestamp of the last APPLIED line of every application, and the commit of the RESULT ok line. For a run that failed only the lines that exist, and no commit."""
    last, commit = {}, None
    for line in log.splitlines():
        m = LOG_LINE.match(line)
        if not m:
            continue
        ts, text = m.groups()
        a = re.match(r"^APPLIED (\S+) ", text)
        if a and a.group(1) in apps:
            last[a.group(1)] = (ts, text[:80])
        r = re.match(r"^RESULT ok env=\S+ commit=([0-9a-f]{40}) ", text)
        if r:
            commit = r.group(1)
    if failed:
        return last, commit
    if commit is None:
        raise Fail(f"the log of '{APPLY_JOB}' has no 'RESULT ok env=... commit=<40 hex>' line: the apply did not finish")
    for a in apps:
        if a not in last:
            raise Fail(f"the log of '{APPLY_JOB}' has no APPLIED line for {a}")
    return last, commit


def step_spans(log):
    """`gh run view --log` of one job (lines `job TAB step TAB line`): [(step, time of its first line, time of its last line)] in the order of the first lines."""
    spans = {}
    for line in log.splitlines():
        parts = line.split("\t", 2)
        m = LOG_LINE.match(parts[2]) if len(parts) == 3 else None
        if m:
            span = spans.setdefault(parts[1], [m.group(1), m.group(1)])
            span[1] = m.group(1)
    return [(k, v[0], v[1]) for k, v in spans.items()]


def step_seconds(log):
    """[(step, first line as a schema timestamp, seconds)]: from the first line of a step to the first line of the next one; the last step lasts to its own last line."""
    spans = [(n, E.from_github_ts(a), E.from_github_ts(b)) for n, a, b in step_spans(log)]
    return [(n, a, round(E.parse_ts(spans[i + 1][1] if i + 1 < len(spans) else b) - E.parse_ts(a), 1)) for i, (n, a, b) in enumerate(spans)]


def collect(repo, commit, run_id, scenario, apps, env, workflow_run, event="push", failed=False, only=None):
    run = find_run(repo, commit, workflow_run, event, ("failure",) if failed else ("success",))
    attempt = run.get("run_attempt", 1)
    jobs = documents(gh("--paginate", f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100", "--jq", ".jobs[]"))
    build, build_step = pick(jobs, BUILD_JOB, BUILD_STEP)
    tag, tag_step = pick(jobs, TAG_JOB, TAG_STEP)
    apply_job, apply_step = pick(jobs, APPLY_JOB, APPLY_STEP)
    last, bot = applied_times(gh(f"repos/{repo}/actions/jobs/{apply_job['id']}/logs"), apps, failed)
    base = {"run": run["id"], "attempt": attempt}

    def api(event, job, step, ts):
        return E.make(run_id, scenario, "push", event, "github-api", E.from_github_ts(ts), env, None, dict(base, job=job["name"], step=step["name"] if step else None))

    rows = [
        api("build_started", build, None, build["started_at"]),
        api("image_pushed", build, build_step, build_step["completed_at"]),
        api("manifest_committed", tag, tag_step, tag_step["completed_at"]),
        api("change_detected", apply_job, None, apply_job["started_at"]),
        api("apply_started", apply_job, apply_step, apply_step["started_at"]),
    ]
    for a in apps:
        if a not in last:
            continue
        ts, text = last[a]
        detail = dict(base, job=apply_job["name"], line=text)
        if bot:
            detail["commit"] = bot
        rows.append(E.make(run_id, scenario, "push", "apply_finished", "github-log", E.from_github_ts(ts), env, a, detail))
    return [r for r in rows if only is None or r["event"] in only]


def promotion_lines(log, apps):
    """(time of the PUSHED line, its commit, time of the TARGET line, its text, {app: (time, text) of its last APPLIED line}, commit of the RESULT ok line) of the log of a promotion job."""
    pushed = target = result = None
    last = {}
    for line in log.splitlines():
        m = LOG_LINE.match(line)
        if not m:
            continue
        ts, text = m.groups()
        p = re.match(r"^PUSHED ([0-9a-f]{40}) ", text)
        if p and pushed is None:
            pushed = (ts, p.group(1))
        if re.match(r"^TARGET \S+ \S+ ", text) and target is None:
            target = (ts, text[:80])
        a = re.match(r"^APPLIED (\S+) ", text)
        if a and a.group(1) in apps:
            last[a.group(1)] = (ts, text[:80])
        r = re.match(r"^RESULT ok env=\S+ commit=([0-9a-f]{40}) ", text)
        if r:
            result = r.group(1)
    if pushed is None:
        raise Fail("the log of the promotion has no 'PUSHED <40 hex> ...' line: nothing was promoted (the target already had the tags of the source)")
    if target is None:
        raise Fail("the log of the promotion has no TARGET line: the apply did not begin")
    for a in apps:
        if a not in last:
            raise Fail(f"the log of the promotion has no APPLIED line for {a}")
    if result is None:
        raise Fail("the log of the promotion has no 'RESULT ok env=... commit=<40 hex>' line: the apply did not finish")
    if result != pushed[1]:
        raise Fail(f"the commit that was applied ({result[:7]}) is not the commit that was pushed ({pushed[1][:7]})")
    return pushed[0], pushed[1], target[0], target[1], last, result


def promotion(repo, commit, run_id, scenario, apps, source, env, applications, workflow_run):
    """The events of a run of promote-apps.yaml: the job starts, the tags are pushed, the apply to the target begins, each application is applied."""
    run = find_run(repo, commit, workflow_run, "workflow_dispatch", ("success",), PROMOTE_WORKFLOW)
    attempt = run.get("run_attempt", 1)
    jobs = documents(gh("--paginate", f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100", "--jq", ".jobs[]"))
    name = PROMOTE_JOB.format(applications=applications, source=source, target=env)
    job_, step = pick(jobs, name, PROMOTE_STEP)
    pushed_ts, sha, target_ts, target_line, last, result = promotion_lines(gh(f"repos/{repo}/actions/jobs/{job_['id']}/logs"), apps)
    base = {"run": run["id"], "attempt": attempt, "job": job_["name"]}

    def make(event, source_, ts, app, detail):
        return E.make(run_id, scenario, "push", event, source_, E.from_github_ts(ts), env, app, dict(base, **detail))

    rows = [make("change_detected", "github-api", job_["started_at"], None, {}),
            make("manifest_committed", "github-log", pushed_ts, None, {"commit": sha}),
            make("apply_started", "github-log", target_ts, None, {"line": target_line})]
    for a in apps:
        ts, text = last[a]
        rows.append(make("apply_finished", "github-log", ts, a, {"line": text, "commit": result}))
    return rows


def fault(repo, commit, run_id, scenario, env, workflow_run, event="push"):
    """fault_reported: the end of the first step of the run that failed (the API's whole seconds)."""
    run = find_run(repo, commit, workflow_run, event, ("success", "failure"))
    if run["conclusion"] == "success":
        raise NotReported(f"the run {run['id']} succeeded: the pipeline reported no fault")
    attempt = run.get("run_attempt", 1)
    jobs = documents(gh("--paginate", f"repos/{repo}/actions/runs/{run['id']}/attempts/{attempt}/jobs?per_page=100", "--jq", ".jobs[]"))
    failed = [(s["completed_at"], j, s) for j in jobs for s in j.get("steps", []) if s.get("conclusion") == "failure" and s.get("completed_at")]
    if not failed:
        raise Fail(f"the run {run['id']} failed but no step of its jobs failed (a job that failed without a failed step is not read as a report of a step)")
    ts, job, step = min(failed, key=lambda f: f[0])
    return [E.make(run_id, scenario, "push", "fault_reported", "github-api", E.from_github_ts(ts), env, None, {"signal": "step-failed", "run": run["id"], "attempt": attempt, "job": job["name"],
                                                                                                                 "step": step["name"]})]


def event_names(text):
    names = text.split(",")
    bad = [n for n in names if n not in COLLECTED]
    if bad:
        raise argparse.ArgumentTypeError(f"{', '.join(repr(n) for n in bad)} is not an event this collector writes ({', '.join(COLLECTED)})")
    return names


def main(argv=None):
    ap = argparse.ArgumentParser(prog="push_events.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("github")
    p.add_argument("--repo", required=True)
    p.add_argument("--commit", required=True)
    p.add_argument("--file", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--scenario", required=True)
    p.add_argument("--app", action="append", required=True)
    p.add_argument("--env", default="dev")
    p.add_argument("--workflow-run")
    p.add_argument("--event", default="push", choices=("push", "workflow_dispatch"))
    p.add_argument("--failed", action="store_true")
    p.add_argument("--events", type=event_names)
    p = sub.add_parser("fault")
    for flag in ("--repo", "--commit", "--file", "--run-id", "--scenario"):
        p.add_argument(flag, required=True)
    p.add_argument("--env", default="dev", choices=E.ENVS)
    p.add_argument("--workflow-run")
    p.add_argument("--event", default="push", choices=("push", "workflow_dispatch"))
    p = sub.add_parser("promotion")
    for flag in ("--repo", "--commit", "--file", "--run-id", "--scenario", "--source"):
        p.add_argument(flag, required=True)
    p.add_argument("--app", action="append", required=True)
    p.add_argument("--env", default="qa", choices=E.ENVS)
    p.add_argument("--applications", default="all")
    p.add_argument("--workflow-run")
    a = ap.parse_args(argv)
    if a.cmd == "promotion" and (a.source, a.env) not in PROMOTIONS:
        ap.error(f"promotion {a.source} -> {a.env} is not one: only dev -> qa and qa -> prod")
    try:
        if a.cmd == "promotion":
            rows = promotion(a.repo, a.commit, a.run_id, a.scenario, a.app, a.source, a.env, a.applications, a.workflow_run)
            E.append(a.file, rows)
            print(f"collected {len(rows)} events of the run of {PROMOTE_WORKFLOW} for {a.commit[:7]}: {a.source} -> {a.env}")
            return 0
        if a.cmd == "fault":
            rows = fault(a.repo, a.commit, a.run_id, a.scenario, a.env, a.workflow_run, a.event)
            E.append(a.file, rows)
            print(f"collected {len(rows)} event of the run of {WORKFLOW} for {a.commit[:7]}: signal=step-failed, {rows[0]['detail']['job']} / {rows[0]['detail']['step'][:40]}")
            return 0
        rows = collect(a.repo, a.commit, a.run_id, a.scenario, a.app, a.env, a.workflow_run, a.event, a.failed, a.events)
        E.append(a.file, rows)
    except NotReported as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 3
    except (Fail, ValueError, KeyError, OSError, subprocess.SubprocessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"collected {len(rows)} events of the run of {WORKFLOW} for {a.commit[:7]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
