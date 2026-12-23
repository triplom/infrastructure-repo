#!/usr/bin/env python3
"""Tests of scripts/events/push_events.py (spec 008): the collector of the push pipeline against a fake `gh` that serves canned run, job and log records, and the commands of the events
code together as the harness uses them (the harness, the clock, the collector, the cluster, the validation). No network, no cluster, no GitHub.

usage: push_events_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each defect)
"""
import json
import os
import re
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


REFUSED_LOG = ("\ufeff2026-12-17T10:03:12.1000000Z the first line of the step\n"
               "2026-12-17T10:03:29.0000000Z ERROR: app1: the server-side dry run refused the manifests\n")
STUCK_LOG = ("\ufeff2026-12-17T10:03:12.1000000Z the first line of the step\n"
             "2026-12-17T10:03:19.5000000Z APPLIED app1 deployment.apps/app1 serverside-applied\n"
             "2026-12-17T10:03:19.7123456Z APPLIED app1 service/app1 serverside-applied\n"
             "2026-12-17T10:08:25.0000000Z ERROR: app1: deployment/app1 in app1-dev did not finish its rollout within 300s\n")


def failing_records(d, log, fails="apply", conclusion="failure", apply_end="2026-12-17T10:08:25Z", extra_failed_step=None, attempts=1):
    """The records of a run whose apply job failed: the apply step (or no step) has the conclusion failure and ends at `apply_end`; the log is the job's."""
    github_records(d)
    jobs = [json.loads(line) for line in cat(os.path.join(d, "jobs.jsonl")).splitlines()]
    for j in jobs:
        if j["name"] == "Apply to dev":
            j["conclusion"] = "failure"
            j["completed_at"] = apply_end
            for st in j["steps"]:
                if st["name"].startswith("Apply the dev overlays"):
                    st["started_at"] = j["steps"][1]["started_at"]
                    if fails == "apply":
                        st["conclusion"], st["completed_at"] = "failure", apply_end
                    elif fails == "none":
                        st["completed_at"] = apply_end
            if extra_failed_step:
                j["steps"].append({"name": "Clean up", "number": 9, "status": "completed", "conclusion": "failure", "started_at": apply_end, "completed_at": extra_failed_step})
    run = {"workflow_runs": [{"id": 777, "run_attempt": attempts, "status": "completed", "conclusion": conclusion, "head_sha": COMMIT, "event": "push", "created_at": "2026-12-17T10:00:00Z"}]}
    dump(os.path.join(d, "runs.json"), run)
    write(os.path.join(d, "jobs.jsonl"), jobs)
    touch(os.path.join(d, "job-14.log"), log)


