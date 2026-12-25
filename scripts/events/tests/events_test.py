#!/usr/bin/env python3
"""Tests of scripts/events/events.py (spec 008; shared with the pull repository): the schema, the validator and its order rule (the uncertainty window of each source and the clock offset
between GitHub and the host), the arithmetic of the clock offset, the intervals, `emit` and `cluster` (readiness of the pods; a fake `kubectl`). No network, no cluster, no GitHub.
The collector of the push pipeline is tested in push_events_test.py.

usage: events_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import datetime
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.environ.get("EVENTS_SCRIPTS", os.path.abspath(os.path.join(HERE, "..")))
sys.path.insert(0, SCRIPTS)
import events as E  # noqa: E402

EVENTS = os.path.join(SCRIPTS, "events.py")
RUN = "t-0001"

FAKE_GH = r"""#!/usr/bin/env bash
# fake gh: serves the records of $FAKE_GH_DIR; logs every call
printf '%s\n' "$*" >>"${FAKE_GH_DIR}/calls.log"
case "$*" in
  *rate_limit*)
    shift_s="${FAKE_GH_SHIFT:-0.5}"
    printf 'HTTP/2.0 200 OK\nCache-Control: no-cache\nDate: %s\nServer: github.com\n\n{}\n' "$(date -u -d "now + ${shift_s} seconds" '+%a, %d %b %Y %H:%M:%S GMT')" ;;
  *"/runs?"*) cat "${FAKE_GH_DIR}/runs.json" ;;
  *"/jobs?"*) cat "${FAKE_GH_DIR}/jobs.jsonl" ;;
  *"/logs"*) all="$*"; id="${all##*jobs/}"; id="${id%%/*}"; cat "${FAKE_GH_DIR}/job-${id}.log" ;;
  *) echo "fake gh: unexpected call: $*" >&2; exit 9 ;;
esac
"""

FAKE_KUBECTL = r"""#!/usr/bin/env bash
# fake kubectl: serves the records of $FAKE_KUBECTL_DIR; logs every call
printf '%s\n' "$*" >>"${FAKE_KUBECTL_DIR}/calls.log"
case "$*" in
  *"config view"*) cat "${FAKE_KUBECTL_DIR}/config.json" ;;
  *"get deployments"*) all="$*"; ns="${all##*-n }"; ns="${ns%% *}"; cat "${FAKE_KUBECTL_DIR}/deployments-${ns}.json" ;;
  *"get pods"*) all="$*"; ns="${all##*-n }"; ns="${ns%% *}"; cat "${FAKE_KUBECTL_DIR}/pods-${ns}.json" ;;
  *) echo "fake kubectl: unexpected call: $*" >&2; exit 9 ;;
esac
"""


def ev(event, ts, clock, source, **kw):
    d = {"schema": E.SCHEMA, "run_id": RUN, "scenario": "incremental-change", "treatment": "push", "event": event, "ts": ts, "clock": clock, "source": source}
    d.update(kw)
    return d


def good():
    """A complete, ordered push sequence (the GitHub clock is 0.3 to 0.7 s ahead of the host's)."""
    return [
        ev("clock_offset", "2026-12-17T10:00:00.500Z", "local", "harness", detail={"lo_ms": 300, "hi_ms": 700, "samples": 20, "method": "date-header"}),
        ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
        ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
        ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
        ev("manifest_committed", "2026-12-17T10:03:00.000Z", "github", "github-api"),
        ev("change_detected", "2026-12-17T10:03:08.000Z", "github", "github-api", env="dev"),
        ev("apply_started", "2026-12-17T10:03:12.000Z", "github", "github-api", env="dev"),
        ev("apply_finished", "2026-12-17T10:03:20.123Z", "github", "github-log", env="dev", app="app1"),
        ev("ready", "2026-12-17T10:03:27.000Z", "local", "kubernetes-api", env="dev", app="app1"),
        ev("all_ready", "2026-12-17T10:03:27.000Z", "local", "kubernetes-api", env="dev"),
    ]


def dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f)


def cat(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def touch(path, text="x"):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def write(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write((r if isinstance(r, str) else json.dumps(r, separators=(",", ":"))) + "\n")


def problems(rows, complete=False):
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "e.jsonl")
        write(p, rows)
        return E.validate_file(p, complete=complete)
    finally:
        shutil.rmtree(d)


class ValidatorTest(unittest.TestCase):
    def test_a_complete_ordered_sequence_is_accepted(self):
        self.assertEqual(problems(good(), complete=True), [])

    def test_an_empty_file_is_rejected(self):
        self.assertTrue(problems([]))

    def test_a_line_that_is_not_json_is_rejected(self):
        self.assertTrue(any("not JSON" in p for p in problems(good() + ["{nope"])))

    def test_a_blank_line_is_rejected(self):
        self.assertTrue(problems(good() + [""]))

    def test_every_required_key_is_required(self):
        for key in ("schema", "run_id", "scenario", "treatment", "event", "ts", "clock", "source"):
            rows = good()
            del rows[1][key]
            self.assertTrue(any(key in p for p in problems(rows)), key)

    def test_an_unknown_key_is_rejected(self):
        rows = good()
        rows[1]["extra"] = 1
        self.assertTrue(any("extra" in p for p in problems(rows)))

    def test_the_schema_version_must_match(self):
        rows = good()
        rows[1]["schema"] = "gitops-events/0"
        self.assertTrue(any("schema" in p for p in problems(rows)))

    def test_an_unknown_event_is_rejected(self):
        rows = good()
        rows[1]["event"] = "deployment_finished"
        self.assertTrue(any("deployment_finished" in p for p in problems(rows)))

    def test_an_unknown_treatment_is_rejected(self):
        rows = good()
        for r in rows:
            r["treatment"] = "gitops"
        self.assertTrue(any("treatment" in p for p in problems(rows)))

    def test_a_timestamp_must_be_utc_with_milliseconds(self):
        for bad in ("2026-12-17T10:00:00Z", "2026-12-17T10:00:00.000+00:00", "2026-12-17 10:00:00.000Z", "2026-12-17T10:00:00.0000Z", "2026-12-17T10:00:00.000z", "17/12/2026"):
            rows = good()
            rows[1]["ts"] = bad
            self.assertTrue(any("ts" in p for p in problems(rows)), bad)

    def test_a_calendar_impossible_timestamp_is_rejected(self):
        rows = good()
        rows[1]["ts"] = "2026-02-30T10:00:00.000Z"
        self.assertTrue(any("ts" in p for p in problems(rows)))

    def test_the_clock_must_fit_the_source(self):
        rows = good()
        rows[2]["clock"] = "local"
        self.assertTrue(any("clock" in p for p in problems(rows)))
        rows = good()
        rows[1]["clock"] = "github"
        self.assertTrue(any("clock" in p for p in problems(rows)))

    def test_an_unknown_source_is_rejected(self):
        rows = good()
        rows[1]["source"] = "prometheus"
        self.assertTrue(any("source" in p for p in problems(rows)))

    def test_one_run_one_scenario_one_treatment_per_file(self):
        for key, value in (("run_id", "t-0002"), ("scenario", "promotion"), ("treatment", "pull-polling")):
            rows = good()
            rows[3][key] = value
            self.assertTrue(any(key in p for p in problems(rows)), key)

    def test_detail_must_be_an_object(self):
        rows = good()
        rows[2]["detail"] = "x"
        self.assertTrue(any("detail" in p for p in problems(rows)))

    def test_run_ids_and_names_are_plain_tokens(self):
        rows = good()
        for r in rows:
            r["run_id"] = "bad id/../x"
        self.assertTrue(any("run_id" in p for p in problems(rows)))

    def test_an_event_of_the_same_clock_cannot_precede_its_cause(self):
        rows = good()
        rows[9]["ts"] = "2026-12-17T09:59:00.000Z"
        rows[8]["ts"] = "2026-12-17T09:59:00.000Z"
        self.assertTrue(any("before" in p for p in problems(rows)))

    def test_an_event_of_the_other_clock_cannot_precede_its_cause_beyond_the_uncertainty(self):
        rows = good()
        rows[2]["ts"] = "2026-12-17T09:59:57.000Z"  # build_started 3 s before the push
        self.assertTrue(any("before" in p for p in problems(rows)))

    def test_a_small_inversion_inside_the_uncertainty_is_accepted(self):
        rows = good()
        # GitHub's clock is ahead by 0.3 to 0.7 s and its timestamps are whole seconds: 10:00:00 on its clock can be 09:59:59.3 .. 10:00:00.7 on the host
        rows[2]["ts"] = "2026-12-17T10:00:00.000Z"
        self.assertEqual(problems(rows), [])

    def test_events_on_the_github_clock_need_a_clock_offset(self):
        rows = [r for r in good() if r["event"] != "clock_offset"]
        self.assertTrue(any("clock_offset" in p for p in problems(rows)))

    def test_a_clock_offset_must_be_an_interval(self):
        rows = good()
        rows[0]["detail"] = {"lo_ms": 700, "hi_ms": 300, "samples": 20, "method": "date-header"}
        self.assertTrue(any("clock_offset" in p for p in problems(rows)))
        rows = good()
        rows[0]["detail"] = {}
        self.assertTrue(any("clock_offset" in p for p in problems(rows)))

    def test_a_wide_offset_makes_a_larger_inversion_acceptable_and_a_narrow_one_not(self):
        rows = good()
        rows[2]["ts"] = "2026-12-17T09:59:59.000Z"
        rows[0]["detail"] = {"lo_ms": 300, "hi_ms": 700, "samples": 20, "method": "date-header"}
        self.assertTrue(problems(rows))
        rows[0]["detail"] = {"lo_ms": -700, "hi_ms": 700, "samples": 2, "method": "date-header"}
        self.assertEqual(problems(rows), [])

    def test_a_chain_event_twice_is_rejected(self):
        rows = good() + [good()[1]]
        self.assertTrue(any("duplicate" in p for p in problems(rows)))

    def test_clock_offset_may_be_measured_twice(self):
        rows = good() + [dict(good()[0], ts="2026-12-17T10:03:30.000Z")]
        self.assertEqual(problems(rows, complete=True), [])

    def test_the_command_exits_0_for_a_good_file_and_1_for_a_bad_one(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "e.jsonl")
            write(p, good())
            ok = subprocess.run([sys.executable, EVENTS, "validate", p, "--complete"], capture_output=True, text=True)
            self.assertEqual((ok.returncode, ok.stdout.startswith("ok")), (0, True))
            bad = good()
            bad[5]["ts"] = "2026-12-17T09:00:00.000Z"
            write(p, bad)
            no = subprocess.run([sys.executable, EVENTS, "validate", p], capture_output=True, text=True)
            self.assertEqual(no.returncode, 1)
            self.assertIn("FAIL", no.stdout)
        finally:
            shutil.rmtree(d)

    def test_complete_needs_every_event_of_the_chain(self):
        for name in E.CHAIN:
            rows = [r for r in good() if r["event"] != name]
            self.assertTrue(any(name in p for p in problems(rows, complete=True)), name)

    def test_a_chain_missing_events_is_fine_without_complete(self):
        rows = [r for r in good() if r["event"] in ("change_pushed", "clock_offset")]
        self.assertEqual(problems(rows), [])

    def test_all_ready_is_the_latest_ready(self):
        rows = good()
        rows.append(ev("apply_finished", "2026-12-17T10:03:20.500Z", "github", "github-log", env="dev", app="app2"))
        rows.append(ev("ready", "2026-12-17T10:03:31.000Z", "local", "kubernetes-api", env="dev", app="app2"))
        self.assertTrue(any("all_ready" in p for p in problems(rows, complete=True)))
        rows[-1]["ts"] = "2026-12-17T10:03:27.000Z"
        self.assertEqual(problems(rows, complete=True), [])

    def test_an_application_that_is_ready_must_have_been_applied(self):
        rows = good()
        rows.append(ev("ready", "2026-12-17T10:03:26.000Z", "local", "kubernetes-api", env="dev", app="app2"))
        self.assertTrue(any("app2" in p for p in problems(rows, complete=True)))

    def test_ready_is_ordered_against_the_apply_of_the_same_application_only(self):
        rows = good()
        rows.append(ev("apply_finished", "2026-12-17T10:03:29.000Z", "github", "github-log", env="dev", app="app2"))
        rows.append(ev("ready", "2026-12-17T10:03:33.000Z", "local", "kubernetes-api", env="dev", app="app2"))
        rows[9]["ts"] = "2026-12-17T10:03:33.000Z"
        rows[8]["ts"] = "2026-12-17T10:03:21.000Z"  # app1 was ready before app2 was applied: allowed
        self.assertEqual(problems(rows, complete=True), [])
        rows[-2]["ts"] = "2026-12-17T10:03:40.000Z"  # app2 applied after its own ready: not allowed
        self.assertTrue(any("app2" in p and "before" in p for p in problems(rows, complete=True)))

    def test_all_ready_cannot_be_later_than_the_latest_ready(self):
        rows = good()
        rows[9]["ts"] = "2026-12-17T10:03:40.000Z"
        self.assertTrue(any("all_ready" in p and "latest ready" in p for p in problems(rows, complete=True)))

    def test_all_ready_cannot_precede_a_ready(self):
        rows = good()
        rows[9]["ts"] = "2026-12-17T10:03:20.000Z"
        self.assertTrue(problems(rows, complete=True))


class OffsetTest(unittest.TestCase):
    def test_the_intersection_of_the_windows(self):
        # server clock = local + 0.5 s; every sample says: offset in [D - t1, D + 1 - t0)
        samples = [(10.0, 10.2, 10), (10.3, 10.5, 10), (10.7, 10.9, 11), (11.1, 11.3, 11)]
        lo, hi = E.offset_interval(samples)
        self.assertAlmostEqual(lo, max(10 - 10.2, 10 - 10.5, 11 - 10.9, 11 - 11.3))
        self.assertAlmostEqual(hi, min(11 - 10.0, 11 - 10.3, 12 - 10.7, 12 - 11.1))

    def test_inconsistent_samples_are_an_error_not_a_number(self):
        with self.assertRaises(ValueError):
            E.offset_interval([(10.0, 10.1, 10), (10.0, 10.1, 15)])

    def test_one_sample_is_as_wide_as_a_second_and_the_round_trip(self):
        lo, hi = E.offset_interval([(10.0, 10.4, 10)])
        self.assertAlmostEqual(hi - lo, 1.4)

    def test_a_fake_server_whose_clock_is_ahead_gives_an_interval_that_holds_it(self):
        d = tempfile.mkdtemp()
        try:
            fake_bin(d, "gh", FAKE_GH)
            env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=d, FAKE_GH_SHIFT="0.5")
            out = subprocess.run([sys.executable, EVENTS, "clock-offset", "--file", os.path.join(d, "e.jsonl"), "--run-id", RUN, "--scenario", "incremental-change", "--treatment", "push", "--samples", "12", "--pause", "0.09", "--raw", os.path.join(d, "clock.csv")],
                                 capture_output=True, text=True, env=env)
            self.assertEqual(out.returncode, 0, out.stderr)
            e = json.loads(cat(os.path.join(d, "e.jsonl")).splitlines()[-1])
            self.assertEqual(e["event"], "clock_offset")
            self.assertLessEqual(e["detail"]["lo_ms"], 500)
            self.assertGreaterEqual(e["detail"]["hi_ms"], 500)
            self.assertLess(e["detail"]["hi_ms"] - e["detail"]["lo_ms"], 500)
            self.assertEqual(E.validate_file(os.path.join(d, "e.jsonl")), [])
            raw = cat(os.path.join(d, "clock.csv")).splitlines()
            self.assertEqual(raw[0], "measurement,sample,rtt_ms,date_epoch,window_lo_ms,window_hi_ms")
            self.assertEqual(len(raw) - 1, 12)
            lo = max(int(r.split(",")[4]) for r in raw[1:])
            hi = min(int(r.split(",")[5]) for r in raw[1:])
            self.assertEqual((lo, hi), (e["detail"]["lo_ms"], e["detail"]["hi_ms"]))
        finally:
            shutil.rmtree(d)


