#!/usr/bin/env python3
"""Unit tests of scripts/promote/promote.py (spec 007): the promotion copies the image tags of the source overlay to the target overlay and nothing else.

Every test builds a throw-away repository in a temporary directory. Run: python3 scripts/promote/tests/test_promote.py [--report FILE] | --self-test
(--report writes the result of every case as JSON, the raw data of the evidence table; --self-test mutates a copy of the script one way at a time and requires
the tests to fail for every mutation: a test that cannot fail proves nothing).
"""
import hashlib
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("PROMOTE_SCRIPT", os.path.join(os.path.dirname(HERE), "promote.py"))

K = """apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
- ../../base
namespace: {app}-{env}
images:
{images}
patches:
- path: patches.yaml
"""
ENVS = ("dev", "qa", "prod")


def entry(name, tag, quote=False, comment=""):
    t = f'"{tag}"' if quote else tag
    return f"- name: {name}\n  newTag: {t}{comment}"


class Repo:
    def __init__(self, tmp):
        self.root = tmp

    def write(self, app, env, images, extra=""):
        d = os.path.join(self.root, "apps", app, "overlays", env)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "kustomization.yaml"), "w") as f:
            f.write(K.format(app=app, env=env, images="\n".join(images)) + extra)
        with open(os.path.join(d, "patches.yaml"), "w") as f:
            f.write("replicas: 1\n")

    def snapshot(self):
        out = {}
        for dp, _, fs in os.walk(self.root):
            for f in fs:
                p = os.path.join(dp, f)
                out[os.path.relpath(p, self.root)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
        return out

    def run(self, *args, env=None):
        e = dict(os.environ, **(env or {}))
        p = subprocess.run([sys.executable, SCRIPT, "--root", self.root, *args], capture_output=True, text=True, env=e)
        return p.returncode, p.stdout, p.stderr


def standard(repo):
    for e, (a1, a2) in {"dev": ("sha-1111111", "sha-3333333"), "qa": ("sha-2222222", "sha-4444444"), "prod": ("sha-2222222", "sha-4444444")}.items():
        repo.write("app1", e, [entry("ghcr.io/triplom/app1", a1)])
        repo.write("app2", e, [entry("ghcr.io/triplom/app2", a2)])
    # an application with two images (the PHP demo) and one without a qa overlay (a monitoring component)
    for e, (f, n) in {"dev": ("sha-aaaaaaa", "sha-bbbbbbb"), "qa": ("sha-ccccccc", "sha-ddddddd"), "prod": ("sha-ccccccc", "sha-ddddddd")}.items():
        repo.write("php-web-app", e, [entry("ghcr.io/triplom/php-web-app-fpm", f), entry("ghcr.io/triplom/php-web-app-nginx", n)])
    repo.write("prometheus", "dev", [entry("ghcr.io/triplom/prometheus", "sha-9999999")])


def tag_in(repo, app, env, image):
    t = open(os.path.join(repo.root, "apps", app, "overlays", env, "kustomization.yaml")).read()
    import re
    m = re.search(r"name: " + re.escape(image) + r"\n\s+newTag: \"?([^\"\s#]+)", t)
    return m.group(1) if m else None


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Repo(self._tmp.name)
        standard(self.repo)

    def tearDown(self):
        self._tmp.cleanup()


class Semantics(Base):
    def test_dev_to_qa_copies_the_tags_of_every_image_and_changes_nothing_else(self):
        before = self.repo.snapshot()
        rc, out, _ = self.repo.run("--from", "dev", "--to", "qa", "--all")
        self.assertEqual(rc, 0, out)
        after = self.repo.snapshot()
        changed = sorted(k for k in after if before.get(k) != after[k])
        self.assertEqual(changed, ["apps/app1/overlays/qa/kustomization.yaml", "apps/app2/overlays/qa/kustomization.yaml", "apps/php-web-app/overlays/qa/kustomization.yaml"])
        self.assertEqual(tag_in(self.repo, "app1", "qa", "ghcr.io/triplom/app1"), "sha-1111111")
        self.assertEqual(tag_in(self.repo, "php-web-app", "qa", "ghcr.io/triplom/php-web-app-fpm"), "sha-aaaaaaa")
        self.assertEqual(tag_in(self.repo, "php-web-app", "qa", "ghcr.io/triplom/php-web-app-nginx"), "sha-bbbbbbb")
        self.assertEqual(tag_in(self.repo, "app1", "prod", "ghcr.io/triplom/app1"), "sha-2222222")
        self.assertIn("CHANGE app1 ghcr.io/triplom/app1 sha-2222222 -> sha-1111111", out)

    def test_only_the_newTag_lines_differ(self):
        before = open(os.path.join(self.repo.root, "apps/app1/overlays/qa/kustomization.yaml")).read().splitlines()
        self.repo.run("--from", "dev", "--to", "qa", "--app", "app1")
        after = open(os.path.join(self.repo.root, "apps/app1/overlays/qa/kustomization.yaml")).read().splitlines()
        diff = [(a, b) for a, b in zip(before, after) if a != b]
        self.assertEqual(len(before), len(after))
        self.assertEqual(diff, [("  newTag: sha-2222222", "  newTag: sha-1111111")])

    def test_a_second_run_changes_nothing(self):
        self.repo.run("--from", "dev", "--to", "qa", "--all")
        before = self.repo.snapshot()
        rc, out, _ = self.repo.run("--from", "dev", "--to", "qa", "--all")
        self.assertEqual(rc, 0)
        self.assertEqual(self.repo.snapshot(), before)
        self.assertIn("RESULT nothing to promote", out)

    def test_one_application_only(self):
        self.repo.run("--from", "dev", "--to", "qa", "--app", "app2")
        self.assertEqual(tag_in(self.repo, "app2", "qa", "ghcr.io/triplom/app2"), "sha-3333333")
        self.assertEqual(tag_in(self.repo, "app1", "qa", "ghcr.io/triplom/app1"), "sha-2222222")

    def test_all_skips_applications_without_a_target_overlay(self):
        rc, out, _ = self.repo.run("--from", "dev", "--to", "qa", "--all")
        self.assertEqual(rc, 0)
        self.assertNotIn("prometheus", out.split("RESULT")[0])
        self.assertIn("apps=app1,app2,php-web-app", out)

    def test_quotes_and_comments_are_preserved(self):
        self.repo.write("app1", "qa", [entry("ghcr.io/triplom/app1", "sha-2222222", quote=True, comment="  # released 2026-12-01")])
        self.repo.run("--from", "dev", "--to", "qa", "--app", "app1")
        t = open(os.path.join(self.repo.root, "apps/app1/overlays/qa/kustomization.yaml")).read()
        self.assertIn('newTag: "sha-1111111"  # released 2026-12-01', t)

    def test_qa_to_prod(self):
        self.repo.run("--from", "dev", "--to", "qa", "--all")
        rc, out, _ = self.repo.run("--from", "qa", "--to", "prod", "--all")
        self.assertEqual(rc, 0, out)
        for env in ENVS:
            self.assertEqual(tag_in(self.repo, "app1", env, "ghcr.io/triplom/app1"), "sha-1111111")

    def test_dry_run_prints_the_changes_and_writes_nothing(self):
        before = self.repo.snapshot()
        rc, out, _ = self.repo.run("--from", "dev", "--to", "qa", "--all", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertEqual(self.repo.snapshot(), before)
        self.assertIn("CHANGE app1", out)


class Refusals(Base):
    def refuse(self, *args, word=None):
        before = self.repo.snapshot()
        rc, out, err = self.repo.run(*args)
        self.assertEqual(rc, 2, f"{args}: {out} {err}")
        self.assertEqual(self.repo.snapshot(), before, "a refusal must change nothing")
        if word:
            self.assertIn(word, err + out)

    def test_skipping_an_environment(self):
        self.refuse("--from", "dev", "--to", "prod", "--all", word="dev")

    def test_going_back(self):
        self.refuse("--from", "prod", "--to", "qa", "--all", word="prod")

    def test_the_same_environment(self):
        self.refuse("--from", "qa", "--to", "qa", "--all", word="qa")

    def test_unknown_environment(self):
        self.refuse("--from", "dev", "--to", "staging", "--all", word="staging")

    def test_no_application_selected(self):
        self.refuse("--from", "dev", "--to", "qa", word="--app")

    def test_unknown_application(self):
        self.refuse("--from", "dev", "--to", "qa", "--app", "nope", word="nope")

    def test_an_application_without_a_target_overlay_when_named(self):
        self.refuse("--from", "dev", "--to", "qa", "--app", "prometheus", word="prometheus")

    def test_mutable_source_tags(self):
        for bad in ("latest", "main-abc1234", "sha-ABCDEF1", "sha-abc", "v1.2.3", "sha-1234567890"):
            with self.subTest(tag=bad):
                self.repo.write("app1", "dev", [entry("ghcr.io/triplom/app1", bad)])
                self.refuse("--from", "dev", "--to", "qa", "--app", "app1", word=bad)

    def test_image_missing_in_the_target(self):
        self.repo.write("php-web-app", "qa", [entry("ghcr.io/triplom/php-web-app-fpm", "sha-ccccccc")])
        self.refuse("--from", "dev", "--to", "qa", "--app", "php-web-app", word="php-web-app-nginx")

    def test_digest_pinned_source(self):
        self.repo.write("app1", "dev", ["- name: ghcr.io/triplom/app1\n  digest: sha256:" + "a" * 64])
        self.refuse("--from", "dev", "--to", "qa", "--app", "app1", word="digest")

    def test_a_failure_in_the_second_application_changes_nothing(self):
        self.repo.write("app2", "dev", [entry("ghcr.io/triplom/app2", "latest")])
        self.refuse("--from", "dev", "--to", "qa", "--all", word="latest")
        self.assertEqual(tag_in(self.repo, "app1", "qa", "ghcr.io/triplom/app1"), "sha-2222222")


class FakeRegistry(http.server.BaseHTTPRequestHandler):
    known = {("triplom/app1", "sha-1111111"), ("triplom/app2", "sha-3333333")}

    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith("/token"):
            body = b'{"token": "t"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(405)
            self.end_headers()

    def do_HEAD(self):
        parts = self.path.split("/")  # /v2/triplom/app1/manifests/sha-...
        ok = len(parts) == 6 and (f"{parts[2]}/{parts[3]}", parts[5]) in self.known
        self.send_response(200 if ok else 404)
        self.end_headers()


class Registry(Base):
    def setUp(self):
        super().setUp()
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), FakeRegistry)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.env = {"PROMOTE_REGISTRY_URL": f"http://127.0.0.1:{self.srv.server_port}"}

    def tearDown(self):
        self.srv.shutdown()
        super().tearDown()

    def test_existing_tags_are_accepted(self):
        rc, out, err = self.repo.run("--from", "dev", "--to", "qa", "--app", "app1", "--app", "app2", "--verify-registry", env=self.env)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(tag_in(self.repo, "app2", "qa", "ghcr.io/triplom/app2"), "sha-3333333")

    def test_a_missing_tag_stops_everything_with_exit_1(self):
        before = self.repo.snapshot()
        rc, out, err = self.repo.run("--from", "dev", "--to", "qa", "--all", "--verify-registry", env=self.env)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("php-web-app-fpm", err + out)
        self.assertEqual(self.repo.snapshot(), before)

    def test_an_unreachable_registry_is_an_error_not_a_pass(self):
        rc, out, err = self.repo.run("--from", "dev", "--to", "qa", "--app", "app1", "--verify-registry", env={"PROMOTE_REGISTRY_URL": "http://127.0.0.1:9"})
        self.assertEqual(rc, 1, out + err)