class FailedRunTest(unittest.TestCase):
    """Spec 013c: `github --failed`, `github --events` and `fault`: what GitHub's records say about a run whose apply did not go to Ready."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_bin(self.d, "gh", FAKE_GH)
        github_records(self.d)

    def tearDown(self):
        shutil.rmtree(self.d)

    def run_cmd(self, cmd, *extra, scenario="bad-image", apps=("app1",)):
        env = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.d)
        args = [sys.executable, PUSH, cmd, "--repo", "triplom/infrastructure-repo", "--commit", COMMIT, "--file", os.path.join(self.d, "e.jsonl"), "--run-id", RUN, "--scenario", scenario]
        if cmd == "github":
            for a in apps:
                args += ["--app", a]
        return subprocess.run(args + list(extra), capture_output=True, text=True, env=env)

    def events(self):
        p = os.path.join(self.d, "e.jsonl")
        return {(e["event"], e.get("app")): e for e in (json.loads(line) for line in cat(p).splitlines())} if os.path.exists(p) else {}

    # github --failed
    def test_a_failed_run_is_refused_without_the_flag_and_read_with_it(self):
        failing_records(self.d, STUCK_LOG)
        r = self.run_cmd("github")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not completed/success", r.stderr)
        self.assertEqual(self.events(), {})
        r = self.run_cmd("github", "--failed")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(sorted(k[0] for k in e), ["apply_finished", "apply_started", "build_started", "change_detected", "image_pushed", "manifest_committed"])
        self.assertEqual(e[("apply_started", None)]["ts"], "2026-12-17T10:03:12.000Z")
        self.assertEqual(e[("apply_finished", "app1")]["ts"], "2026-12-17T10:03:19.712Z")
        self.assertNotIn("commit", e[("apply_finished", "app1")]["detail"])

    def test_an_apply_that_was_refused_before_it_applied_has_no_end_of_the_apply(self):
        failing_records(self.d, REFUSED_LOG, apply_end="2026-12-17T10:03:30Z")
        r = self.run_cmd("github", "--failed", scenario="invalid-manifest")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(k[0] for k in self.events()), ["apply_started", "build_started", "change_detected", "image_pushed", "manifest_committed"])

    def test_only_the_applications_with_an_applied_line_get_an_end_when_the_apply_stopped_halfway(self):
        failing_records(self.d, STUCK_LOG)
        r = self.run_cmd("github", "--failed", apps=("app1", "app2"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([k for k in self.events() if k[0] == "apply_finished"], [("apply_finished", "app1")])

    def test_the_flag_refuses_a_run_that_did_not_fail(self):
        for status, conclusion in (("completed", "success"), ("completed", "cancelled"), ("in_progress", None)):
            failing_records(self.d, STUCK_LOG, conclusion=conclusion)
            run = {"workflow_runs": [{"id": 777, "run_attempt": 1, "status": status, "conclusion": conclusion, "head_sha": COMMIT}]}
            dump(os.path.join(self.d, "runs.json"), run)
            r = self.run_cmd("github", "--failed")
            self.assertEqual(r.returncode, 1, (status, conclusion))
            self.assertIn("not completed/failure", r.stderr)
            self.assertEqual(self.events(), {})

    def test_the_flag_changes_nothing_for_a_run_that_succeeded_but_that_run_is_refused_by_it(self):
        r = self.run_cmd("github", scenario="incremental-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        plain = cat(os.path.join(self.d, "e.jsonl"))
        os.remove(os.path.join(self.d, "e.jsonl"))
        r = self.run_cmd("github", "--failed", scenario="incremental-change")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not completed/failure", r.stderr)
        self.assertTrue(plain)

    def test_a_failed_run_still_needs_its_jobs_and_the_apply_step(self):
        failing_records(self.d, STUCK_LOG)
        original = [json.loads(line) for line in cat(os.path.join(self.d, "jobs.jsonl")).splitlines()]
        for gone in ("Build images / build-images", "Commit the dev tags", "Apply to dev"):
            write(os.path.join(self.d, "jobs.jsonl"), [j for j in original if j["name"] != gone])
            r = self.run_cmd("github", "--failed")
            self.assertEqual(r.returncode, 1, gone)
            self.assertIn(gone, r.stderr)
            self.assertEqual(self.events(), {})

    # github --events
    def test_events_writes_only_the_named_ones(self):
        r = self.run_cmd("github", "--events", "apply_finished", scenario="incremental-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.events()), [("apply_finished", "app1")])
        os.remove(os.path.join(self.d, "e.jsonl"))
        r = self.run_cmd("github", "--events", "build_started,image_pushed", scenario="incremental-change")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(k[0] for k in self.events()), ["build_started", "image_pushed"])

    def test_events_refuses_a_name_that_the_collector_does_not_write(self):
        self.assertEqual(self.run_cmd("github", "--events", "apply_finished", scenario="incremental-change").returncode, 0)
        os.remove(os.path.join(self.d, "e.jsonl"))
        for bad in ("ready", "apply_finished,nonsense", "", "fault_reported"):
            r = self.run_cmd("github", "--events", bad, scenario="incremental-change")
            self.assertEqual(r.returncode, 2, bad)
            self.assertEqual(self.events(), {})

    def test_events_with_the_flag_of_a_failed_run_writes_the_ones_that_exist(self):
        failing_records(self.d, REFUSED_LOG, apply_end="2026-12-17T10:03:30Z")
        r = self.run_cmd("github", "--failed", "--events", "apply_started,apply_finished", scenario="invalid-manifest")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.events()), [("apply_started", None)])

    # fault
    def test_the_report_of_a_stuck_rollout_is_the_end_of_the_apply_step(self):
        failing_records(self.d, STUCK_LOG)
        r = self.run_cmd("fault")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(list(e), [("fault_reported", None)])
        f = e[("fault_reported", None)]
        self.assertEqual(f["ts"], "2026-12-17T10:08:25.000Z")
        self.assertEqual((f["clock"], f["source"], f["treatment"], f["env"], f["scenario"]), ("github", "github-api", "push", "dev", "bad-image"))
        self.assertEqual((f["detail"]["signal"], f["detail"]["job"], f["detail"]["run"], f["detail"]["attempt"]), ("step-failed", "Apply to dev", 777, 1))
        self.assertTrue(f["detail"]["step"].startswith("Apply the dev overlays"))

    def test_the_report_of_a_rerun_that_failed_names_its_attempt_and_reads_the_jobs_of_it(self):
        failing_records(self.d, STUCK_LOG, attempts=2)
        r = self.run_cmd("fault")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("attempts/2/jobs", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.events()[("fault_reported", None)]["detail"]["attempt"], 2)

    def test_the_report_of_a_refused_apply_is_the_end_of_the_apply_step_too(self):
        failing_records(self.d, REFUSED_LOG, apply_end="2026-12-17T10:03:30Z")
        r = self.run_cmd("fault", scenario="invalid-manifest")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.events()[("fault_reported", None)]["ts"], "2026-12-17T10:03:30.000Z")

    def test_the_first_step_that_failed_is_the_report_not_the_cleanup_after_it(self):
        failing_records(self.d, STUCK_LOG, extra_failed_step="2026-12-17T10:08:40Z")
        r = self.run_cmd("fault")
        self.assertEqual(r.returncode, 0, r.stderr)
        f = self.events()[("fault_reported", None)]
        self.assertEqual(f["ts"], "2026-12-17T10:08:25.000Z")
        self.assertTrue(f["detail"]["step"].startswith("Apply the dev overlays"))

    def test_a_run_that_succeeded_has_no_report_and_that_is_a_finding(self):
        r = self.run_cmd("fault", scenario="api-outage")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("succeeded", r.stderr)
        self.assertEqual(self.events(), {})

    def test_a_run_that_is_not_finished_or_was_cancelled_is_an_error_not_a_finding(self):
        for status, conclusion in (("in_progress", None), ("completed", "cancelled")):
            failing_records(self.d, STUCK_LOG, conclusion=conclusion)
            dump(os.path.join(self.d, "runs.json"), {"workflow_runs": [{"id": 777, "run_attempt": 1, "status": status, "conclusion": conclusion, "head_sha": COMMIT}]})
            r = self.run_cmd("fault")
            self.assertEqual(r.returncode, 1, (status, conclusion))
            self.assertIn("not completed/", r.stderr)
            self.assertEqual(self.events(), {})

    def test_a_failed_job_without_a_failed_step_is_not_read_as_a_step_report(self):
        failing_records(self.d, STUCK_LOG, fails="none")
        r = self.run_cmd("fault")
        self.assertEqual(r.returncode, 1)
        self.assertIn("no step", r.stderr)
        self.assertEqual(self.events(), {})

    def test_the_arguments_of_fault_are_checked_and_the_dispatch_run_is_found_by_its_event(self):
        failing_records(self.d, STUCK_LOG)
        r = self.run_cmd("fault", "--env", "prod2")
        self.assertEqual(r.returncode, 2)
        r = self.run_cmd("fault", "--event", "schedule")
        self.assertEqual(r.returncode, 2)
        r = self.run_cmd("fault", "--event", "workflow_dispatch", "--workflow-run", "777")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(self.d, "calls.log")) as f:
            self.assertIn("event=workflow_dispatch", f.read())

    def test_the_events_of_a_failed_run_make_a_valid_complete_sequence_of_the_chain(self):
        for scenario, log, end in (("bad-image", STUCK_LOG, "2026-12-17T10:08:25Z"), ("invalid-manifest", REFUSED_LOG, "2026-12-17T10:03:30Z")):
            failing_records(self.d, log, apply_end=end)
            f = os.path.join(self.d, "all.jsonl")
            for name in (f, os.path.join(self.d, "e.jsonl")):
                if os.path.exists(name):
                    os.remove(name)
            self.assertEqual(self.run_cmd("github", "--failed", scenario=scenario).returncode, 0)
            self.assertEqual(self.run_cmd("fault", scenario=scenario).returncode, 0)
            rows = [json.loads(line) for line in cat(os.path.join(self.d, "e.jsonl")).splitlines()]
            head = [dict(T.OFFSET, scenario=scenario, treatment="push"), dict(T.ev("change_pushed", "2026-12-17T10:00:00.000Z", "local", "harness", env="dev"), scenario=scenario, treatment="push")]
            if scenario == "invalid-manifest":
                head.append(dict(T.ev("manual_action", "2026-12-17T10:00:04.000Z", "local", "harness", env="dev", detail={"action": "workflow_dispatch deploy-apps"}), scenario=scenario, treatment="push"))
            write(f, head + rows)
            self.assertEqual(E.validate_file(f, complete=True), [], scenario)
            self.assertIn("apply_started->fault_reported", {r["event"] for r in E.intervals(head + rows)}, scenario)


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


PROMOTE_STEP = "Promote, commit to main, push, apply the target overlays and wait for the rollouts"
PROMOTED = "d" * 40


def promotion_records(d, run=None, jobs=None, log=None, name="Promote all dev to qa", conclusion="success", attempts=1):
    """The records of a run of promote-apps.yaml (spec 013e): ONE job whose name is built from the inputs; the apply is a step of it, so the API gives no time for the commit or the apply and the log does."""
    run = run if run is not None else {"workflow_runs": [{"id": 888, "run_attempt": attempts, "status": "completed", "conclusion": conclusion, "head_sha": COMMIT, "event": "workflow_dispatch", "created_at": "2026-12-17T10:00:03Z"}]}
    dump(os.path.join(d, "runs.json"), run)
    jobs = jobs if jobs is not None else [
        job(21, name, "2026-12-17T10:00:09Z", "2026-12-17T10:00:52Z",
            [("Set up job", "2026-12-17T10:00:09Z", "2026-12-17T10:00:10Z"), ("Checkout main", "2026-12-17T10:00:11Z", "2026-12-17T10:00:13Z"),
             ("Install pinned kubectl and kustomize (SHA-256 verified)", "2026-12-17T10:00:14Z", "2026-12-17T10:00:22Z"), (PROMOTE_STEP, "2026-12-17T10:00:23Z", "2026-12-17T10:00:51Z")]),
    ]
    with open(os.path.join(d, "jobs.jsonl"), "w") as f:
        for j in jobs:
            f.write(json.dumps(j) + "\n")
    log = log if log is not None else (
        "\ufeff2026-12-17T10:00:23.1000000Z the first line of the step\n"
        "2026-12-17T10:00:25.0000000Z CHANGE app2 ghcr.io/triplom/app2 sha-9422a87 -> sha-2b010fa\n"
        "2026-12-17T10:00:25.2000000Z RESULT promoted=1 from=dev to=qa apps=app1,app2,php-web-app\n"
        "2026-12-17T10:00:30.5000000Z PUSHED " + PROMOTED + " origin/main dev->qa sha-2b010fa\n"
        "2026-12-17T10:00:31.0000000Z COMMIT " + PROMOTED + "\n"
        "2026-12-17T10:00:36.2500000Z TARGET qa kind-qa-cluster kubeconfig=qa-cluster.kubeconfig\n"
        "2026-12-17T10:00:39.0000000Z APPLIED app1 deployment.apps/app1 serverside-applied\n"
        "2026-12-17T10:00:40.5000000Z APPLIED app2 deployment.apps/app2 serverside-applied\n"
        "2026-12-17T10:00:41.1234567Z APPLIED app2 service/app2 serverside-applied\n"
        "2026-12-17T10:00:42.0000000Z APPLIED php-web-app deployment.apps/php-web-app serverside-applied\n"
        "2026-12-17T10:00:48.0000000Z ROLLOUT ok deployment/app2 app2-qa 7s\n"
        "2026-12-17T10:00:50.0000000Z RESULT ok env=qa commit=" + PROMOTED + " apps=app1,app2,php-web-app\n")
    touch(os.path.join(d, "job-21.log"), log)


class PromotionCollectorTest(unittest.TestCase):
    """`push_events.py promotion` (spec 013e) reads a run of promote-apps.yaml: the job starts (change_detected), the log says when the tags were pushed (manifest_committed), when the apply to the
    target began (apply_started) and when each application was applied (apply_finished)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        fake_bin(self.d, "gh", FAKE_GH)
        promotion_records(self.d)

    def tearDown(self):
        shutil.rmtree(self.d)

    def promotion(self, *extra, apps=("app2",), source="dev", env="qa"):
        e = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.d)
        args = [sys.executable, PUSH, "promotion", "--repo", "triplom/infrastructure-repo", "--commit", COMMIT, "--file", os.path.join(self.d, "e.jsonl"), "--run-id", RUN, "--scenario", "promotion",
                "--source", source, "--env", env]
        for a in apps:
            args += ["--app", a]
        return subprocess.run(args + list(extra), capture_output=True, text=True, env=e)

    def events(self):
        p = os.path.join(self.d, "e.jsonl")
        return {(e["event"], e.get("app")): e for e in (json.loads(line) for line in cat(p).splitlines())} if os.path.exists(p) else {}

    def test_the_events_come_from_the_job_and_the_lines_of_its_log(self):
        r = self.promotion()
        self.assertEqual(r.returncode, 0, r.stderr)
        e = self.events()
        self.assertEqual(sorted(k for k in e), [("apply_finished", "app2"), ("apply_started", None), ("change_detected", None), ("manifest_committed", None)])
        self.assertEqual((e[("change_detected", None)]["ts"], e[("change_detected", None)]["source"]), ("2026-12-17T10:00:09.000Z", "github-api"))
        self.assertEqual((e[("manifest_committed", None)]["ts"], e[("manifest_committed", None)]["source"]), ("2026-12-17T10:00:30.500Z", "github-log"))
        self.assertEqual((e[("apply_started", None)]["ts"], e[("apply_started", None)]["source"]), ("2026-12-17T10:00:36.250Z", "github-log"))
        self.assertEqual((e[("apply_finished", "app2")]["ts"], e[("apply_finished", "app2")]["source"]), ("2026-12-17T10:00:41.123Z", "github-log"))
        self.assertTrue(all(x["treatment"] == "push" and x["run_id"] == RUN and x["scenario"] == "promotion" and x["env"] == "qa" and x["clock"] == "github" for x in e.values()))

    def test_the_latest_attempt_of_a_rerun_of_the_promotion_is_read_and_named(self):
        promotion_records(self.d, attempts=2)
        r = self.promotion()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("attempts/2/jobs", cat(os.path.join(self.d, "calls.log")))
        self.assertEqual(self.events()[("apply_started", None)]["detail"]["attempt"], 2)

    def test_a_promotion_builds_nothing(self):
        self.assertEqual(self.promotion().returncode, 0)
        self.assertTrue(self.events())
        self.assertFalse({"build_started", "image_pushed"} & {k[0] for k in self.events()})

    def test_the_run_is_the_dispatch_of_promote_apps(self):
        self.promotion()
        calls = cat(os.path.join(self.d, "calls.log"))
        self.assertIn("workflows/promote-apps.yaml/runs?head_sha=" + COMMIT + "&event=workflow_dispatch", calls)
        self.assertNotIn("deploy-apps.yaml", calls)

    def test_the_other_collector_still_reads_deploy_apps(self):
        github_records(self.d)
        e = dict(os.environ, PATH=self.d + os.pathsep + os.environ["PATH"], FAKE_GH_DIR=self.d)
        r = subprocess.run([sys.executable, PUSH, "github", "--repo", "triplom/infrastructure-repo", "--commit", COMMIT, "--file", os.path.join(self.d, "x.jsonl"), "--run-id", RUN, "--scenario", "incremental-change",
                            "--app", "app1"], capture_output=True, text=True, env=e)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("workflows/deploy-apps.yaml/runs?head_sha=" + COMMIT + "&event=push", cat(os.path.join(self.d, "calls.log")))

    def test_the_detail_names_the_run_the_job_the_commit_and_no_path(self):
        self.promotion()
        e = self.events()
        self.assertEqual(e[("manifest_committed", None)]["detail"]["commit"], PROMOTED)
        self.assertEqual((e[("change_detected", None)]["detail"]["run"], e[("change_detected", None)]["detail"]["job"]), (888, "Promote all dev to qa"))
        self.assertEqual(e[("apply_started", None)]["detail"]["line"], "TARGET qa kind-qa-cluster kubeconfig=qa-cluster.kubeconfig")
        self.assertEqual(e[("apply_finished", "app2")]["detail"]["commit"], PROMOTED)
        self.assertNotIn("/", json.dumps(e[("apply_started", None)]["detail"]["line"]))

    def test_the_apply_of_an_application_that_is_not_named_is_not_an_event(self):
        self.assertEqual(self.promotion().returncode, 0)
        self.assertIn(("apply_finished", "app2"), self.events())
        self.assertNotIn(("apply_finished", "app1"), self.events())

    def test_the_first_pushed_line_and_the_first_target_line_stand(self):
        log = cat(os.path.join(self.d, "job-21.log")) + ("2026-12-17T10:00:49.0000000Z PUSHED " + PROMOTED + " origin/main dev->qa sha-2b010fa\n"
                                                         "2026-12-17T10:00:49.5000000Z TARGET qa kind-qa-cluster kubeconfig=qa-cluster.kubeconfig\n")
        touch(os.path.join(self.d, "job-21.log"), log)
        self.assertEqual(self.promotion().returncode, 0)
        e = self.events()
        self.assertEqual(e[("manifest_committed", None)]["ts"], "2026-12-17T10:00:30.500Z")
        self.assertEqual(e[("apply_started", None)]["ts"], "2026-12-17T10:00:36.250Z")

    def test_the_job_is_named_from_the_inputs(self):
        promotion_records(self.d, name="Promote app2 dev to qa")
        r = self.promotion("--applications", "app2")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.events()[("change_detected", None)]["detail"]["job"], "Promote app2 dev to qa")

    def test_a_job_of_another_name_is_an_error_that_names_the_jobs(self):
        promotion_records(self.d, name="Promote app2 dev to qa")
        r = self.promotion()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Promote all dev to qa", r.stderr)
        self.assertIn("Promote app2 dev to qa", r.stderr)
        self.assertEqual(self.events(), {})

    def test_a_job_without_the_promote_step_is_an_error(self):
        promotion_records(self.d, jobs=[job(21, "Promote all dev to qa", "2026-12-17T10:00:09Z", "2026-12-17T10:00:52Z", [("Set up job", "2026-12-17T10:00:09Z", "2026-12-17T10:00:10Z")])])
        r = self.promotion()
        self.assertEqual(r.returncode, 1)
        self.assertIn("Promote, commit to main", r.stderr)

    def test_a_run_without_a_pushed_line_promoted_nothing_and_writes_nothing(self):
        log = "".join(line + "\n" for line in cat(os.path.join(self.d, "job-21.log")).splitlines() if " PUSHED " not in line)
        touch(os.path.join(self.d, "job-21.log"), log)
        r = self.promotion()
        self.assertEqual(r.returncode, 1)
        self.assertIn("PUSHED", r.stderr)
        self.assertEqual(self.events(), {})

    def test_a_missing_line_is_an_error_and_nothing_is_written(self):
        for word in (" TARGET ", " APPLIED app2 ", " RESULT ok "):
            promotion_records(self.d)
            log = "".join(line + "\n" for line in cat(os.path.join(self.d, "job-21.log")).splitlines() if word not in line)
            touch(os.path.join(self.d, "job-21.log"), log)
            r = self.promotion()
            self.assertEqual(r.returncode, 1, word)
            self.assertIn(word.split()[0], r.stderr, word)
            self.assertEqual(self.events(), {}, word)

    def test_the_commit_that_was_applied_is_the_commit_that_was_pushed(self):
        log = cat(os.path.join(self.d, "job-21.log")).replace("RESULT ok env=qa commit=" + PROMOTED, "RESULT ok env=qa commit=" + "e" * 40)
        touch(os.path.join(self.d, "job-21.log"), log)
        r = self.promotion()
        self.assertEqual(r.returncode, 1)
        self.assertIn("pushed", r.stderr)
        self.assertEqual(self.events(), {})

    def test_a_run_that_did_not_succeed_is_an_error(self):
        promotion_records(self.d, conclusion="failure")
        r = self.promotion()
        self.assertEqual(r.returncode, 1)
        self.assertIn("not completed/success", r.stderr)

    def test_two_runs_are_an_error_unless_one_is_named(self):
        run = {"workflow_runs": [{"id": 888, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": COMMIT}, {"id": 889, "run_attempt": 1, "status": "completed", "conclusion": "success", "head_sha": COMMIT}]}
        promotion_records(self.d, run=run)
        self.assertIn("more than one", self.promotion().stderr)
        self.assertEqual(self.promotion("--workflow-run", "888").returncode, 0)

    def test_only_dev_to_qa_and_qa_to_prod_are_promotions(self):
        for source, env in (("dev", "prod"), ("qa", "qa"), ("prod", "qa"), ("dev", "dev")):
            r = self.promotion(source=source, env=env)
            self.assertEqual(r.returncode, 2, (source, env))
            self.assertIn("dev -> qa and qa -> prod", r.stderr, (source, env))
        self.assertEqual(self.events(), {})
        self.assertEqual(self.promotion().returncode, 0)

    def test_the_output_validates_with_the_events_of_the_cluster_and_the_harness(self):
        self.assertEqual(self.promotion().returncode, 0)
        rows = [json.loads(line) for line in cat(os.path.join(self.d, "e.jsonl")).splitlines()]
        keep = [r for r in T.promotion_push() if r["event"] in ("clock_offset", "manual_action", "ready", "all_ready")]
        write(os.path.join(self.d, "all.jsonl"), keep + rows)
        self.assertEqual(E.validate_file(os.path.join(self.d, "all.jsonl"), complete=True), [])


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


    def render(self, rows, extra=None):
        tables = os.path.join(SCRIPTS, "..", "cd", "tests", "events_tables.py")
        if not os.path.exists(tables):
            self.skipTest("events_tables.py is part of the push repository only")
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "events.jsonl"), rows)
            for rel, text in (extra or {}).items():
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                touch(os.path.join(d, rel), text)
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

    @staticmethod
    def meanings(text):
        """interval -> its 'What it covers' cell, read from the markdown table of the intervals."""
        out = {}
        for line in text.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 4 and re.fullmatch(r"`\w+->\w+`", cells[0]):
                out[cells[0].strip("`")] = cells[3]
        return out

    def test_a_promotion_describes_each_of_its_intervals_as_a_promotion_and_not_as_a_first_deploy(self):
        rows = T.promotion_push()
        text = self.render(rows)
        got = self.meanings(text)
        for interval in (i["event"] for i in E.intervals(rows)):
            self.assertTrue(got.get(interval), f"no description for {interval}")
        self.assertNotIn("first deploy", text.lower())
        self.assertNotIn("build", text.lower())
        self.assertIn("the person's action: workflow_dispatch promote-apps", text)
        self.assertIn("promote-apps.yaml", got["manual_action->manifest_committed"])
        self.assertIn("push", got["manual_action->manifest_committed"])
        self.assertIn("commit", got["change_detected->apply_started"])
        self.assertIn("same job", got["manifest_committed->apply_started"])
        self.assertIn("promotion", got["manual_action->all_ready"])

    def test_a_first_deploy_keeps_its_descriptions_when_a_promotion_has_its_own(self):
        text = self.render(T.first_deploy_push(), extra={"state.csv": "what,value\nbase_commit,abc\n"})
        got = self.meanings(text)
        self.assertIn("Main and the cluster: the baseline, the change, the revert and the end state.", text)
        self.assertNotIn("the preparation, the promotion", text)
        self.assertTrue(got["manual_action->all_ready"].startswith("a first deploy"))

    def test_a_promotion_run_has_the_job_of_its_workflow_run_with_its_steps_and_a_caption_of_a_promotion(self):
        run = {"run_id": 77, "event": "workflow_dispatch", "conclusion": "success", "jobs": [{"name": "Promote all dev to qa", "started_utc": "2026-12-17T10:00:05Z", "completed_utc": "2026-12-17T10:00:45Z", "conclusion": "success"}]}
        extra = {"ci/run-promotion/run.json": json.dumps(run), "ci/run-promotion/job.log": StepSpansTest.LOG, "state.csv": "what,value\nbase_commit,abc\npreparation_commit,def\npromotion_commit,123\n"}
        text = self.render(T.promotion_push(), extra=extra)
        self.assertIn("The jobs of the real promotion workflow run (run 77, event `workflow_dispatch`, conclusion `success`)", text)
        self.assertIn("| Promote all dev to qa | 2026-12-17T10:00:05Z | 2026-12-17T10:00:45Z | 40 | success |", text)
        self.assertIn("Where the time of the job goes in the promotion run", text)
        self.assertIn("| Install pinned tools | 2026-12-17T10:03:11.500Z | 30.0 |", text)
        self.assertIn("the preparation, the promotion and the end state", text)
        self.assertNotIn("`deploy-apps`", text)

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
    ("a run that did not succeed is read", "push_events.py", 'if run.get("status") != "completed" or run.get("conclusion") not in accept:', "if False:"),
    ("two runs of a commit are accepted", "push_events.py", "if len(runs) > 1:", "if False:"),
    ("a log without RESULT ok is accepted", "push_events.py", "if commit is None:", "if False:"),
    ("the first attempt of a rerun is read", "push_events.py", 'attempt = run.get("run_attempt", 1)', "attempt = 1"),
    ("a step lasts only to its own last line", "push_events.py", "spans[i + 1][1] if i + 1 < len(spans) else b", "b"),
    ("the first line of a step is its last", "push_events.py", "span = spans.setdefault(parts[1], [m.group(1), m.group(1)])", "span = spans[parts[1]] = [m.group(1), m.group(1)]"),
    ("any step is taken for the named one", "push_events.py", 's["name"].startswith(step_prefix)', "True"),
    ("a job without times is accepted", "push_events.py", 'if not job.get(k) or not step.get(k):', "if False:"),
    ('a failed run is read without the flag', 'push_events.py', '("failure",) if failed else ("success",)', '("success",)'),
    ('a run that succeeded is read as a failed one', 'push_events.py', '("failure",) if failed else ("success",)', '("failure", "success") if failed else ("success",)'),
    ('a failed apply must have finished', 'push_events.py', '    if failed:\n        return last, commit\n', '    if False:\n        return last, commit\n'),
    ('the commit of an apply that did not finish is invented', 'push_events.py', '        if bot:\n            detail["commit"] = bot', '        if True:\n            detail["commit"] = bot'),
    ('--events writes everything', 'push_events.py', 'return [r for r in rows if only is None or r["event"] in only]', 'return rows'),
    ('--events accepts any name', 'push_events.py', '    if bad:\n        raise argparse.ArgumentTypeError', '    if False:\n        raise argparse.ArgumentTypeError'),
    ('the report is the last step that failed', 'push_events.py', 'min(failed, key=lambda f: f[0])', 'max(failed, key=lambda f: f[0])'),
    ('the report is the start of the step', 'push_events.py', '[(s["completed_at"], j, s) for j in jobs', '[(s["started_at"], j, s) for j in jobs'),
    ('a run that succeeded has a report', 'push_events.py', 'if run["conclusion"] == "success":', 'if False:'),
    ('a run that was cancelled is read for a report', 'push_events.py', 'find_run(repo, commit, workflow_run, event, ("success", "failure"))', 'find_run(repo, commit, workflow_run, event, ("success", "failure", "cancelled"))'),
    ('a job without a failed step is read as a step', 'push_events.py', '    if not failed:\n        raise Fail(f"the run {run[\'id\']} failed but no step', '    if False:\n        raise Fail(f"the run {run[\'id\']} failed but no step'),
    ('nothing to report is an error', 'push_events.py', '    except NotReported as e:', '    except KeyError as e:'),
    ('the report does not name its step', 'push_events.py', '"step": step["name"]})]', '"step": None})]'),
    ('the dispatch run is searched as a push', 'push_events.py', 'find_run(repo, commit, workflow_run, event, ("success", "failure"))', 'find_run(repo, commit, workflow_run, "push", ("success", "failure"))'),
    ('a promotion is read from the run of deploy-apps', 'push_events.py', 'find_run(repo, commit, workflow_run, "workflow_dispatch", ("success",), PROMOTE_WORKFLOW)', 'find_run(repo, commit, workflow_run, "workflow_dispatch", ("success",))'),
    ('a promotion is searched as a push', 'push_events.py', 'find_run(repo, commit, workflow_run, "workflow_dispatch", ("success",), PROMOTE_WORKFLOW)', 'find_run(repo, commit, workflow_run, "push", ("success",), PROMOTE_WORKFLOW)'),
    ('the job of a promotion is named after another input', 'push_events.py', 'PROMOTE_JOB.format(applications=applications, source=source, target=env)', 'PROMOTE_JOB.format(applications="all", source=source, target=env)'),
    ('a run that promoted nothing is read', 'push_events.py', '    if pushed is None:\n        raise Fail("the log of the promotion has no', '    if False:\n        raise Fail("the log of the promotion has no'),
    ('a promotion without a TARGET line is read', 'push_events.py', '    if target is None:\n        raise Fail("the log of the promotion has no TARGET', '    if False:\n        raise Fail("the log of the promotion has no TARGET'),
    ('an application that was not applied is read', 'push_events.py', '        if a not in last:\n            raise Fail(f"the log of the promotion has no APPLIED', '        if False:\n            raise Fail(f"the log of the promotion has no APPLIED'),
    ('a promotion whose apply did not finish is read', 'push_events.py', '    if result is None:\n        raise Fail("the log of the promotion has no', '    if False:\n        raise Fail("the log of the promotion has no'),
    ('the commit that was applied may be another one', 'push_events.py', '    if result != pushed[1]:', '    if False:'),
    ('the promotion takes the last TARGET line', 'push_events.py', 'if re.match(r"^TARGET \\S+ \\S+ ", text) and target is None:', 'if re.match(r"^TARGET \\S+ \\S+ ", text):'),
    ('the promotion takes the second PUSHED line', 'push_events.py', 'if p and pushed is None:', 'if p:'),
    ('apply_finished of a promotion is the first APPLIED line', 'push_events.py', '            last[a.group(1)] = (ts, text[:80])\n        r = re.match(r"^RESULT ok env=\\S+ commit=([0-9a-f]{40}) ", text)\n        if r:\n            result', '            last.setdefault(a.group(1), (ts, text[:80]))\n        r = re.match(r"^RESULT ok env=\\S+ commit=([0-9a-f]{40}) ", text)\n        if r:\n            result'),
    ('change_detected of a promotion is the start of the step', 'push_events.py', 'make("change_detected", "github-api", job_["started_at"], None, {})', 'make("change_detected", "github-api", step["started_at"], None, {})'),
    ('manifest_committed of a promotion is the end of the job', 'push_events.py', 'make("manifest_committed", "github-log", pushed_ts, None, {"commit": sha})', 'make("manifest_committed", "github-log", job_["completed_at"], None, {"commit": sha})'),
    ('apply_started of a promotion is the start of the step', 'push_events.py', 'make("apply_started", "github-log", target_ts, None, {"line": target_line})', 'make("apply_started", "github-log", step["started_at"], None, {"line": target_line})'),
    ('the events of a promotion name the dev environment', 'push_events.py', '        return E.make(run_id, scenario, "push", event, source_, E.from_github_ts(ts), env, app, dict(base, **detail))', '        return E.make(run_id, scenario, "push", event, source_, E.from_github_ts(ts), "dev", app, dict(base, **detail))'),
    ('manifest_committed of a promotion has no commit', 'push_events.py', '{"commit": sha})', '{})'),
    ('a promotion of dev to prod is read', 'push_events.py', 'PROMOTIONS = (("dev", "qa"), ("qa", "prod"))', 'PROMOTIONS = (("dev", "qa"), ("qa", "prod"), ("dev", "prod"))'),
    ('a promotion is not checked to be one', 'push_events.py', '    if a.cmd == "promotion" and (a.source, a.env) not in PROMOTIONS:', '    if False:'),
    ('the events of the faults are not in the new chains', 'events.py', '"bad-image": BAD_IMAGE,\n', ''),
]


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(T.run_self_test(DEFECTS, os.path.abspath(__file__), ("events.py", "push_events.py")))
    if "--report" in sys.argv:
        T.report(sys.argv[sys.argv.index("--report") + 1], sys.modules[__name__])
        sys.argv = [a for i, a in enumerate(sys.argv) if a != "--report" and (i == 0 or sys.argv[i - 1] != "--report")]
    unittest.main(verbosity=1)