class IntervalsTest(unittest.TestCase):
    def test_each_interval_has_its_uncertainty_and_the_total_spans_the_chain(self):
        rows = {r["event"]: r for r in E.intervals(good())}
        self.assertIn("change_pushed->all_ready", rows)
        total = rows["change_pushed->all_ready"]
        self.assertAlmostEqual(total["seconds"], 207.0 + 0.5 - 0.5 - 0.5 + 0.5, delta=1.5)  # 207 s on the host's clock, the last 1-s resolution inside
        self.assertGreater(total["plus_minus"], 0)
        # a same-clock interval between two sources of 1 s resolution: +-1 s
        ready = rows["apply_finished->all_ready"]
        self.assertGreater(ready["plus_minus"], 0.5)
        # on one clock the offset cancels; across the clocks the uncertainty includes the offset interval (0.4 s wide: +-0.2 s)
        same = rows["apply_started->apply_finished"]
        self.assertAlmostEqual(same["plus_minus"], 0.5005, places=3)
        cross = rows["change_pushed->build_started"]
        self.assertAlmostEqual(cross["plus_minus"], 0.5005 + 0.2, places=3)

    def test_the_deploy_latency_is_the_tag_commit_to_all_ready(self):
        rows = {r["event"]: r for r in E.intervals(good())}
        self.assertIn("manifest_committed->all_ready", rows)


OFFSET = ev("clock_offset", "2026-12-17T10:00:00.500Z", "local", "harness", detail={"lo_ms": 300, "hi_ms": 700, "samples": 20, "method": "date-header"})
APPS = ("app1", "app2", "php-web-app")


def with_scenario(scenario, treatment, rows):
    out = []
    for r in rows:
        r = dict(r)
        r["scenario"], r["treatment"] = scenario, treatment
        out.append(r)
    return out


def first_deploy_pull():
    """A first deploy in pull: a person runs the root script; ArgoCD creates the Applications and syncs them; the pods become Ready (every clock is the host's)."""
    rows = [ev("manual_action", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev", detail={"action": "argocd/root.sh"}),
            ev("change_detected", "2026-12-17T10:00:12.000Z", "local", "argocd-api", env="dev"),
            ev("apply_started", "2026-12-17T10:00:14.000Z", "local", "argocd-api", env="dev")]
    for i, a in enumerate(APPS):
        rows.append(ev("apply_finished", f"2026-12-17T10:00:{20 + i}.000Z", "local", "argocd-api", env="dev", app=a))
    for i, a in enumerate(APPS):
        rows.append(ev("ready", f"2026-12-17T10:00:{30 + i}.000Z", "local", "kubernetes-api", env="dev", app=a))
    rows.append(ev("all_ready", "2026-12-17T10:00:32.000Z", "local", "kubernetes-api", env="dev"))
    return with_scenario("first-deploy", "pull-polling", rows)


def first_deploy_push():
    """A first deploy in push: a person dispatches the workflow; the build finds every image, the tag job commits nothing, the apply job applies everything."""
    rows = [OFFSET, ev("manual_action", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev", detail={"action": "workflow_dispatch deploy-apps"}),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:00:40.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:00:45.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:00:55.000Z", "github", "github-api", env="dev"),
            ev("apply_started", "2026-12-17T10:01:00.000Z", "github", "github-api", env="dev")]
    for i, a in enumerate(APPS):
        rows.append(ev("apply_finished", f"2026-12-17T10:01:{10 + i}.000Z", "github", "github-log", env="dev", app=a))
    for i, a in enumerate(APPS):
        rows.append(ev("ready", f"2026-12-17T10:01:{20 + i}.000Z", "local", "kubernetes-api", env="dev", app=a))
    rows.append(ev("all_ready", "2026-12-17T10:01:22.000Z", "local", "kubernetes-api", env="dev"))
    return with_scenario("first-deploy", "push", rows)


def drift_pull(kind="scale"):
    """A drift in pull: ArgoCD sees the live object differ, its self-heal syncs it, the sampler sees the baseline again."""
    rows = [ev("drift_injected", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev", app="app1", detail={"kind": kind, "object": "deployment/app1"}),
            ev("drift_detected", "2026-12-17T10:00:02.000Z", "local", "argocd-api", env="dev", app="app1", detail={"app": "app1-dev", "rv": "101", "named_by": "sync-status"}),
            ev("apply_started", "2026-12-17T10:00:03.000Z", "local", "argocd-api", env="dev", detail={"app": "app1-dev"}),
            ev("apply_finished", "2026-12-17T10:00:04.000Z", "local", "argocd-api", env="dev", app="app1", detail={"app": "app1-dev", "phase": "Succeeded", "operations": 1}),
            ev("drift_corrected", "2026-12-17T10:00:07.000Z", "local", "kubernetes-api", env="dev", app="app1")]
    return with_scenario(f"drift-{kind}", "pull-polling", rows)


def drift_push(kind="scale"):
    """A drift in push: nothing happens for the whole window; a person dispatches the workflow; its apply corrects the object."""
    rows = [OFFSET, ev("drift_injected", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev", app="app1", detail={"kind": kind, "object": "deployment/app1"}),
            ev("manual_action", "2026-12-17T10:04:00.000Z", "local", "harness", env="dev", detail={"action": "workflow_dispatch deploy-apps"}),
            ev("build_started", "2026-12-17T10:04:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:04:40.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:04:45.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:04:55.000Z", "github", "github-api", env="dev"),
            ev("apply_started", "2026-12-17T10:05:00.000Z", "github", "github-api", env="dev")]
    for i, a in enumerate(APPS):
        rows.append(ev("apply_finished", f"2026-12-17T10:05:{10 + i}.000Z", "github", "github-log", env="dev", app=a))
    rows.append(ev("drift_corrected", "2026-12-17T10:05:20.000Z", "local", "kubernetes-api", env="dev", app="app1"))
    return with_scenario(f"drift-{kind}", "push", rows)


def without(rows, event):
    return [r for r in rows if r["event"] != event]


def moved(rows, event, ts, app=None):
    out = []
    for r in rows:
        r = dict(r)
        if r["event"] == event and (app is None or r.get("app") == app):
            r["ts"] = ts
        out.append(r)
    return out


def at(rows, event):
    return next(r for r in rows if r["event"] == event)


def fault_detail(signal, app="app1"):
    return {"signal": signal, "signals": [signal], "app": f"{app}-dev"}


def bad_image_pull():
    """A bad release in pull: built, tagged, detected, synced (the sync says Succeeded), the new pod never becomes ready, the health says Degraded after the progress deadline."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:02:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:04:00.000Z", "local", "argocd-api", env="dev"),
            ev("apply_started", "2026-12-17T10:04:02.000Z", "local", "argocd-api", env="dev"),
            ev("apply_finished", "2026-12-17T10:04:05.000Z", "local", "argocd-api", env="dev", app="app1"),
            ev("fault_reported", "2026-12-17T10:14:10.000Z", "local", "argocd-api", env="dev", app="app1", detail=fault_detail("health-degraded"))]
    return with_scenario("bad-image", "pull-polling", rows)


def bad_image_push():
    """A bad release in push: the apply job applies it and the rollout wait fails after its timeout; the step that failed is the report."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:03:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:03:08.000Z", "github", "github-api", env="dev"),
            ev("apply_started", "2026-12-17T10:03:12.000Z", "github", "github-api", env="dev"),
            ev("apply_finished", "2026-12-17T10:03:20.123Z", "github", "github-log", env="dev", app="app1"),
            ev("fault_reported", "2026-12-17T10:08:25.000Z", "github", "github-api", env="dev", detail={"signal": "step-failed", "job": "Apply to dev", "step": "Apply the dev overlays"})]
    return with_scenario("bad-image", "push", rows)


def invalid_manifest_pull():
    """An invalid manifest in pull: ArgoCD notices the commit, the sync fails and is retried; nothing is applied."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("change_detected", "2026-12-17T10:02:00.000Z", "local", "argocd-api", env="dev"),
            ev("apply_started", "2026-12-17T10:02:01.000Z", "local", "argocd-api", env="dev"),
            ev("fault_reported", "2026-12-17T10:02:06.500Z", "local", "argocd-api", env="dev", app="app1", detail=fault_detail("sync-retried"))]
    return with_scenario("invalid-manifest", "pull-polling", rows)


def invalid_manifest_push():
    """An invalid manifest in push: no workflow starts; after a quiet minute a person dispatches deploy-apps; its apply job is refused before anything is applied."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("manual_action", "2026-12-17T10:01:05.000Z", "local", "harness", env="dev", detail={"action": "workflow_dispatch deploy-apps"}),
            ev("build_started", "2026-12-17T10:01:10.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:45.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:01:50.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:02:00.000Z", "github", "github-api", env="dev"),
            ev("apply_started", "2026-12-17T10:02:05.000Z", "github", "github-api", env="dev"),
            ev("fault_reported", "2026-12-17T10:02:20.000Z", "github", "github-api", env="dev", detail={"signal": "step-failed", "job": "Apply to dev", "step": "Apply the dev overlays"})]
    return with_scenario("invalid-manifest", "push", rows)


def outage(rows, treatment, scenario="api-outage"):
    return with_scenario(scenario, treatment, rows)