class Interface(Base):
    def test_help_exits_0(self):
        rc, out, _ = self.repo.run("--help")
        self.assertEqual(rc, 0)
        self.assertIn("--verify-registry", out)

    def test_an_unknown_option_exits_2(self):
        rc, _, err = self.repo.run("--from", "dev", "--to", "qa", "--all", "--bogus")
        self.assertEqual(rc, 2)
        self.assertIn("bogus", err)


MUTATIONS = (
    ("a promotion may skip qa", 'ALLOWED = (("dev", "qa"), ("qa", "prod"))', 'ALLOWED = (("dev", "qa"), ("qa", "prod"), ("dev", "prod"))'),
    ("mutable tags are promoted", 'TAG = re.compile(r"^sha-[0-9a-f]{7}$")', 'TAG = re.compile(r".*")'),
    ("--dry-run writes", "if not a.dry_run:", "if True:"),
    ("quotes and indentation are lost", 'lambda m: m.group(1) + c["new"]', 'lambda m: "newTag: " + c["new"]'),
    ("an image missing in the target is ignored", 'if ti is None or ti["tag"] is None:', "if False:"),
    ("the registry is not asked", 'missing = [c for c in changes if not registry_has(c["image"], c["new"])]', "missing = []"),
    ("an unreachable registry counts as a pass", 'raise CheckFailed(f"{image}:{tag}: the registry could not be asked ({e})")', "return True"),
    ("an unchanged tag is reported as a change", 'if ti["tag"] != im["tag"]:', "if True:"),
)


