#!/usr/bin/env python3
"""Tests of scripts/events/push_events.py (spec 008): the collector of the push pipeline against a fake `gh` that serves canned run, job and log records, and the commands of the events
code together as the harness uses them (the harness, the clock, the collector, the cluster, the validation). No network, no cluster, no GitHub.

usage: push_events_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import events_test as T  # noqa: E402  (the helpers and the fakes of the shared tests)
from events_test import (FAKE_GH, FAKE_KUBECTL, NEW, RUN, SCRIPTS, EVENTS, cat, deployment, dump, fake_bin, good, pod, touch, write)  # noqa: E402,F401

E = T.E
PUSH = os.path.join(SCRIPTS, "push_events.py")


def job(job_id, name, started, completed, steps, conclusion="success"):
    return {"id": job_id, "name": name, "status": "completed", "conclusion": conclusion, "started_at": started, "completed_at": completed, "run_attempt": 1,
            "steps": [{"name": n, "number": i + 1, "status": "completed", "conclusion": "success", "started_at": s, "completed_at": c} for i, (n, s, c) in enumerate(steps)]}


COMMIT = "a" * 40
BOT = "c" * 40
APPLY_STEP = "Apply the dev overlays and wait for the rollouts (the running digests must be the built ones)"
TAG_STEP = "Commit the dev tags (dev overlays only, serialised)"


def github_records(d, run=None, jobs=None, log=None, attempts=1):
    run = run if run is not None else {"workflow_runs": [{"id": 777, "run_attempt": attempts, "status": "completed", "conclusion": "success", "head_sha": COMMIT, "event": "push", "created_at": "2026-12-17T10:00:03Z"}]}
    dump(os.path.join(d, "runs.json"), run)
    jobs = jobs if jobs is not None else [
        job(11, "Build images / build-images", "2026-12-17T10:00:05Z", "2026-12-17T10:01:31Z",
            [("Set up job", "2026-12-17T10:00:05Z", "2026-12-17T10:00:07Z"), ("Build, smoke-test and publish", "2026-12-17T10:00:20Z", "2026-12-17T10:01:30Z")]),
        job(12, "Build images / verify-published", "2026-12-17T10:01:32Z", "2026-12-17T10:02:50Z", [("Anonymous pull of every image (empty Docker configuration)", "2026-12-17T10:01:40Z", "2026-12-17T10:02:00Z")]),
        job(13, "Commit the dev tags", "2026-12-17T10:02:55Z", "2026-12-17T10:03:01Z", [("Checkout main", "2026-12-17T10:02:56Z", "2026-12-17T10:02:57Z"), (TAG_STEP, "2026-12-17T10:02:58Z", "2026-12-17T10:03:00Z")]),
        job(14, "Apply to dev", "2026-12-17T10:03:08Z", "2026-12-17T10:03:30Z", [("Checkout the commit that holds the tags", "2026-12-17T10:03:09Z", "2026-12-17T10:03:10Z"), (APPLY_STEP, "2026-12-17T10:03:12Z", "2026-12-17T10:03:29Z")]),
    ]
    with open(os.path.join(d, "jobs.jsonl"), "w") as f:
        for j in jobs:
            f.write(json.dumps(j) + "\n")
    log = log if log is not None else (
        "\ufeff2026-12-17T10:03:12.1000000Z the first line of the step\n"
        "2026-12-17T10:03:19.5000000Z APPLIED app1 deployment.apps/app1 serverside-applied\n"
        "2026-12-17T10:03:19.7123456Z APPLIED app1 service/app1 serverside-applied\n"
        "2026-12-17T10:03:20.0000000Z APPLIED app2 deployment.apps/app2 serverside-applied\n"
        "2026-12-17T10:03:26.0000000Z ROLLOUT ok deployment/app1 app1-dev 6s\n"
        "2026-12-17T10:03:28.0000000Z RESULT ok env=dev commit=" + BOT + " apps=app1,app2\n")
    touch(os.path.join(d, "job-14.log"), log)


class PushEventsTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_bin(self.d, "gh", FAKE_GH)
        github_records(self.d)

    def tearDown(self):
        shutil.rmtree(self.d)

    def collect(self, *extra, apps=("app1",)):
        env = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.d)
        args = [sys.executable, PUSH, "github", "--repo", "triplom/infrastructure-repo", "--commit", COMMIT, "--file", os.path.join(self.d, "e.jsonl"), "--run-id", RUN, "--scenario", "incremental-change"]
        for a in apps:
            args += ["--app", a]
        return subprocess.run(args + list(extra), capture_output=True, text=True, env=env)

    def events(self):
        p = os.path.join(self.d, "e.jsonl")
        return {(e["event"], e.get("app")): e for e in (json.loads(line) for line in cat(p).splitlines())} if os.path.exists(p) else {}

    def test_the_events_come_from_the_jobs_the_steps_and_the_log(self):
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(e[("build_started", None)]["ts"], "2026-12-17T10:00:05.000Z")
        self.assertEqual(e[("image_pushed", None)]["ts"], "2026-12-17T10:01:30.000Z")
        self.assertEqual(e[("manifest_committed", None)]["ts"], "2026-12-17T10:03:00.000Z")
        self.assertEqual(e[("change_detected", None)]["ts"], "2026-12-17T10:03:08.000Z")
        self.assertEqual(e[("apply_started", None)]["ts"], "2026-12-17T10:03:12.000Z")
        self.assertEqual((e[("apply_started", None)]["clock"], e[("apply_started", None)]["source"]), ("github", "github-api"))
        self.assertEqual(e[("apply_finished", "app1")]["ts"], "2026-12-17T10:03:19.712Z")
        self.assertEqual((e[("apply_finished", "app1")]["clock"], e[("apply_finished", "app1")]["source"]), ("github", "github-log"))
        self.assertTrue(all(x["treatment"] == "push" and x["run_id"] == RUN and x["env"] == "dev" for x in e.values()))

    def test_the_apply_of_an_application_that_is_not_in_the_change_is_not_an_event(self):
        self.collect()
        self.assertNotIn(("apply_finished", "app2"), self.events())

    def test_apply_finished_is_the_last_applied_line_of_the_application(self):
        self.collect(apps=("app1", "app2"))
        e = self.events()
        self.assertEqual(e[("apply_finished", "app1")]["ts"], "2026-12-17T10:03:19.712Z")
        self.assertEqual(e[("apply_finished", "app2")]["ts"], "2026-12-17T10:03:20.000Z")

    def test_the_detail_names_the_run_the_job_the_step_and_the_commit(self):
        self.collect()
        d = self.events()[("apply_started", None)]["detail"]
        self.assertEqual(d["run"], 777)
        self.assertEqual(d["job"], "Apply to dev")
        self.assertTrue(d["step"].startswith("Apply the dev overlays"))
        self.assertEqual(self.events()[("apply_finished", "app1")]["detail"]["commit"], BOT)

    def test_the_output_validates_with_the_events_of_the_cluster_and_the_harness(self):
        self.collect()
        rows = [json.loads(line) for line in cat(os.path.join(self.d, "e.jsonl")).splitlines()]
        keep = [r for r in good() if r["event"] in ("clock_offset", "change_pushed", "ready", "all_ready")]
        write(os.path.join(self.d, "all.jsonl"), keep + rows)
        self.assertEqual(E.validate_file(os.path.join(self.d, "all.jsonl"), complete=True), [])

    def test_no_run_for_the_commit_is_an_error(self):
        github_records(self.d, run={"workflow_runs": []})
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("no run", r.stderr)

    def test_two_runs_for_the_commit_are_an_error(self):
        run = {"workflow_runs": [{"id": 1, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": COMMIT}, {"id": 2, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": COMMIT}]}
        github_records(self.d, run=run)
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("more than one", r.stderr)

    def test_a_run_that_did_not_succeed_is_an_error_and_nothing_is_written(self):
        for status, conclusion in (("completed", "failure"), ("completed", "cancelled"), ("in_progress", None)):
            github_records(self.d, run={"workflow_runs": [{"id": 777, "run_attempt": 1, "status": status, "conclusion": conclusion, "head_sha": COMMIT}]})
            r = self.collect()
            self.assertEqual(r.returncode, 1, (status, conclusion))
            self.assertEqual(self.events(), {})

    def test_a_missing_job_is_an_error_naming_it(self):
        original = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        for gone in ("Build images / build-images", "Commit the dev tags", "Apply to dev"):
            jobs = [j for j in original if j["name"] != gone]
            github_records(self.d, jobs=jobs)
            r = self.collect()
            self.assertEqual(r.returncode, 1, gone)
            self.assertIn(gone, r.stderr)
            self.assertEqual(self.events(), {})

    def test_a_missing_step_is_an_error_naming_it(self):
        jobs = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        jobs[3]["steps"] = [s for s in jobs[3]["steps"] if not s["name"].startswith("Apply the dev overlays")]
        github_records(self.d, jobs=jobs)
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Apply the dev overlays", r.stderr)

    def test_a_step_without_times_is_an_error(self):
        jobs = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        jobs[0]["steps"][1]["completed_at"] = None
        github_records(self.d, jobs=jobs)
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("has no completed_at", r.stderr)

    def test_a_log_without_applied_lines_for_the_application_is_an_error(self):
        github_records(self.d, log="2026-12-17T10:03:12.1000000Z nothing applied here\n2026-12-17T10:03:28.0000000Z RESULT ok env=dev commit=" + BOT + " apps=app1\n")
        r = self.collect()
        self.assertEqual(r.returncode, 1)
        self.assertIn("APPLIED", r.stderr)
        self.assertEqual(self.events(), {})

    def test_the_log_must_end_with_result_ok_and_name_the_commit_that_was_applied(self):
        log = cat(os.path.join(self.d, "job-14.log"))
        for bad in (log.replace("RESULT ok", "RESULT failed"), log.replace("commit=" + BOT, "commit=xyz")):
            github_records(self.d, log=bad)
            r = self.collect()
            self.assertEqual(r.returncode, 1)
            self.assertIn("RESULT ok", r.stderr)
            self.assertEqual(self.events(), {})

    def test_the_latest_attempt_of_a_rerun_is_read_and_named(self):
        github_records(self.d, attempts=2)
        r = self.collect()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("attempts/2/jobs", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.events()[("apply_started", None)]["detail"]["attempt"], 2)

    def test_a_run_id_can_be_named_and_picks_one_of_two_runs(self):
        two = {"workflow_runs": [{"id": 1, "run_attempt": 1, "status": "completed", "conclusion": "failure", "head_sha": COMMIT}, {"id": 777, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": COMMIT}]}
        github_records(self.d, run=two)
        self.assertEqual(self.collect().returncode, 1)
        r = self.collect("--workflow-run", "777")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.collect("--workflow-run", "5").returncode, 1)

    def test_the_event_of_the_run_is_part_of_the_search(self):
        self.collect()
        self.assertIn("event=push", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.collect("--event", "workflow_dispatch").returncode, 0)
        self.assertIn("event=workflow_dispatch", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.collect("--event", "schedule").returncode, 2)

    def test_an_existing_events_file_is_extended_and_never_rewritten(self):
        p = os.path.join(self.d, "e.jsonl")
        write(p, [good()[1]])
        self.collect()
        rows = [json.loads(line) for line in cat(p).splitlines()]
        self.assertEqual(rows[0]["event"], "change_pushed")
        self.assertGreater(len(rows), 1)


class PipelineTest(unittest.TestCase):
    """The commands together, as the harness uses them: the harness, the clock, the collector, the cluster, then the validation of the whole file."""

    def test_the_events_of_the_commands_make_a_complete_valid_sequence(self):
        d = tempfile.mkdtemp()
        try:
            fake_bin(d, "gh", FAKE_GH)
            fake_bin(d, "kubectl", FAKE_KUBECTL)
            github_records(d)
            dump(os.path.join(d, "config.json"), {"clusters": [{"name": "kind-dev-cluster", "cluster": {"server": "https://127.0.0.1:41234"}}]})
            dump(os.path.join(d, "deployments-app1-dev.json"), {"items": [deployment("app1")]})
            dump(os.path.join(d, "pods-app1-dev.json"), {"items": [pod("a", NEW, "2026-12-17T10:03:25Z"), pod("b", NEW, "2026-12-17T10:03:27Z")]})
            kube = os.path.join(d, "kubeconfig")
            touch(kube)
            env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=d, FAKE_KUBECTL_DIR=d, FAKE_GH_SHIFT="0.5")
            f = os.path.join(d, "e.jsonl")
            common = ["--file", f, "--run-id", RUN, "--scenario", "incremental-change"]
            steps = [
                [EVENTS, "emit", *common, "--treatment", "push", "--event", "change_pushed", "--source", "harness", "--env", "dev", "--ts", "2026-12-17T10:00:00.000Z"],
                [EVENTS, "clock-offset", *common, "--treatment", "push", "--samples", "10", "--pause", "0.09"],
                [PUSH, "github", "--repo", "triplom/infrastructure-repo", "--commit", COMMIT, *common, "--app", "app1"],
                [EVENTS, "cluster", *common, "--treatment", "push", "--kubeconfig", kube, "--env", "dev", "--app", "app1", "--expect-image", NEW],
            ]
            for s in steps:
                r = subprocess.run([sys.executable, *s], capture_output=True, text=True, env=env)
                self.assertEqual(r.returncode, 0, f"{s[0]} {s[1]}: {r.stderr}")
            # the clock offset was measured now (the fixtures are of another day): replace its time, not its interval, to put the file in the day of the fixtures
            rows = [json.loads(line) for line in cat(f).splitlines()]
            for r in rows:
                if r["event"] == "clock_offset":
                    r["ts"] = "2026-12-17T10:00:01.000Z"
                    r["detail"]["lo_ms"], r["detail"]["hi_ms"] = 300, 700
            write(f, rows)
            self.assertEqual(E.validate_file(f, complete=True), [])
            self.assertEqual(len(rows), 1 + 1 + 6 + 2)
        finally:
            shutil.rmtree(d)


class StepSpansTest(unittest.TestCase):
    LOG = ("Apply to dev\tSet up job\t\ufeff2026-12-17T10:03:09.1000000Z a\n"
           "Apply to dev\tSet up job\t2026-12-17T10:03:10.0000000Z b\n"
           "Apply to dev\tInstall pinned tools\t\ufeff2026-12-17T10:03:11.5000000Z c\n"
           "Apply to dev\tApply\t\ufeff2026-12-17T10:03:41.5000000Z d\n"
           "a line without columns\n"
           "Apply to dev\tApply\t2026-12-17T10:03:50.0000000Z e\n")

    def test_the_steps_run_to_the_first_line_of_the_next_one(self):
        import push_events as P
        self.assertEqual(P.step_seconds(self.LOG), [("Set up job", "2026-12-17T10:03:09.100Z", 2.4), ("Install pinned tools", "2026-12-17T10:03:11.500Z", 30.0), ("Apply", "2026-12-17T10:03:41.500Z", 8.5)])

    def test_a_log_without_lines_has_no_steps(self):
        import push_events as P
        self.assertEqual(P.step_seconds("nothing\tto\tsee\n"), [])


class TablesTest(unittest.TestCase):
    """scripts/cd/tests/events_tables.py turns the raw files of a real run into tables, and writes nothing that is not in them."""

    def test_the_tables_are_generated_from_the_raw_files(self):
        tables = os.path.join(SCRIPTS, "..", "cd", "tests", "events_tables.py")
        if not os.path.exists(tables):
            self.skipTest("events_tables.py is part of the push repository only")
        d = tempfile.mkdtemp()
        try:
            write(os.path.join(d, "events.jsonl"), good())
            r = subprocess.run([sys.executable, EVENTS, "intervals", os.path.join(d, "events.jsonl")], capture_output=True, text=True)
            touch(os.path.join(d, "intervals.csv"), r.stdout)
            touch(os.path.join(d, "clock.csv"), "measurement,sample,rtt_ms,date_epoch,window_lo_ms,window_hi_ms\ne.jsonl@2026-12-17T10:00:00.500Z,1,420,1,-420,980\ne.jsonl@2026-12-17T10:00:00.500Z,2,430,2,300,1100\n")
            touch(os.path.join(d, "checks.tsv"), "step\tcheck\tresult\n0. pre\ta\tok\n0. pre\tb\tFAIL\n")
            touch(os.path.join(d, "state.csv"), "what,value\nbase_commit,abc\n")
            touch(os.path.join(d, "host.csv"), "phase,time_utc,mem_available_mib,load1\nbefore,2026-12-17T10:00:00Z,7000,1.5\n")
            os.makedirs(os.path.join(d, "ci", "run-change"))
            dump(os.path.join(d, "ci", "run-change", "run.json"), {"run_id": 7, "event": "push", "conclusion": "success", "jobs": [{"name": "Apply to dev", "started_utc": "2026-12-17T10:03:08Z", "completed_utc": "2026-12-17T10:03:30Z", "conclusion": "success"}]})
            dump(os.path.join(d, "ci", "run-change", "images.json"), [{"name": "app1", "tag": "sha-1234567", "state": "built", "digest": "sha256:" + "a" * 64}])
            touch(os.path.join(d, "ci", "run-change", "job.log"), StepSpansTest.LOG)
            r = subprocess.run([sys.executable, tables, d], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = cat(os.path.join(d, "tables.md"))
            for needle in ("`change_pushed`", "`all_ready`", "| `change_pushed->all_ready` | 207.5 | 0.5005 |", "Width (ms)", "| 0. pre | 2 | 1 | 1 |", "Apply to dev", "sha-1234567", "base_commit", "7000"):
                self.assertIn(needle, text)
            self.assertIn("-420", cat(os.path.join(d, "clock.csv")))
            self.assertIn("| 300 | 980 | 680 |", text)
            self.assertIn("| Install pinned tools | 2026-12-17T10:03:11.500Z | 30.0 |", text)
        finally:
            shutil.rmtree(d)


    def render(self, rows):
        tables = os.path.join(SCRIPTS, "..", "cd", "tests", "events_tables.py")
        if not os.path.exists(tables):
            self.skipTest("events_tables.py is part of the push repository only")
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "events.jsonl"), rows)
            with open(os.path.join(d, "intervals.csv"), "w") as f:
                f.write("interval,seconds,plus_minus_seconds\n")
                for r in E.intervals(rows):
                    f.write(f"{r['event']},{r['seconds']},{r['plus_minus']}\n")
            r = subprocess.run([sys.executable, tables, d], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return cat(os.path.join(d, "tables.md"))

    def test_a_first_deploy_has_every_event_and_the_dispatch_in_its_tables(self):
        rows = T.first_deploy_push()
        text = self.render(rows)
        for name in {r["event"] for r in rows if r["event"] != "clock_offset"}:
            self.assertIn(f"`{name}`", text, name)
        self.assertIn("the person's action: workflow_dispatch deploy-apps", text)
        self.assertIn("a first deploy: from the person's dispatch to Ready pods of every application", text)

    def test_a_drift_has_every_event_and_how_long_it_stood(self):
        rows = T.drift_push()
        text = self.render(rows)
        for name in {r["event"] for r in rows if r["event"] != "clock_offset"}:
            self.assertIn(f"`{name}`", text, name)
        self.assertIn("deployment/app1", text)
        self.assertIn("how long the drift stood before a person acted", text)
        self.assertIn("how long the live state differed from Git", text)


class RealRunTest(unittest.TestCase):
    """The real run of spec 008, committed as evidence, is still a valid and complete sequence and its intervals are the ones committed (the schema grew in spec 013b; what was measured must not change)."""
    DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "specs", "008-push-instrumentation", "evidence", "real"))

    def test_the_real_sequence_is_still_valid_and_complete_and_its_intervals_are_the_ones_committed(self):
        self.assertTrue(os.path.isfile(os.path.join(self.DIR, "events.jsonl")), self.DIR)
        r = subprocess.run([sys.executable, EVENTS, "validate", "events.jsonl", "--complete"], cwd=self.DIR, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, EVENTS, "intervals", "events.jsonl"], cwd=self.DIR, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, cat(os.path.join(self.DIR, "intervals.csv")))


DEFECTS = [
    ("the seconds of an interval are rounded to a tenth", "events.py", '"seconds": round((b_lo + b_hi) / 2 - (a_lo + a_hi) / 2, 3)', '"seconds": round((b_lo + b_hi) / 2 - (a_lo + a_hi) / 2, 1)'),
    ("a log timestamp loses its milliseconds", "events.py", "(m.group(2) or '0')[:3].ljust(3, '0')", "(m.group(2) or '0')[:0].ljust(3, '0')"),
    ("apply_finished is the first APPLIED line", "push_events.py", "last[a.group(1)] = (ts, text[:80])", "last.setdefault(a.group(1), (ts, text[:80]))"),
    ("a run that did not succeed is read", "push_events.py", 'if run.get("status") != "completed" or run.get("conclusion") != "success":', "if False:"),
    ("two runs of a commit are accepted", "push_events.py", "if len(runs) > 1:", "if False:"),
    ("a log without RESULT ok is accepted", "push_events.py", "if commit is None:", "if False:"),
    ("the first attempt of a rerun is read", "push_events.py", 'attempt = run.get("run_attempt", 1)', "attempt = 1"),
    ("a step lasts only to its own last line", "push_events.py", "spans[i + 1][1] if i + 1 < len(spans) else b", "b"),
    ("the first line of a step is its last", "push_events.py", "span = spans.setdefault(parts[1], [m.group(1), m.group(1)])", "span = spans[parts[1]] = [m.group(1), m.group(1)]"),
    ("any step is taken for the named one", "push_events.py", 's["name"].startswith(step_prefix)', "True"),
    ("a job without times is accepted", "push_events.py", 'if not job.get(k) or not step.get(k):', "if False:"),
]


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(T.run_self_test(DEFECTS, os.path.abspath(__file__), ("events.py", "push_events.py")))
    if "--report" in sys.argv:
        T.report(sys.argv[sys.argv.index("--report") + 1], sys.modules[__name__])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