def api_outage_pull():
    """A paused node in pull: the controller is frozen with the API server, and syncs when the node is back."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:02:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:04:00.000Z", "local", "argocd-api", env="dev"),
            ev("outage_started", "2026-12-17T10:04:01.000Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("outage_ended", "2026-12-17T10:05:01.500Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("apply_started", "2026-12-17T10:05:20.000Z", "local", "argocd-api", env="dev"),
            ev("apply_finished", "2026-12-17T10:05:22.000Z", "local", "argocd-api", env="dev", app="app1"),
            ev("ready", "2026-12-17T10:05:40.000Z", "local", "kubernetes-api", env="dev", app="app1"),
            ev("all_ready", "2026-12-17T10:05:40.000Z", "local", "kubernetes-api", env="dev")]
    return outage(rows, "pull-polling")


def api_outage_pull_after_the_apply():
    """The control plane paused a second after the sync finished (the first real cell, spec 013c): the worker nodes carry on, the pod becomes ready on its node during the pause, and the API server
    learns of it when it is back."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:02:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:04:00.200Z", "local", "argocd-api", env="dev"),
            ev("apply_started", "2026-12-17T10:04:00.000Z", "local", "argocd-api", env="dev"),
            ev("apply_finished", "2026-12-17T10:04:01.000Z", "local", "argocd-api", env="dev", app="app1"),
            ev("outage_started", "2026-12-17T10:04:02.300Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("ready", "2026-12-17T10:04:18.000Z", "local", "kubernetes-api", env="dev", app="app1"),
            ev("all_ready", "2026-12-17T10:04:18.000Z", "local", "kubernetes-api", env="dev"),
            ev("outage_ended", "2026-12-17T10:05:02.600Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"})]
    return outage(rows, "pull-polling")