def self_test():
    failed = 0
    with open(SCRIPT, encoding="utf-8") as f:
        original = f.read()
    for name, old, new in MUTATIONS:
        if original.count(old) != 1:
            print(f"FAIL self-test: cannot apply the mutation '{name}' (pattern found {original.count(old)} times)")
            failed = 1
            continue
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "promote.py")
            with open(p, "w", encoding="utf-8") as f:
                f.write(original.replace(old, new))
            r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, env=dict(os.environ, PROMOTE_SCRIPT=p))
        if r.returncode == 0:
            print(f"FAIL self-test: the tests did not catch '{name}'")
            failed = 1
        else:
            print(f"ok   self-test: '{name}' is caught")
    return failed


def main():
    if "--self-test" in sys.argv:
        return self_test()
    report = None
    if "--report" in sys.argv:
        i = sys.argv.index("--report")
        report = sys.argv[i + 1]
        del sys.argv[i:i + 2]
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    tests = list(_iter(suite))  # a suite empties itself while it runs
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    if report:
        failed = {getattr(t, "test_case", t).id() for t, _ in res.failures + res.errors}
        cases = [{"case": f"{t.__class__.__name__}.{t._testMethodName}", "doc": (getattr(t, t._testMethodName).__doc__ or "").strip(), "result": "FAIL" if t.id() in failed else "ok"} for t in tests]
        json.dump({"tests": res.testsRun, "failures": len(res.failures), "errors": len(res.errors), "cases": cases}, open(report, "w"), indent=1)
    return 0 if res.wasSuccessful() else 1


def _iter(s):
    for x in s:
        if isinstance(x, unittest.TestSuite):
            yield from _iter(x)
        else:
            yield x


if __name__ == "__main__":
    sys.exit(main())