def api_outage_push():
    """A paused node in push, the apply waits and converges: the pause begins (the live detection) a little after the job started, and the apply starts after it ends."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:03:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:03:08.000Z", "github", "github-api", env="dev"),
            ev("outage_started", "2026-12-17T10:03:10.000Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("outage_ended", "2026-12-17T10:04:10.500Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("apply_started", "2026-12-17T10:03:12.000Z", "github", "github-api", env="dev"),
            ev("apply_finished", "2026-12-17T10:04:20.123Z", "github", "github-log", env="dev", app="app1"),
            ev("ready", "2026-12-17T10:04:27.000Z", "local", "kubernetes-api", env="dev", app="app1"),
            ev("all_ready", "2026-12-17T10:04:27.000Z", "local", "kubernetes-api", env="dev")]
    return outage(rows, "push")


def api_outage_push_retried():
    """A paused node in push, the apply is refused (the readiness probe of the cluster) and the run is red; after the node is back a person dispatches deploy-apps, whose apply finishes the job."""
    rows = [OFFSET, ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"),
            ev("build_started", "2026-12-17T10:00:05.000Z", "github", "github-api"),
            ev("image_pushed", "2026-12-17T10:01:30.000Z", "github", "github-api"),
            ev("manifest_committed", "2026-12-17T10:03:00.000Z", "github", "github-api"),
            ev("change_detected", "2026-12-17T10:03:08.000Z", "github", "github-api", env="dev"),
            ev("outage_started", "2026-12-17T10:03:10.000Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("apply_started", "2026-12-17T10:03:12.000Z", "github", "github-api", env="dev"),
            ev("fault_reported", "2026-12-17T10:03:40.000Z", "github", "github-api", env="dev", detail={"signal": "step-failed", "job": "Apply to dev", "step": "Apply the dev overlays"}),
            ev("outage_ended", "2026-12-17T10:04:10.500Z", "local", "harness", env="dev", detail={"seconds": 60, "container": "dev-cluster-control-plane"}),
            ev("manual_action", "2026-12-17T10:04:15.000Z", "local", "harness", env="dev", detail={"action": "workflow_dispatch deploy-apps"}),
            ev("apply_finished", "2026-12-17T10:05:20.123Z", "github", "github-log", env="dev", app="app1"),
            ev("ready", "2026-12-17T10:05:27.000Z", "local", "kubernetes-api", env="dev", app="app1"),
            ev("all_ready", "2026-12-17T10:05:27.000Z", "local", "kubernetes-api", env="dev")]
    return outage(rows, "push")


DRIFTS = ("scale", "edit", "delete")


class ChainTest(unittest.TestCase):
    """Spec 013b: the four events and a chain per scenario."""

    def test_the_four_events_are_in_the_vocabulary(self):
        for n in ("manual_action", "drift_injected", "drift_detected", "drift_corrected"):
            self.assertIn(n, E.VOCAB)
            self.assertEqual(len(E.VOCAB[n]), 2, n)

    def test_a_scenario_without_a_chain_of_its_own_has_the_chain_of_a_delivery(self):
        for scenario in ("incremental-change", "rollback", "a-scenario-nobody-defined"):
            self.assertEqual(E.chain_of(scenario), [(n, True) for n in E.CHAIN], scenario)

    def test_first_deploy_and_the_drifts_have_chains_of_their_own(self):
        first = dict(E.chain_of("first-deploy"))
        self.assertTrue(first["manual_action"])
        self.assertFalse(first["build_started"])
        self.assertTrue(first["all_ready"])
        for kind in DRIFTS:
            drift = dict(E.chain_of(f"drift-{kind}"))
            self.assertTrue(drift["drift_injected"] and drift["drift_corrected"], kind)
            self.assertFalse(drift["drift_detected"] or drift["manual_action"] or drift["apply_finished"], kind)
            self.assertNotIn("ready", drift)
            self.assertNotIn("all_ready", drift)

    def test_the_order_of_a_chain_is_the_order_of_its_list(self):
        names = [n for n, _ in E.chain_of("drift-scale")]
        self.assertEqual(names[0], "drift_injected")
        self.assertEqual(names[-1], "drift_corrected")
        self.assertEqual([n for n, _ in E.chain_of("first-deploy")][0], "manual_action")

    def test_the_new_events_are_refused_in_a_scenario_whose_chain_does_not_have_them(self):
        for scenario in ("incremental-change", "rollback"):
            for extra in ("manual_action", "drift_injected", "drift_detected", "drift_corrected"):
                detail = {"manual_action": {"action": "x"}, "drift_injected": {"kind": "scale", "object": "deployment/app1"}}.get(extra, {})
                rows = with_scenario(scenario, "push", good()) + [ev(extra, "2026-12-17T10:00:01.000Z", "local", "harness", scenario=scenario, detail=detail)]
                self.assertTrue(any("not in the chain of the scenario" in p for p in problems(rows)), (scenario, extra))
        rows = first_deploy_pull() + [ev("drift_injected", "2026-12-17T10:00:01.000Z", "local", "harness", scenario="first-deploy", treatment="pull-polling", detail={"kind": "scale", "object": "deployment/app1"})]
        self.assertTrue(any("not in the chain of the scenario" in p for p in problems(rows)))
        rows = drift_pull() + [ev("ready", "2026-12-17T10:00:08.000Z", "local", "kubernetes-api", scenario="drift-scale", treatment="pull-polling", app="app1")]
        self.assertTrue(any("not in the chain of the scenario" in p for p in problems(rows)))

    def test_a_first_deploy_is_accepted_in_both_treatments(self):
        self.assertEqual(problems(first_deploy_pull(), complete=True), [])
        self.assertEqual(problems(first_deploy_push(), complete=True), [])

    def test_a_first_deploy_needs_the_action_of_the_person(self):
        for rows in (first_deploy_pull(), first_deploy_push()):
            self.assertTrue(any("manual_action is missing" in p for p in problems(without(rows, "manual_action"), complete=True)))

    def test_a_first_deploy_needs_every_application_applied_and_ready(self):
        rows = [r for r in first_deploy_pull() if not (r["event"] == "ready" and r["app"] == "app2")]
        self.assertTrue(any("app2" in p for p in problems(rows, complete=True)))
        rows = [r for r in first_deploy_pull() if not (r["event"] == "apply_finished" and r["app"] == "app2")]
        self.assertTrue(any("app2" in p for p in problems(rows, complete=True)))

    def test_all_ready_of_a_first_deploy_is_the_latest_ready(self):
        rows = moved(first_deploy_pull(), "all_ready", "2026-12-17T10:00:31.500Z")
        self.assertTrue(any("all_ready" in p and "latest" in p for p in problems(rows, complete=True)))

    def test_the_build_events_are_optional_in_a_first_deploy_but_the_detection_is_not(self):
        self.assertEqual(problems(without(first_deploy_push(), "build_started"), complete=True), [])
        self.assertTrue(any("change_detected is missing" in p for p in problems(without(first_deploy_pull(), "change_detected"), complete=True)))

    def test_nothing_in_a_first_deploy_is_before_the_action(self):
        rows = moved(first_deploy_pull(), "change_detected", "2026-12-16T23:59:59.000Z")
        self.assertTrue(any("change_detected" in p and "before manual_action" in p for p in problems(rows, complete=True)))
        rows = moved(first_deploy_push(), "build_started", "2026-12-17T09:59:50.000Z")
        self.assertTrue(any("build_started" in p and "before manual_action" in p for p in problems(rows, complete=True)))

    def test_a_drift_is_accepted_in_both_treatments_for_every_kind(self):
        for kind in DRIFTS:
            self.assertEqual(problems(drift_pull(kind), complete=True), [], kind)
            self.assertEqual(problems(drift_push(kind), complete=True), [], kind)

    def test_a_drift_that_nothing_detected_or_applied_is_a_complete_sequence_too(self):
        rows = [r for r in drift_pull() if r["event"] in ("drift_injected", "drift_corrected")]
        self.assertEqual(problems(rows, complete=True), [])

    def test_a_drift_needs_its_injection_and_its_correction(self):
        for event in ("drift_injected", "drift_corrected"):
            self.assertTrue(any(f"{event} is missing" in p for p in problems(without(drift_pull(), event), complete=True)), event)
        self.assertEqual(problems(without(drift_pull(), "drift_corrected")), [])

    def test_nothing_in_a_drift_is_before_the_injection_and_the_correction_is_after_the_start_of_the_operation(self):
        rows = moved(drift_pull(), "drift_detected", "2026-12-16T23:59:59.000Z")
        self.assertTrue(any("drift_detected" in p and "before drift_injected" in p for p in problems(rows, complete=True)))
        rows = moved(drift_pull(), "drift_corrected", "2026-12-17T10:00:00.500Z")
        self.assertTrue(any("drift_corrected" in p and "before apply_started" in p for p in problems(rows, complete=True)))
        rows = moved(drift_push(), "drift_corrected", "2026-12-17T10:03:00.000Z")
        self.assertTrue(any("drift_corrected" in p and "before manual_action" in p for p in problems(rows, complete=True)))
        rows = moved(drift_push(), "drift_corrected", "2026-12-17T10:04:50.000Z")
        self.assertTrue(any("drift_corrected" in p and "before apply_started" in p for p in problems(rows, complete=True)))

    def test_the_correction_is_not_ordered_with_the_end_of_the_operation(self):
        """The Deployment is corrected by the operation, and the sampler sees it while the operation runs: the operation reports that it has finished later (found by the first real runs, 013b)."""
        for ts in ("2026-12-17T10:00:03.500Z", "2026-12-17T10:00:09.000Z"):
            self.assertEqual(problems(moved(drift_pull(), "drift_corrected", ts), complete=True), [], ts)
        for ts in ("2026-12-17T10:05:05.000Z", "2026-12-17T10:05:02.000Z", "2026-12-17T10:05:20.000Z"):
            self.assertEqual(problems(moved(drift_push(), "drift_corrected", ts), complete=True), [], ts)

    def test_the_end_of_the_operation_is_still_ordered_with_everything_else_in_a_drift(self):
        rows = moved(drift_push(), "apply_finished", "2026-12-17T10:04:30.000Z", app="app1")
        self.assertTrue(any("apply_finished[app1]" in p and "before apply_started" in p for p in problems(rows, complete=True)))

    def test_the_apply_of_another_application_does_not_order_the_correction_of_this_one(self):
        rows = moved(drift_push(), "apply_finished", "2026-12-17T10:05:25.000Z", app="php-web-app")
        self.assertEqual(problems(rows, complete=True), [])

    def test_a_duplicate_of_a_new_event_is_refused(self):
        rows = drift_pull() + [dict(at(drift_pull(), "drift_detected"), ts="2026-12-17T10:00:02.500Z")]
        self.assertTrue(any("duplicate event drift_detected" in p for p in problems(rows)))

    def test_a_manual_action_says_what_the_person_does(self):
        for detail in (None, {}, {"action": ""}, {"action": 3}, {"command": "x"}):
            rows = first_deploy_pull()
            if detail is None:
                del at(rows, "manual_action")["detail"]
            else:
                at(rows, "manual_action")["detail"] = detail
            self.assertTrue(any("manual_action" in p and "detail" in p for p in problems(rows, complete=True)), detail)

    def test_a_drift_injection_names_its_kind_and_its_object_and_the_kind_is_the_scenarios(self):
        for detail in (None, {"kind": "scale"}, {"object": "deployment/app1"}, {"kind": "restart", "object": "deployment/app1"}, {"kind": "scale", "object": ""}):
            rows = drift_pull()
            if detail is None:
                del at(rows, "drift_injected")["detail"]
            else:
                at(rows, "drift_injected")["detail"] = detail
            self.assertTrue(any("drift_injected" in p and "detail" in p for p in problems(rows, complete=True)), detail)
        rows = drift_pull("scale")
        at(rows, "drift_injected")["detail"]["kind"] = "edit"
        self.assertTrue(any("kind" in p and "drift-scale" in p for p in problems(rows, complete=True)))

    def test_the_first_deploy_intervals_exist_for_the_events_that_exist(self):
        pull = {r["event"] for r in E.intervals(first_deploy_pull())}
        self.assertEqual(pull, {"manual_action->change_detected", "change_detected->apply_started", "apply_started->apply_finished", "apply_finished->all_ready", "manual_action->all_ready"})
        push = {r["event"] for r in E.intervals(first_deploy_push())}
        self.assertEqual(push, pull | {"manual_action->build_started", "build_started->image_pushed", "image_pushed->manifest_committed", "manifest_committed->change_detected"})
        total = {r["event"]: r for r in E.intervals(first_deploy_pull())}["manual_action->all_ready"]
        self.assertAlmostEqual(total["seconds"], 32.0, delta=1.0)

    def test_the_drift_intervals_exist_for_the_events_that_exist(self):
        pull = {r["event"]: r for r in E.intervals(drift_pull())}
        self.assertEqual(set(pull), {"drift_injected->drift_detected", "drift_detected->apply_started", "apply_started->apply_finished", "apply_started->drift_corrected", "apply_finished->drift_corrected",
                                     "drift_injected->drift_corrected"})
        self.assertAlmostEqual(pull["apply_started->drift_corrected"]["seconds"], 4.0, delta=1.0)
        self.assertAlmostEqual(pull["drift_injected->drift_detected"]["seconds"], 2.0, delta=1.0)
        self.assertAlmostEqual(pull["drift_injected->drift_corrected"]["seconds"], 7.0, delta=1.0)
        push = {r["event"]: r for r in E.intervals(drift_push())}
        self.assertEqual(set(push), {"drift_injected->manual_action", "manual_action->drift_corrected", "drift_injected->drift_corrected", "apply_started->apply_finished", "apply_started->drift_corrected",
                                     "apply_finished->drift_corrected"})
        self.assertAlmostEqual(push["apply_started->drift_corrected"]["seconds"], 20.0, delta=1.0)
        self.assertAlmostEqual(push["drift_injected->manual_action"]["seconds"], 240.0, delta=1.0)

    def test_the_intervals_of_a_delivery_are_the_nine_they_were(self):
        for scenario in ("incremental-change", "rollback"):
            names = [r["event"] for r in E.intervals(with_scenario(scenario, "push", good()))]
            self.assertEqual(len(names), 9, scenario)
            self.assertNotIn("manual_action->all_ready", names)

    def test_the_vocabulary_says_that_push_has_no_source_for_a_drift_detection(self):
        row = next(line for line in E.vocabulary_table().splitlines() if line.startswith("| `drift_detected`"))
        self.assertTrue(row.endswith("| none | `argocd-api` |"), row)
        row = next(line for line in E.vocabulary_table().splitlines() if line.startswith("| `manual_action`"))
        self.assertTrue(row.endswith("| `harness` | `harness` |"), row)

    def test_the_chain_table_lists_every_scenario_with_its_events_in_order(self):
        table = E.chains_table()
        for scenario in ("incremental-change", "rollback", "first-deploy", "drift-scale", "drift-edit", "drift-delete"):
            self.assertIn(f"`{scenario}`", table)
        for n in E.CHAIN + ["manual_action", "drift_injected", "drift_detected", "drift_corrected"]:
            self.assertIn(f"`{n}`", table)
        row = next(line for line in table.splitlines() if line.startswith("| `drift-scale`"))
        self.assertLess(row.index("`drift_injected`"), row.index("`drift_corrected`"))
        self.assertIn("`drift_detected` (optional)", row)

    def test_the_chain_table_names_the_pair_that_is_not_ordered(self):
        lines = E.chains_table().splitlines()
        self.assertTrue(lines[0].endswith("| Not ordered with each other |"), lines[0])
        for scenario in ("drift-scale", "drift-edit", "drift-delete"):
            row = next(line for line in lines if line.startswith(f"| `{scenario}`"))
            self.assertTrue(row.endswith("| `apply_finished` and `drift_corrected` |"), row)
        for scenario in ("incremental-change", "rollback", "first-deploy"):
            row = next(line for line in lines if line.startswith(f"| `{scenario}`"))
            self.assertTrue(row.endswith("| - |"), row)


class ChainCliTest(unittest.TestCase):
    def test_validate_and_intervals_use_the_scenario_of_the_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "e.jsonl")
            write(path, drift_pull())
            r = subprocess.run([sys.executable, EVENTS, "validate", path, "--complete"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = subprocess.run([sys.executable, EVENTS, "intervals", path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("drift_injected->drift_corrected", r.stdout)
            write(path, without(drift_pull(), "drift_corrected"))
            r = subprocess.run([sys.executable, EVENTS, "validate", path, "--complete"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)
            self.assertIn("drift_corrected is missing", r.stdout + r.stderr)

    def test_the_chains_subcommand_prints_the_table(self):
        r = subprocess.run([sys.executable, EVENTS, "chains"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), E.chains_table().strip())

    def test_emit_accepts_the_new_events_with_a_fitting_source(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "e.jsonl")
            details = {"manual_action": '{"action": "workflow_dispatch deploy-apps"}', "drift_injected": '{"kind": "scale", "object": "deployment/app1"}'}
            for event, source in (("manual_action", "harness"), ("drift_injected", "harness"), ("drift_detected", "argocd-api"), ("drift_corrected", "kubernetes-api")):
                r = subprocess.run([sys.executable, EVENTS, "emit", "--file", path, "--run-id", RUN, "--scenario", "drift-scale", "--treatment", "pull-polling", "--event", event, "--source", source, "--env", "dev",
                                    *(["--detail", details[event]] if event in details else [])], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(len(cat(path).splitlines()), 4)


FAULTS = ("bad-image", "invalid-manifest", "api-outage")
FAULT_EVENTS = ("fault_reported", "outage_started", "outage_ended")
UNSET = object()


def altered(rows, event, **detail):
    """A copy of the rows in which the detail of `event` is replaced (a key set to UNSET is removed)."""
    out = []
    for r in rows:
        r = dict(r, detail=dict(r.get("detail") or {}))
        if r["event"] == event:
            r["detail"].update(detail)
            for k in [k for k, v in r["detail"].items() if v is UNSET]:
                del r["detail"][k]
        out.append(r)
    return out


class FaultChainTest(unittest.TestCase):
    """Spec 013c: the events of the faults and the chains of the three scenarios."""

    def test_the_three_events_are_in_the_vocabulary(self):
        for n in FAULT_EVENTS:
            self.assertIn(n, E.VOCAB)
            self.assertEqual(len(E.VOCAB[n]), 2, n)
            self.assertIn(n, E.VOCABULARY)

    def test_the_fault_scenarios_have_chains_of_their_own(self):
        bad = dict(E.chain_of("bad-image"))
        self.assertTrue(bad["change_pushed"] and bad["change_detected"] and bad["apply_started"] and bad["apply_finished"] and bad["fault_reported"])
        self.assertFalse(bad["build_started"] or bad["image_pushed"] or bad["manifest_committed"])
        self.assertNotIn("ready", bad)
        self.assertNotIn("all_ready", bad)
        inv = dict(E.chain_of("invalid-manifest"))
        self.assertTrue(inv["change_pushed"] and inv["change_detected"] and inv["fault_reported"])
        self.assertFalse(inv["manual_action"] or inv["apply_started"] or inv["build_started"])
        for n in ("apply_finished", "ready", "all_ready"):
            self.assertNotIn(n, inv)
        out = dict(E.chain_of("api-outage"))
        for n in E.CHAIN + ["outage_started", "outage_ended"]:
            self.assertTrue(out[n], n)
        self.assertFalse(out["fault_reported"] or out["manual_action"])

    def test_the_order_of_the_outage_chain_puts_the_pause_after_the_detection_and_before_the_end_of_the_delivery(self):
        names = [n for n, _ in E.chain_of("api-outage")]
        self.assertLess(names.index("change_detected"), names.index("outage_started"))
        self.assertLess(names.index("outage_started"), names.index("outage_ended"))
        self.assertLess(names.index("outage_ended"), names.index("manual_action"))
        self.assertLess(names.index("outage_ended"), names.index("all_ready"))

    def test_the_chains_that_were_there_are_unchanged(self):
        self.assertEqual(E.chain_of("incremental-change"), [(n, True) for n in E.CHAIN])
        self.assertEqual(E.chain_of("rollback"), [(n, True) for n in E.CHAIN])
        self.assertEqual(E.chain_of("drift-scale")[0], ("drift_injected", True))
        self.assertEqual(E.chain_of("first-deploy")[0], ("manual_action", True))

    def test_a_bad_release_is_accepted_in_both_treatments(self):
        for rows in (bad_image_pull(), bad_image_push()):
            self.assertEqual(problems(rows, complete=True), [], rows[1]["treatment"])

    def test_a_bad_release_that_nothing_reported_is_a_valid_sequence_but_not_a_complete_one(self):
        for rows in (bad_image_pull(), bad_image_push()):
            rows = without(rows, "fault_reported")
            self.assertEqual(problems(rows), [])
            self.assertTrue(any("fault_reported is missing" in p for p in problems(rows, complete=True)))

    def test_a_bad_release_has_no_ready_and_no_manual_action_and_no_outage(self):
        for extra, detail in (("ready", {}), ("all_ready", {}), ("manual_action", {"action": "x"}), ("outage_started", {"seconds": 60, "container": "c"})):
            rows = bad_image_pull() + [ev(extra, "2026-12-17T10:04:30.000Z", "local", "kubernetes-api" if "ready" in extra else "harness", scenario="bad-image", treatment="pull-polling", env="dev", detail=detail)]
            self.assertTrue(any("not in the chain of the scenario" in p for p in problems(rows)), extra)

    def test_the_report_of_a_fault_is_after_the_delivery_it_reports(self):
        rows = moved(bad_image_pull(), "fault_reported", "2026-12-17T10:04:03.000Z")
        self.assertTrue(any("fault_reported" in p and "before apply_finished" in p for p in problems(rows, complete=True)))
        rows = moved(bad_image_push(), "fault_reported", "2026-12-17T10:03:10.000Z")
        self.assertTrue(any("fault_reported" in p and "before apply_started" in p for p in problems(rows, complete=True)))

    def test_an_invalid_manifest_is_accepted_in_both_treatments(self):
        for rows in (invalid_manifest_pull(), invalid_manifest_push()):
            self.assertEqual(problems(rows, complete=True), [], rows[1]["treatment"])

    def test_an_invalid_manifest_is_detected_and_reported_and_is_never_applied(self):
        for rows in (invalid_manifest_pull(), invalid_manifest_push()):
            for event in ("change_detected", "fault_reported"):
                self.assertTrue(any(f"{event} is missing" in p for p in problems(without(rows, event), complete=True)), event)
            self.assertEqual(problems(without(rows, "apply_started"), complete=True), [])
            extra = ev("apply_finished", "2026-12-17T10:02:10.000Z", "local", "argocd-api", scenario="invalid-manifest", treatment=rows[1]["treatment"], env="dev", app="app1")
            self.assertTrue(any("not in the chain of the scenario" in p for p in problems(rows + [extra])))

    def test_nothing_in_a_dispatch_after_an_invalid_manifest_is_before_the_action(self):
        rows = moved(invalid_manifest_push(), "build_started", "2026-12-17T10:00:30.000Z")
        self.assertTrue(any("build_started" in p and "before manual_action" in p for p in problems(rows, complete=True)))

    def test_a_paused_node_is_accepted_in_every_shape(self):
        for rows in (api_outage_pull(), api_outage_pull_after_the_apply(), api_outage_push(), api_outage_push_retried()):
            self.assertEqual(problems(rows, complete=True), [], rows[1]["treatment"])

    def test_the_pods_that_the_control_plane_made_just_before_its_pause_become_ready_during_it(self):
        """Only the control plane is paused: the kubelets of the worker nodes go on, so `ready` may be before `outage_ended` (it is the time of the kubelet's transition; the API server learns of it later)."""
        rows = api_outage_pull_after_the_apply()
        self.assertEqual(problems(rows, complete=True), [])
        self.assertLess(at(rows, "all_ready")["ts"], at(rows, "outage_ended")["ts"])
        for pair in (("outage_ended", "ready"), ("outage_ended", "all_ready")):
            self.assertIn(pair, E.NOT_ORDERED["api-outage"])
        self.assertTrue(any("all_ready" in p and "before outage_started" in p for p in problems(moved(rows, "outage_started", "2026-12-17T10:04:30.000Z"), complete=True)),
                        "an outage that began after the delivery finished tested nothing: still refused")

    def test_the_pause_is_after_the_detection_and_before_the_end_of_the_delivery(self):
        rows = moved(api_outage_pull(), "outage_started", "2026-12-17T10:03:50.000Z")
        self.assertTrue(any("outage_started" in p and "before change_detected" in p for p in problems(rows, complete=True)))
        rows = moved(api_outage_pull(), "outage_ended", "2026-12-17T10:04:00.500Z")
        self.assertTrue(any("outage_ended" in p and "before outage_started" in p for p in problems(rows, complete=True)))
        rows = moved(api_outage_pull(), "outage_started", "2026-12-17T10:06:00.000Z")
        self.assertTrue(any("all_ready" in p and "before outage_started" in p for p in problems(rows, complete=True)), "an outage after the delivery finished tested nothing")
        rows = moved(api_outage_pull(), "outage_ended", "2026-12-17T10:05:50.000Z")
        self.assertEqual(problems(rows, complete=True), [], "the workers carry on during the pause: the pods may be ready before it ends")

    def test_an_operation_that_the_pause_interrupted_may_end_after_its_pods_are_ready(self):
        """The pause began while the sync was still open, its manifests already applied: the pod became ready on its worker node, and ArgoCD could record the end of the operation only when the API
        server was back (seen in the final pass, spec 010: `ready` 55 s before `apply_finished`)."""
        rows = moved(moved(api_outage_pull_after_the_apply(), "outage_started", "2026-12-17T10:04:00.800Z"), "apply_finished", "2026-12-17T10:05:08.000Z", app="app1")
        self.assertEqual(problems(rows, complete=True), [])
        self.assertLess(at(rows, "all_ready")["ts"], at(rows, "apply_finished")["ts"])
        early = moved(moved(rows, "ready", "2026-12-17T10:03:50.000Z", app="app1"), "all_ready", "2026-12-17T10:03:50.000Z")
        self.assertTrue(any("ready[app1]" in p and "before apply_started" in p for p in problems(early, complete=True)), "a pod cannot be ready before the sync began")

    def test_only_a_pause_lets_the_pods_be_ready_before_the_end_of_the_apply(self):
        rows = moved(good(), "apply_finished", "2026-12-17T10:03:40.000Z", app="app1")
        self.assertTrue(any("ready[app1]" in p and "before apply_finished[app1]" in p for p in problems(rows, complete=True)))
        for scenario, pairs in E.NOT_ORDERED.items():
            self.assertEqual(("apply_finished", "ready") in pairs, scenario == "api-outage", scenario)

    def test_the_pause_is_not_ordered_with_the_apply_or_with_the_report_of_a_refused_apply(self):
        for ts in ("2026-12-17T10:03:30.000Z", "2026-12-17T10:04:15.000Z"):
            self.assertEqual(problems(moved(api_outage_push(), "apply_started", ts), complete=True), [], ts)
        for ts in ("2026-12-17T10:03:30.000Z", "2026-12-17T10:04:05.000Z", "2026-12-17T10:04:20.000Z"):
            self.assertEqual(problems(moved(api_outage_push(), "apply_finished", ts, app="app1"), complete=True), [], ts)
        for ts in ("2026-12-17T10:03:30.000Z", "2026-12-17T10:04:12.000Z"):
            self.assertEqual(problems(moved(api_outage_push_retried(), "fault_reported", ts), complete=True), [], ts)

    def test_a_person_acts_after_the_node_is_back(self):
        rows = moved(api_outage_push_retried(), "manual_action", "2026-12-17T10:04:00.000Z")
        self.assertTrue(any("manual_action" in p and "before outage_ended" in p for p in problems(rows, complete=True)))

    def test_a_person_acts_after_the_report_and_the_retry_is_after_the_action(self):
        rows = moved(api_outage_push_retried(), "manual_action", "2026-12-17T10:03:30.000Z")
        self.assertTrue(any("manual_action" in p and "before fault_reported" in p for p in problems(rows, complete=True)))
        rows = moved(api_outage_push_retried(), "ready", "2026-12-17T10:04:12.000Z", app="app1")
        self.assertTrue(any("ready[app1]" in p and "before manual_action" in p for p in problems(rows, complete=True)))

    def test_the_end_of_the_apply_is_still_ordered_with_what_the_pause_does_not_concern(self):
        rows = moved(api_outage_push(), "apply_finished", "2026-12-17T10:03:00.000Z", app="app1")
        self.assertTrue(any("apply_finished[app1]" in p and "before change_detected" in p for p in problems(rows, complete=True)))

    def test_a_duplicate_of_a_fault_event_is_refused(self):
        for rows, event in ((bad_image_pull(), "fault_reported"), (api_outage_pull(), "outage_started"), (api_outage_pull(), "outage_ended")):
            rows = rows + [dict(at(rows, event), ts="2026-12-17T10:05:30.000Z")]
            self.assertTrue(any(f"duplicate event {event}" in p for p in problems(rows)), event)

    def test_a_report_names_its_signal(self):
        for rows, good_signal in ((bad_image_pull(), "health-degraded"), (invalid_manifest_pull(), "sync-retried"), (invalid_manifest_pull(), "operation-failed"), (bad_image_push(), "step-failed")):
            self.assertEqual(problems(altered(rows, "fault_reported", signal=good_signal), complete=True), [], good_signal)
        for bad in (UNSET, "", 3, "red", "step failed"):
            self.assertTrue(any("fault_reported" in p and "signal" in p for p in problems(altered(bad_image_pull(), "fault_reported", signal=bad))), bad)
        rows = bad_image_push()
        del at(rows, "fault_reported")["detail"]
        self.assertTrue(any("fault_reported" in p and "signal" in p for p in problems(rows)))

    def test_a_pause_names_its_container_and_its_duration(self):
        for rows in (api_outage_pull(),):
            for bad in (UNSET, "", 3):
                self.assertTrue(any("outage_started" in p and "container" in p for p in problems(altered(rows, "outage_started", container=bad))), bad)
                self.assertTrue(any("outage_ended" in p and "container" in p for p in problems(altered(rows, "outage_ended", container=bad))), bad)
            for bad in (UNSET, 0, -5, "60", True):
                self.assertTrue(any("outage_started" in p and "seconds" in p for p in problems(altered(rows, "outage_started", seconds=bad))), bad)

    def test_the_fault_intervals_exist_for_the_events_that_exist(self):
        names = {r["event"] for r in E.intervals(bad_image_pull())}
        for n in ("change_detected->apply_started", "apply_started->apply_finished", "apply_finished->fault_reported", "change_detected->fault_reported", "apply_started->fault_reported", "change_pushed->fault_reported"):
            self.assertIn(n, names)
        self.assertNotIn("apply_finished->all_ready", names)
        names = {r["event"] for r in E.intervals(invalid_manifest_push())}
        for n in ("change_pushed->manual_action", "manual_action->change_detected", "change_detected->apply_started", "apply_started->fault_reported", "manual_action->fault_reported", "change_pushed->fault_reported"):
            self.assertIn(n, names)
        names = {r["event"] for r in E.intervals(invalid_manifest_pull())}
        self.assertIn("change_detected->fault_reported", names)
        self.assertNotIn("change_pushed->manual_action", names)

    def test_the_outage_intervals_exist_for_the_events_that_exist(self):
        names = {r["event"] for r in E.intervals(api_outage_pull())}
        for n in ("change_detected->outage_started", "outage_started->outage_ended", "outage_ended->all_ready", "change_pushed->all_ready", "apply_finished->all_ready"):
            self.assertIn(n, names)
        names = {r["event"] for r in E.intervals(api_outage_push_retried())}
        for n in ("outage_ended->manual_action", "manual_action->all_ready", "change_detected->fault_reported", "fault_reported->manual_action"):
            self.assertIn(n, names)

    def test_the_pause_lasts_what_was_asked_within_the_resolution_of_the_clock(self):
        row = next(r for r in E.intervals(api_outage_pull()) if r["event"] == "outage_started->outage_ended")
        self.assertAlmostEqual(row["seconds"], 60.5, delta=0.01)

    def test_the_intervals_of_a_delivery_and_of_the_drifts_are_what_they_were(self):
        self.assertEqual([r["event"] for r in E.intervals(good())], ["change_pushed->build_started", "build_started->image_pushed", "image_pushed->manifest_committed", "manifest_committed->change_detected",
                                                                     "change_detected->apply_started", "apply_started->apply_finished", "apply_finished->all_ready", "manifest_committed->all_ready", "change_pushed->all_ready"])
        names = {r["event"] for r in E.intervals(drift_pull())}
        self.assertIn("drift_injected->drift_corrected", names)

    def test_the_chain_table_lists_the_fault_scenarios_and_names_the_pairs_that_are_not_ordered(self):
        lines = E.chains_table().splitlines()
        for scenario in FAULTS:
            row = next(line for line in lines if line.startswith(f"| `{scenario}`"))
            self.assertIn("`fault_reported`", row)
        bad = next(line for line in lines if line.startswith("| `bad-image`"))
        self.assertNotIn("`all_ready`", bad)
        self.assertTrue(bad.endswith("| - |"), bad)
        out = next(line for line in lines if line.startswith("| `api-outage`"))
        self.assertLess(out.index("`change_detected`"), out.index("`outage_started`"))
        self.assertLess(out.index("`outage_started`"), out.index("`outage_ended`"))
        self.assertIn("`fault_reported` (optional)", out)
        self.assertIn("`manual_action` (optional)", out)
        for pair in ("`outage_started` and `apply_started`", "`outage_ended` and `apply_finished`", "`fault_reported` and `apply_finished`", "`manual_action` and `apply_started`", "`outage_ended` and `fault_reported`"):
            self.assertIn(pair, out)
        self.assertNotIn("`outage_started` and `outage_ended`", out)
        self.assertNotIn("`change_detected` and `outage_started`", out)

    def test_validate_and_intervals_use_the_scenario_of_the_file_for_the_faults(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "e.jsonl")
            for rows in (bad_image_push(), invalid_manifest_pull(), api_outage_push_retried()):
                write(path, rows)
                r = subprocess.run([sys.executable, EVENTS, "validate", path, "--complete"], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                r = subprocess.run([sys.executable, EVENTS, "intervals", path], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("->fault_reported" if rows[1]["scenario"] != "api-outage" else "outage_started->outage_ended", r.stdout)

    def test_emit_accepts_the_new_events_with_a_fitting_source(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "e.jsonl")
            cases = (("outage_started", "harness", '{"seconds": 60, "container": "dev-cluster-control-plane"}'), ("outage_ended", "harness", '{"seconds": 60, "container": "dev-cluster-control-plane"}'),
                     ("fault_reported", "github-api", '{"signal": "step-failed", "job": "Apply to dev", "step": "Apply the dev overlays"}'), ("fault_reported", "argocd-api", '{"signal": "operation-failed"}'))
            for event, source, detail in cases:
                if os.path.exists(path):
                    os.remove(path)
                r = subprocess.run([sys.executable, EVENTS, "emit", "--file", path, "--run-id", RUN, "--scenario", "api-outage", "--treatment", "pull-polling", "--event", event, "--source", source,
                                    "--detail", detail], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(len(cat(path).splitlines()), 1)
            r = subprocess.run([sys.executable, EVENTS, "emit", "--file", path, "--run-id", RUN, "--scenario", "api-outage", "--treatment", "pull-polling", "--event", "outage_started", "--source",
                                "harness", "--detail", '{"container": "c"}'], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_the_vocabulary_table_names_the_new_events_and_where_each_comes_from(self):
        table = E.vocabulary_table()
        for n in FAULT_EVENTS:
            self.assertIn(f"`{n}`", table)
        row = next(line for line in table.splitlines() if line.startswith("| `fault_reported`"))
        self.assertIn("`github-api`", row)
        self.assertIn("`argocd-api`", row)
        row = next(line for line in table.splitlines() if line.startswith("| `outage_started`"))
        self.assertTrue(row.endswith("| `harness` | `harness` |"), row)



def first_deploy_of(n, treatment):
    """A first deploy of `n` applications (spec 013d): the first deploy of the three real ones with the per-application events of `n` names."""
    names = list(APPS) + [f"synth-{i:02d}" for i in range(1, n - len(APPS) + 1)] if n >= len(APPS) else list(APPS[:n])
    base = first_deploy_pull() if treatment == "pull-polling" else first_deploy_push()
    rows = [r for r in base if r["event"] not in ("apply_finished", "ready", "all_ready")]
    pull = treatment == "pull-polling"
    rows += [ev("apply_finished", f"2026-12-17T10:01:{10 + i:02d}.000Z", "local" if pull else "github", "argocd-api" if pull else "github-log", env="dev", app=a) for i, a in enumerate(names)]
    rows += [ev("ready", f"2026-12-17T10:01:{30 + i:02d}.000Z", "local", "kubernetes-api", env="dev", app=a) for i, a in enumerate(names)]
    rows.append(ev("all_ready", f"2026-12-17T10:01:{30 + len(names) - 1:02d}.000Z", "local", "kubernetes-api", env="dev"))
    return rows, names


class ScaleChainTest(unittest.TestCase):
    """The scale scenarios of spec 013d are first deploys of 3, 5 and 10 applications: they have the chain and the pairs of `first-deploy` under their own names (the raw data name the scenario that was run)."""

    SCALES = (3, 5, 10)

    def test_the_scale_scenarios_have_the_chain_and_the_pairs_of_the_first_deploy(self):
        for n in self.SCALES:
            name = f"scale-{n}"
            self.assertEqual(E.chain_of(name), E.chain_of("first-deploy"), name)
            self.assertEqual(E.SCENARIO_PAIRS[name], E.SCENARIO_PAIRS["first-deploy"], name)
            self.assertEqual(E.NOT_ORDERED.get(name, set()), E.NOT_ORDERED.get("first-deploy", set()), name)

    def test_a_scale_that_the_matrix_does_not_name_has_no_chain_of_its_own(self):
        self.assertEqual(E.chain_of("scale-4"), [(n, True) for n in E.CHAIN])
        self.assertNotIn("scale-4", E.SCENARIO_PAIRS)

    def test_a_first_deploy_of_n_applications_is_valid_and_complete_under_the_name_of_its_scale(self):
        for n in self.SCALES:
            for treatment in ("pull-polling", "push"):
                rows, names = first_deploy_of(n, treatment)
                self.assertEqual(len(names), n)
                self.assertEqual(problems(with_scenario(f"scale-{n}", treatment, rows), complete=True), [], (n, treatment))

    def test_the_scale_names_refuse_what_a_first_deploy_refuses(self):
        rows, _ = first_deploy_of(5, "pull-polling")
        rows = with_scenario("scale-5", "pull-polling", rows)
        extra = ev("change_pushed", "2026-12-17T09:59:00.000Z", "local", "harness", scenario="scale-5", treatment="pull-polling")
        self.assertTrue(any("change_pushed" in p and "not in the chain of the scenario" in p for p in problems([extra] + rows)), "a first deploy has no commit that is pushed")
        without_end = [r for r in rows if r["event"] != "all_ready"]
        self.assertTrue(problems(without_end, complete=True))
        without_action = [r for r in rows if r["event"] != "manual_action"]
        self.assertTrue(problems(without_action, complete=True))

    def test_the_chain_table_lists_the_scale_scenarios_like_the_first_deploy(self):
        lines = E.chains_table().splitlines()
        first = next(line for line in lines if line.startswith("| `first-deploy`")).split(" | ", 1)[1]
        for n in self.SCALES:
            row = next(line for line in lines if line.startswith(f"| `scale-{n}`"))
            self.assertEqual(row.split(" | ", 1)[1], first, n)

    def test_the_intervals_of_a_scale_are_those_of_the_first_deploy(self):
        rows, _ = first_deploy_of(10, "pull-polling")
        d = tempfile.mkdtemp()
        try:
            a, b = os.path.join(d, "a.jsonl"), os.path.join(d, "b.jsonl")
            write(a, with_scenario("scale-10", "pull-polling", rows))
            write(b, with_scenario("first-deploy", "pull-polling", rows))
            ra = subprocess.run([sys.executable, EVENTS, "intervals", a], capture_output=True, text=True)
            rb = subprocess.run([sys.executable, EVENTS, "intervals", b], capture_output=True, text=True)
            self.assertEqual((ra.returncode, rb.returncode), (0, 0), ra.stderr + rb.stderr)
            self.assertEqual(ra.stdout, rb.stdout)
            self.assertIn("manual_action->all_ready", ra.stdout)
        finally:
            shutil.rmtree(d)


def promotion_push():
    """A promotion in push (spec 013e): a person dispatches promote-apps.yaml; ONE job starts on the runner (change_detected), commits the tags to main (the PUSHED line), applies the target overlays
    (the TARGET line, the APPLIED lines) and waits for the rollouts. Only the promoted application is applied and ready in the events: the others did not change."""
    rows = [OFFSET, ev("manual_action", "2026-12-17T10:00:00.000Z", "local", "harness", env="qa", detail={"action": "workflow_dispatch promote-apps"}),
            ev("change_detected", "2026-12-17T10:00:09.000Z", "github", "github-api", env="qa"),
            ev("manifest_committed", "2026-12-17T10:00:30.500Z", "github", "github-log", env="qa"),
            ev("apply_started", "2026-12-17T10:00:36.250Z", "github", "github-log", env="qa"),
            ev("apply_finished", "2026-12-17T10:00:41.000Z", "github", "github-log", env="qa", app="app2"),
            ev("ready", "2026-12-17T10:00:50.000Z", "local", "kubernetes-api", env="qa", app="app2"),
            ev("all_ready", "2026-12-17T10:00:50.000Z", "local", "kubernetes-api", env="qa")]
    return with_scenario("promotion", "push", rows)


def promotion_pull():
    """A promotion in pull: a person dispatches promote.yaml and merges the pull request it opens (the merge, GitHub's clock); ArgoCD, which follows the base branch, notices the merge commit,
    syncs the Application of qa, and the pods become Ready (every other clock is the host's)."""
    rows = [OFFSET, ev("manual_action", "2026-12-17T10:00:00.000Z", "local", "harness", env="qa", detail={"action": "workflow_dispatch promote.yaml"}),
            ev("manifest_committed", "2026-12-17T10:00:38.000Z", "github", "github-api", env="qa"),
            ev("change_detected", "2026-12-17T10:00:52.000Z", "local", "argocd-api", env="qa"),
            ev("apply_started", "2026-12-17T10:00:54.000Z", "local", "argocd-api", env="qa"),
            ev("apply_finished", "2026-12-17T10:00:58.000Z", "local", "argocd-api", env="qa", app="app2"),
            ev("ready", "2026-12-17T10:01:08.000Z", "local", "kubernetes-api", env="qa", app="app2"),
            ev("all_ready", "2026-12-17T10:01:08.000Z", "local", "kubernetes-api", env="qa")]
    return with_scenario("promotion", "pull-polling", rows)


def swapped(rows, first, second):
    """The rows with the times of two events exchanged (what a wrong order looks like)."""
    out = [dict(r) for r in rows]
    a = next(r for r in out if r["event"] == first)
    b = next(r for r in out if r["event"] == second)
    a["ts"], b["ts"] = b["ts"], a["ts"]
    a["clock"], b["clock"] = b["clock"], a["clock"]
    a["source"], b["source"] = b["source"], a["source"]
    return out


class PromotionChainTest(unittest.TestCase):
    """The scenario `promotion` of spec 013e (dev to qa): the chain of `first-deploy`; in push the one job starts (change_detected) BEFORE it commits the tags (manifest_committed), in pull the
    merge comes BEFORE ArgoCD notices it, so the pair is not ordered in push and is ordered in pull."""

    def test_it_has_the_chain_and_the_pairs_of_the_first_deploy_and_two_more(self):
        self.assertEqual(E.chain_of("promotion"), E.chain_of("first-deploy"))
        pairs = E.SCENARIO_PAIRS["promotion"]
        self.assertEqual(pairs, E.SCENARIO_PAIRS["first-deploy"] + [("manual_action", "manifest_committed"), ("manifest_committed", "apply_started")])

    def test_the_pair_is_not_ordered_in_push_only(self):
        self.assertEqual(E.NOT_ORDERED_IN_PUSH, {"promotion": {("manifest_committed", "change_detected")}})
        self.assertNotIn(("manifest_committed", "change_detected"), E.NOT_ORDERED.get("promotion", set()))
        self.assertNotIn("first-deploy", E.NOT_ORDERED_IN_PUSH)

    def test_a_promotion_of_each_treatment_is_valid_and_complete(self):
        for rows in (promotion_push(), promotion_pull()):
            self.assertEqual(problems(rows, complete=True), [], rows[0]["treatment"])

    def test_the_pull_order_is_ordered(self):
        rows = swapped(promotion_pull(), "manifest_committed", "change_detected")
        self.assertTrue(any("change_detected" in p and "is before manifest_committed" in p for p in problems(rows)), problems(rows))

    def test_the_push_order_is_not_a_first_deploy(self):
        rows = with_scenario("first-deploy", "push", promotion_push())
        self.assertTrue(any("change_detected" in p and "is before manifest_committed" in p for p in problems(rows)), problems(rows))

    def test_a_promotion_in_push_keeps_every_other_pair_ordered(self):
        for first, second in (("change_detected", "apply_started"), ("manifest_committed", "apply_started"), ("apply_started", "apply_finished"), ("apply_finished", "ready")):
            rows = swapped(promotion_push(), first, second)
            self.assertTrue(problems(rows), (first, second))

    def test_all_ready_before_apply_finished_is_refused(self):
        for rows in (promotion_push(), promotion_pull()):
            rows = [dict(r) for r in rows]
            for r in rows:
                if r["event"] == "all_ready":
                    r["ts"] = "2026-12-17T10:00:20.000Z"
            self.assertTrue(problems(rows), rows[0]["treatment"])

    def test_it_refuses_what_a_first_deploy_refuses(self):
        for rows in (promotion_push(), promotion_pull()):
            extra = ev("change_pushed", "2026-12-17T09:59:00.000Z", "local", "harness", scenario="promotion", treatment=rows[0]["treatment"])
            self.assertTrue(any(p.startswith("the event change_pushed is not in the chain of the scenario promotion") for p in problems([extra] + rows)), rows[0]["treatment"])
            self.assertTrue(problems([r for r in rows if r["event"] != "manual_action"], complete=True))
            self.assertTrue(problems([r for r in rows if r["event"] != "all_ready"], complete=True))

    def test_a_scenario_of_another_name_has_no_such_exemption(self):
        rows = with_scenario("promotion-x", "push", [r for r in promotion_push() if r["event"] != "manual_action"])
        self.assertNotIn("promotion-x", E.NOT_ORDERED_IN_PUSH)
        self.assertTrue(any("is before" in p for p in problems(rows)), problems(rows))

    def test_the_chain_table_has_the_row_and_names_the_pair_that_is_not_ordered_in_push(self):
        lines = E.chains_table().splitlines()
        first = next(line for line in lines if line.startswith("| `first-deploy`")).split(" | ")
        row = next(line for line in lines if line.startswith("| `promotion`")).split(" | ")
        self.assertEqual(row[1], first[1])
        self.assertIn("`manifest_committed` and `change_detected` (push only)", row[2])
        self.assertEqual(first[2].strip(" |"), "-")

    def test_the_intervals_of_a_promotion_leave_out_the_pair_that_is_not_ordered(self):
        d = tempfile.mkdtemp()
        try:
            got = {}
            for name, rows in (("push", promotion_push()), ("pull", promotion_pull())):
                f = os.path.join(d, name + ".jsonl")
                write(f, rows)
                r = subprocess.run([sys.executable, EVENTS, "intervals", f], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
                got[name] = r.stdout
            for name in ("push", "pull"):
                for pair in ("manual_action->manifest_committed", "manifest_committed->apply_started", "apply_started->apply_finished", "manual_action->all_ready"):
                    self.assertIn(pair, got[name], name)
            self.assertNotIn("manifest_committed->change_detected", got["push"])
            self.assertIn("manifest_committed->change_detected", got["pull"])
        finally:
            shutil.rmtree(d)


class EmitTest(unittest.TestCase):
    def test_emit_appends_one_valid_line_and_keeps_what_is_there(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "e.jsonl")
            for ts in ("2026-12-17T10:00:00.123Z", None):
                r = subprocess.run([sys.executable, EVENTS, "emit", "--file", p, "--run-id", RUN, "--scenario", "incremental-change", "--treatment", "push", "--event", "change_pushed", "--source", "harness", "--env", "dev"]
                                   + (["--ts", ts] if ts else []), capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            lines = cat(p).splitlines()
            self.assertEqual(len(lines), 2)
            first = json.loads(lines[0])
            self.assertEqual(first["ts"], "2026-12-17T10:00:00.123Z")
            self.assertEqual(first["clock"], "local")
            self.assertRegex(json.loads(lines[1])["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
        finally:
            shutil.rmtree(d)

    def test_emit_refuses_an_invalid_event_and_writes_nothing(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "e.jsonl")
            r = subprocess.run([sys.executable, EVENTS, "emit", "--file", p, "--run-id", RUN, "--scenario", "incremental-change", "--treatment", "push", "--event", "nonsense", "--source", "harness"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
            self.assertFalse(os.path.exists(p))
        finally:
            shutil.rmtree(d)

    def test_the_timestamp_has_exactly_milliseconds(self):
        self.assertEqual(E.fmt_ts(datetime.datetime(2026, 12, 17, 10, 0, 0, 123999, tzinfo=datetime.timezone.utc)), "2026-12-17T10:00:00.123Z")
        self.assertEqual(E.fmt_ts(datetime.datetime(2026, 12, 17, 10, 0, 0, 0, tzinfo=datetime.timezone.utc)), "2026-12-17T10:00:00.000Z")

    def test_the_vocabulary_table_names_every_event(self):
        table = E.vocabulary_table()
        for name in E.CHAIN + ["clock_offset"]:
            self.assertIn(f"`{name}`", table)


class IntervalsCliTest(unittest.TestCase):
    def test_the_csv_has_one_row_per_standard_interval(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "e.jsonl")
            write(p, good())
            r = subprocess.run([sys.executable, EVENTS, "intervals", p], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = r.stdout.splitlines()
            self.assertEqual(lines[0], "interval,seconds,plus_minus_seconds")
            self.assertEqual(len(lines) - 1, 9)
            self.assertTrue(lines[-1].startswith("change_pushed->all_ready,207.5,0.5005"))
        finally:
            shutil.rmtree(d)


def fake_bin(d, name, text):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(text)
    os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)


def pod(name, image, ready_at, ready=True, terminating=False, phase="Running"):
    p = {"metadata": {"name": name, "labels": {"app": "app1"}}, "spec": {"containers": [{"name": "c", "image": image}]},
         "status": {"phase": phase, "conditions": [{"type": "Ready", "status": "True" if ready else "False", "lastTransitionTime": ready_at}],
                    "containerStatuses": [{"image": image, "imageID": "x@sha256:" + "a" * 64, "ready": ready}]}}
    if terminating:
        p["metadata"]["deletionTimestamp"] = "2026-12-17T10:03:00Z"
    return p


def deployment(name, replicas=2, ready=2, updated=2, gen=3, observed=3, available=None):
    return {"metadata": {"name": name, "generation": gen}, "spec": {"replicas": replicas},
            "status": {"observedGeneration": observed, "replicas": replicas, "updatedReplicas": updated, "readyReplicas": ready, "availableReplicas": ready if available is None else available}}


NEW = "ghcr.io/triplom/app1:sha-1234567"


class ClusterTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_bin(self.d, "kubectl", FAKE_KUBECTL)
        self.config({"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://127.0.0.1:41234"}}]})
        self.put("deployments-app1-dev.json", {"items": [deployment("app1")]})
        self.put("pods-app1-dev.json", {"items": [pod("a", NEW, "2026-12-17T10:03:25Z"), pod("b", NEW, "2026-12-17T10:03:27Z")]})
        self.kube = os.path.join(self.d, "kubeconfig")
        touch(self.kube)

    def tearDown(self):
        shutil.rmtree(self.d)

    def put(self, name, obj):
        dump(os.path.join(self.d, name), obj)

    def config(self, obj):
        self.put("config.json", obj)

    def run_cluster(self, *extra, apps=("app1",)):
        env = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_KUBECTL_DIR=self.d)
        args = [sys.executable, EVENTS, "cluster", "--kubeconfig", self.kube, "--env", "dev", "--file", os.path.join(self.d, "e.jsonl"), "--run-id", RUN, "--scenario", "incremental-change", "--treatment", "push"]
        for a in apps:
            args += ["--app", a]
        return subprocess.run(args + list(extra), capture_output=True, text=True, env=env)

    def events(self):
        p = os.path.join(self.d, "e.jsonl")
        return [json.loads(line) for line in cat(p).splitlines()] if os.path.exists(p) else []

    def test_ready_is_the_latest_ready_transition_of_the_pods_and_all_ready_follows(self):
        r = self.run_cluster("--expect-image", NEW)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = self.events()
        self.assertEqual([e["event"] for e in rows], ["ready", "all_ready"])
        self.assertEqual(rows[0]["ts"], "2026-12-17T10:03:27.000Z")
        self.assertEqual(rows[0]["app"], "app1")
        self.assertEqual((rows[0]["clock"], rows[0]["source"]), ("local", "kubernetes-api"))
        self.assertEqual(rows[1]["ts"], "2026-12-17T10:03:27.000Z")

    def test_two_applications_and_all_ready_is_the_later_one(self):
        self.put("deployments-app2-dev.json", {"items": [deployment("app2", replicas=1, ready=1, updated=1)]})
        self.put("pods-app2-dev.json", {"items": [pod("c", "ghcr.io/triplom/app2:sha-7654321", "2026-12-17T10:03:40Z")]})
        r = self.run_cluster(apps=("app1", "app2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = self.events()
        self.assertEqual([e["event"] for e in rows], ["ready", "ready", "all_ready"])
        self.assertEqual(rows[2]["ts"], "2026-12-17T10:03:40.000Z")

    def test_a_kubeconfig_that_is_not_loopback_is_refused_before_any_read_of_the_cluster(self):
        self.config({"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://10.0.0.5:6443"}}]})
        r = self.run_cluster()
        self.assertEqual(r.returncode, 2)
        self.assertIn("loopback", r.stderr)
        self.assertNotIn("get pods", cat(os.path.join(self.d, "calls.log")))

    def test_a_kubeconfig_of_another_cluster_is_refused(self):
        self.config({"clusters": [{"name": "kind-qa-cluster", "cluster": {"server": "https://127.0.0.1:41234"}}]})
        r = self.run_cluster()
        self.assertEqual(r.returncode, 2)
        self.assertIn("kind-dev-cluster", r.stderr)

    def test_a_missing_kubeconfig_is_refused(self):
        os.remove(self.kube)
        self.assertEqual(self.run_cluster().returncode, 2)

    def test_a_rollout_that_is_not_complete_is_refused_and_nothing_is_written(self):
        for dep in (deployment("app1", ready=1), deployment("app1", updated=1), deployment("app1", observed=2), deployment("app1", available=1), deployment("app1", replicas=0, ready=0, updated=0)):
            self.put("deployments-app1-dev.json", {"items": [dep]})
            r = self.run_cluster()
            self.assertEqual(r.returncode, 1, str(dep))
            self.assertEqual(self.events(), [])

    def test_a_pod_that_is_not_ready_refuses(self):
        self.put("pods-app1-dev.json", {"items": [pod("a", NEW, "2026-12-17T10:03:25Z"), pod("b", NEW, "2026-12-17T10:03:27Z", ready=False)]})
        self.assertEqual(self.run_cluster().returncode, 1)

    def test_a_terminating_pod_is_ignored(self):
        self.put("pods-app1-dev.json", {"items": [pod("a", NEW, "2026-12-17T10:03:25Z"), pod("b", NEW, "2026-12-17T10:03:27Z"), pod("old", "ghcr.io/triplom/app1:sha-0000000", "2026-12-17T10:09:00Z", terminating=True)]})
        r = self.run_cluster("--expect-image", NEW)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.events()[0]["ts"], "2026-12-17T10:03:27.000Z")

    def test_pods_that_run_another_image_are_refused(self):
        r = self.run_cluster("--expect-image", "ghcr.io/triplom/app1:sha-abcdef0")
        self.assertEqual(r.returncode, 1)
        self.assertIn("sha-abcdef0", r.stderr)
        self.assertEqual(self.events(), [])

    def test_an_application_without_a_deployment_is_refused(self):
        r = self.run_cluster(apps=("app1", "nope"))
        self.assertNotEqual(r.returncode, 0)

    def test_every_kubectl_call_names_the_kubeconfig(self):
        self.run_cluster()
        calls = cat(os.path.join(self.d, "calls.log")).splitlines()
        self.assertTrue(calls)
        for c in calls:
            self.assertIn(f"--kubeconfig {self.kube}", c)


def report(path, module=None):
    suite = unittest.defaultTestLoader.loadTestsFromModule(module or sys.modules[__name__])
    rows = []
    for group in suite:
        for t in group:
            rows.append(t.id().split(".", 1)[1])
    with open(path, "w") as f:
        f.write("class\tcase\n")
        for r in rows:
            c, n = r.split(".", 1)
            f.write(f"{c}\t{n[5:] if n.startswith('test_') else n}\n")


DEFECTS = [
    ("the scale scenarios have no chain of their own", "events.py", 'SCENARIO_CHAINS.update({f"scale-{n}": SCENARIO_CHAINS["first-deploy"] for n in SCALES})', "pass"),
    ("the scale scenarios have the chain of a delivery", "events.py", 'SCENARIO_CHAINS.update({f"scale-{n}": SCENARIO_CHAINS["first-deploy"] for n in SCALES})', 'SCENARIO_CHAINS.update({f"scale-{n}": [(c, True) for c in CHAIN] for n in SCALES})'),
    ("the scale scenarios have no pairs of their own", "events.py", 'SCENARIO_PAIRS.update({f"scale-{n}": FIRST_DEPLOY_PAIRS for n in SCALES})', "pass"),
    ("the scale of ten applications is not a scenario", "events.py", "SCALES = (3, 5, 10)", "SCALES = (3, 5)"),
    ("promotion has no chain of its own", "events.py", 'SCENARIO_CHAINS["promotion"] = SCENARIO_CHAINS["first-deploy"]', "pass"),
    ("promotion has the chain of a delivery", "events.py", 'SCENARIO_CHAINS["promotion"] = SCENARIO_CHAINS["first-deploy"]', 'SCENARIO_CHAINS["promotion"] = [(c, True) for c in CHAIN]'),
    ("promotion has no pairs of its own", "events.py", 'SCENARIO_PAIRS["promotion"] = FIRST_DEPLOY_PAIRS + [("manual_action", "manifest_committed"), ("manifest_committed", "apply_started")]', "pass"),
    ("promotion has no interval from the request to the commit", "events.py", '+ [("manual_action", "manifest_committed"), ("manifest_committed", "apply_started")]', '+ [("manifest_committed", "apply_started")]'),
    ("the pair of a promotion is ordered in push", "events.py", 'NOT_ORDERED_IN_PUSH = {"promotion": {("manifest_committed", "change_detected")}}', "NOT_ORDERED_IN_PUSH = {}"),
    ("another pair of a promotion is not ordered in push", "events.py", 'NOT_ORDERED_IN_PUSH = {"promotion": {("manifest_committed", "change_detected")}}', 'NOT_ORDERED_IN_PUSH = {"promotion": {("change_detected", "apply_started")}}'),
    ("the pair of a promotion is not ordered in pull either", "events.py", '    if treatment == "push":\n        pairs |= NOT_ORDERED_IN_PUSH', '    if True:\n        pairs |= NOT_ORDERED_IN_PUSH'),
    ("the pair of every scenario is not ordered in push", "events.py", "pairs |= NOT_ORDERED_IN_PUSH.get(scenario, set())", 'pairs |= NOT_ORDERED_IN_PUSH["promotion"]'),
    ("the validator does not know the pair of push", "events.py", 'if (a_name, b_name) in not_ordered_pairs(rows[0]["scenario"], rows[0]["treatment"]):', 'if (a_name, b_name) in NOT_ORDERED.get(rows[0]["scenario"], ()):'),
    ("the intervals of push keep the pair that is not ordered", "events.py", 'if rows and rows[0]["treatment"] == "push" and (a_name, b_name) in NOT_ORDERED_IN_PUSH', 'if False and (a_name, b_name) in NOT_ORDERED_IN_PUSH'),
    ("the chain table does not say that the pair is for push only", "events.py", '" (push only)"', '""'),
    ("the validator does not check the order", "events.py", 'if round(b_hi, 6) <= round(a_lo, 6):', "if False:"),
    ("the validator accepts an unknown event", "events.py", 'if e["event"] not in VOCABULARY:', "if False:"),
    ("the clock may be any clock for a source", "events.py", 'elif e["clock"] != SOURCES[e["source"]][0]:', "elif False:"),
    ("the GitHub clock is used without an offset", "events.py", 'if off is None and any(r["clock"] == "github" for r in rows):', "if False:"),
    ("the offset is not applied to the GitHub clock", "events.py", 'if e["clock"] == "github" and other_clock != "github":', "if False:"),
    ("a file may mix runs, scenarios and treatments", "events.py", "if len({r[k] for r in rows}) > 1:", "if False:"),
    ("a chain event may be there twice", "events.py", 'if r["event"] in names and key in seen:', "if False:"),
    ("all_ready may be anything", "events.py", 'if readies and alls and alls[0]["ts"] !=', 'if False and alls[0]["ts"] !='),
    ("an application is compared with the apply of another", "events.py", 'if "app" in a and "app" in b and a["app"] != b["app"]:', "if False:"),
    ("the offset is the widest window, not the intersection", "events.py", "lo = max(d - t1 for _, t1, d in samples)", "lo = min(d - t1 for _, t1, d in samples)"),
    ("an empty intersection is returned as a number", "events.py", "if lo > hi:", "if False:"),
    ("an offset with its bounds the wrong way round is accepted", "events.py", 'or d["lo_ms"] > d["hi_ms"]:', "or False:"),
    ("a detail may be anything", "events.py", 'if "detail" in e and not isinstance(e["detail"], dict):', "if False:"),
    ("emit rewrites the file", "events.py", "os.O_WRONLY | os.O_APPEND | os.O_CREAT", "os.O_WRONLY | os.O_TRUNC | os.O_CREAT"),
    ("the timestamp loses its milliseconds", "events.py", 'f"{dt.microsecond // 1000:03d}Z"', '"000Z"'),
    ("the cluster may be on the network", "events.py", r'if not re.match(r"^https://(127\.0\.0\.1|localhost|\[::1\]):", c["cluster"]["server"]):', "if False:"),
    ("the cluster may be another environment's", "events.py", 'if c["name"] != f"kind-{env}-cluster":', "if False:"),
    ("a rollout that is not complete is accepted", "events.py", "if not (n > 0 and", "if False and not (n > 0 and"),
    ("a pod that is not Ready is accepted", "events.py", 'if p["status"].get("phase") != "Running" or not cond or cond["status"] != "True":', "if False:"),
    ("ready is the earliest transition", "events.py", "t = max(from_github_ts(x) for x in times)", "t = min(from_github_ts(x) for x in times)"),
    ("a terminating pod counts", "events.py", 'if not p["metadata"].get("deletionTimestamp") and p[', "if p["),
    ("the expected image is not checked", "events.py", "if same and set(same) != {ref}:", "if False:"),
    ("every scenario has the chain of a delivery", "events.py", "return SCENARIO_CHAINS.get(scenario) or [(n, True) for n in CHAIN]", "return [(n, True) for n in CHAIN]"),
    ("an event outside the chain of the scenario is accepted", "events.py", 'if r["event"] not in META and r["event"] not in names:', "if False:"),
    ("a required event of the chain may be missing", "events.py", "if required and n not in present:", "if False:"),
    ("an optional event of the chain is required", "events.py", "if required and n not in present:", "if n not in present:"),
    ("the rules of ready and all_ready apply to a chain that has none", "events.py", 'if "ready" in names:', "if True:"),
    ("the intervals of every scenario are those of a delivery", "events.py", 'pairs = SCENARIO_PAIRS.get(rows[0]["scenario"], DELIVERY_PAIRS) if rows else DELIVERY_PAIRS', "pairs = DELIVERY_PAIRS"),
    ("a manual action may be anonymous", "events.py", "if not isinstance(action, str) or not action:", "if False:"),
    ("a drift injection may have any kind or no object", "events.py", 'if d.get("kind") not in DRIFT_KINDS or not isinstance(d.get("object"), str) or not d["object"]:', "if False:"),
    ("the kind of a drift may differ from the scenario's", "events.py", 'r["scenario"].startswith("drift-") and r["detail"]["kind"] != r["scenario"][len("drift-"):]:', "False:"),
    ("the chain table does not mark an optional event", "events.py", '("" if required else " (optional)")', '""'),
    ("a source is invented for the push drift detection", "events.py", 'if srcs[n] else "none"', 'if True else "none"'),
    ("the correction is ordered with the end of the operation again", "events.py", "            if (a_name, b_name) in not_ordered_pairs(rows[0][\"scenario\"], rows[0][\"treatment\"]):\n                continue\n", ""),
    ("every pair of a drift is unordered", "events.py", "NOT_ORDERED = {s: {(\"apply_finished\", \"drift_corrected\")} for s in", "NOT_ORDERED = {s: {(a, b) for a in VOCABULARY for b in VOCABULARY} for s in"),
    ("the correction may be before the start of the operation", "events.py", "NOT_ORDERED = {s: {(\"apply_finished\", \"drift_corrected\")} for s in", "NOT_ORDERED = {s: {(\"apply_finished\", \"drift_corrected\"), (\"apply_started\", \"drift_corrected\")} for s in"),
    ("the time from the start of the operation to the correction is not tabulated", "events.py", '("apply_started", "drift_corrected"), ("apply_finished", "drift_corrected")', '("apply_finished", "drift_corrected")'),
    ("the chain table does not name the pair that is not ordered", "events.py", 'return "; ".join(f"`{a}` and `{b}`{note}" for a, b, note in pairs) or "-"', 'return "-"'),
    ("the pair that is not ordered is named for every scenario", "events.py", 'pairs = [(a, b, "") for a, b in sorted(NOT_ORDERED.get(scenario, ()))]', 'pairs = [(a, b, "") for a, b in sorted(NOT_ORDERED["drift-scale"])]'),
    ('the bad-image chain does not require the report', "events.py", '("apply_finished", True),\n             ("fault_reported", True)]', '("apply_finished", True),\n             ("fault_reported", False)]'),
    ('the bad-image chain allows a pod that became ready', "events.py", '("apply_finished", True),\n             ("fault_reported", True)]', '("apply_finished", True),\n             ("ready", False), ("fault_reported", True)]'),
    ('the report may come before the end of the apply', "events.py", '("apply_finished", True),\n             ("fault_reported", True)]', '("fault_reported", True),\n             ("apply_finished", True)]'),
    ('a refused manifest may be applied', "events.py", '("apply_started", False), ("fault_reported", True)]', '("apply_started", False), ("apply_finished", False), ("fault_reported", True)]'),
    ('a refused manifest must have started its apply', "events.py", '("apply_started", False), ("fault_reported", True)]', '("apply_started", True), ("fault_reported", True)]'),
    ('the outage chain requires a report', "events.py", '("fault_reported", False), ("manual_action", False)] + [(n, True) for n in CHAIN[5:]]', '("fault_reported", True), ("manual_action", False)] + [(n, True) for n in CHAIN[5:]]'),
    ('the pause is optional in the outage chain', "events.py", '[("outage_started", True), ("outage_ended", True),', '[("outage_started", False), ("outage_ended", False),'),
    ('everything is unordered with the pause', "events.py", 'NOT_ORDERED["api-outage"] = ({(a, b) for a in ("outage_started", "outage_ended", "fault_reported", "manual_action") for b in ("apply_started", "apply_finished")}', 'NOT_ORDERED["api-outage"] = ({(a, b) for a in VOCAB for b in VOCAB}'),
    ('a pod that is ready before the control plane is back is a sequence that cannot be', "events.py", '                             | {("outage_ended", "ready"), ("outage_ended", "all_ready")})', '                             )'),
    ('the end of an interrupted operation must precede Ready', "events.py", 'NOT_ORDERED["api-outage"] |= {("apply_finished", "ready"), ("apply_finished", "all_ready")}', 'NOT_ORDERED["api-outage"] |= set()'),
    ('a pod may be ready before the sync began', "events.py", 'NOT_ORDERED["api-outage"] |= {("apply_finished", "ready"), ', 'NOT_ORDERED["api-outage"] |= {("apply_started", "ready"), ("apply_started", "all_ready"), ("apply_finished", "ready"), '),
    ('Ready is unordered with the end of the apply in every scenario', "events.py", 'if (a_name, b_name) in not_ordered_pairs(rows[0]["scenario"], rows[0]["treatment"]):', 'if (a_name, b_name) in not_ordered_pairs(rows[0]["scenario"], rows[0]["treatment"]) | {("apply_finished", "ready"), ("apply_finished", "all_ready")}:'),
    ('the end of the delivery may precede the pause', "events.py", '| {("outage_ended", "fault_reported")}', '| {("outage_ended", "fault_reported"), ("outage_ended", "all_ready"), ("outage_started", "all_ready")}'),
    ('a person may act before the node is back', "events.py", '| {("outage_ended", "fault_reported")}', '| {("outage_ended", "fault_reported"), ("outage_ended", "manual_action")}'),
    ('the report of a refused apply is ordered with the end of the pause', "events.py", '| {("outage_ended", "fault_reported")}', '| set()'),
    ('the pause is ordered with the start of the apply', "events.py", 'for b in ("apply_started", "apply_finished")}', 'for b in ("apply_finished",)}'),
    ('a report may name any signal', "events.py", 'if signal not in FAULT_SIGNALS:', 'if False:'),
    ('a pause may name no container', "events.py", 'if not isinstance(d.get("container"), str) or not d["container"]:', 'if False:'),
    ('a pause may last any time', "events.py", 'if e["event"] == "outage_started" and (not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or seconds <= 0):', 'if False:'),
    ('the intervals of a bad release are those of a delivery', "events.py", '"bad-image": BAD_IMAGE_PAIRS, ', ''),
    ('the intervals of a refused manifest are those of a delivery', "events.py", '"invalid-manifest": INVALID_MANIFEST_PAIRS,', ''),
    ('the duration of the pause is not tabulated', "events.py", '("outage_started", "outage_ended"), ("outage_ended", "all_ready"),', '("outage_ended", "all_ready"),'),
    ('the time to the report is not tabulated', "events.py", '("apply_finished", "fault_reported"), ("change_detected", "fault_reported"), ("apply_started", "fault_reported"), ("change_pushed", "fault_reported")]', '("change_pushed", "fault_reported")]'),
    ('the vocabulary does not say that ArgoCD reports', "events.py", '"drift_detected", "fault_reported")', '"drift_detected")'),
]


def run_self_test(defects, test_path, files):
    """Mutate a copy of `files` one way at a time; the test file `test_path` must fail for each defect (and pass on the unmodified code, in a copy as well as in place). A pattern that occurs N times is N
    defects, one for each place: replacing only the first would test one place and call the other N-1 tested."""
    ok = True
    base = subprocess.run([sys.executable, test_path], capture_output=True, text=True, env=dict(os.environ, EVENTS_SCRIPTS=SCRIPTS))
    if base.returncode != 0:
        print("FAIL self-test: the tests fail on the unmodified code, so no defect could be told apart\n" + base.stderr[-600:])
        return 1
    cases = [("the unmodified copy", None, None, None, 0)]
    for name, fname, old, new in defects:
        places = max(1, cat(os.path.join(SCRIPTS, fname)).count(old))
        cases += [(name if places == 1 else f"{name} (place {k + 1} of {places})", fname, old, new, k) for k in range(places)]
    for name, fname, old, new, k in cases:
        d = tempfile.mkdtemp()
        try:
            for f in files:
                shutil.copy(os.path.join(SCRIPTS, f), os.path.join(d, f))
            if fname is not None:
                src = cat(os.path.join(d, fname))
                at = -1
                for _ in range(k + 1):
                    at = src.find(old, at + len(old) if at >= 0 else 0)
                if at < 0:
                    print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found in {fname})")
                    ok = False
                    continue
                touch(os.path.join(d, fname), src[:at] + new + src[at + len(old):])
            r = subprocess.run([sys.executable, test_path], capture_output=True, text=True, env=dict(os.environ, EVENTS_SCRIPTS=d))
            if fname is None:
                if r.returncode != 0:
                    print("FAIL self-test: the tests fail in an UNMODIFIED copy of the code, so every defect would be 'caught' for no reason\n" + r.stderr[-600:])
                    return 1
                print("ok   self-test: the tests pass in an unmodified copy")
            elif r.returncode == 0:
                print(f"FAIL self-test: the tests did not catch '{name}'")
                ok = False
            else:
                print(f"ok   self-test: '{name}' is caught")
        finally:
            shutil.rmtree(d)
    return 0 if ok else 1


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(run_self_test(DEFECTS, os.path.abspath(__file__), ("events.py",)))
    if "--report" in sys.argv:
        report(sys.argv[sys.argv.index("--report") + 1])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
