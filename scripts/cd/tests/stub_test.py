#!/usr/bin/env python3
"""Stub test of scripts/cd/apply-env.sh and scripts/cd/promote-apply.sh (spec 005): the scripts run for real, with the REAL kustomize and the real manifests of this
repository in a temporary clone, a LOCAL bare repository as `origin`, a fake `kubectl` that logs every call and a fake registry check. No cluster, no GitHub, no
network. What it proves: the order of the calls (nothing is applied before everything is validated), every refusal happens before any call to a cluster, every
failure fails the job, only a clean published commit is applied, a promotion is committed and pushed before it is applied, and a failed apply after the push is
recovered by a re-run.

usage: stub_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the scripts one way at a time and requires the tests to fail for each defect)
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
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
CD = os.environ.get("CD_SCRIPTS", os.path.join(REPO, "scripts", "cd"))
KUSTOMIZE = shutil.which("kustomize", path=os.path.join(REPO, ".tools", "bin") + os.pathsep + os.environ["PATH"])

FAKE_KUBECTL = r'''#!/usr/bin/env python3
import json, os, re, sys
args = sys.argv[1:]
state = os.environ["FAKE_DIR"]
log = open(os.path.join(state, "calls.log"), "a")
env = os.environ
def say(*a): print(*a)
def fail(msg, rc=1):
    print(msg, file=sys.stderr); log.write("  -> exit %d\n" % rc); sys.exit(rc)
a = list(args)
kc = None
default_ns = ""
while a and (a[0].startswith("--kubeconfig") or a[0].startswith("--request-timeout")):
    if a[0] == "--kubeconfig": kc = a[1]; a = a[2:]
    else: a = a[1:]
log.write(" ".join(args) + "\n"); log.flush()
if "-n" in a and a[:1] == ["apply"]: default_ns = a[a.index("-n") + 1]
fail_mode = env.get("FAKE_FAIL", "")
def docs(text):
    out = []
    for d in re.split(r"^---\s*$", text, flags=re.M):
        if not d.strip(): continue
        kind = re.search(r"^kind: (\S+)", d, re.M)
        name = re.search(r"^metadata:\n(?:  .*\n)*?  name: (\S+)", d, re.M)
        ns = re.search(r"^metadata:\n(?:  .*\n)*?  namespace: (\S+)", d, re.M)
        images = re.findall(r"^\s+image: (\S+)", d, re.M)
        sel = re.search(r"^  selector:\n    matchLabels:\n((?:      .*\n)+)", d, re.M)
        labels = dict(l.strip().split(": ", 1) for l in sel.group(1).splitlines()) if sel else {}
        out.append({"kind": kind.group(1) if kind else "", "name": name.group(1) if name else "", "namespace": ns.group(1) if ns else default_ns, "images": images, "labels": labels, "raw": d})
    return out
if a[:3] == ["config", "view", "--minify"]:
    if "name" in a[-1]: say(env.get("FAKE_CLUSTER", "kind-%s-cluster" % env["FAKE_ENV"]))
    else: say(env.get("FAKE_SERVER", "https://127.0.0.1:6443"))
    sys.exit(0)
if a[:2] == ["get", "--raw"]:
    if fail_mode == "unreachable": fail("Unable to connect to the server: tls: failed to verify certificate: x509: certificate signed by unknown authority")
    say("ok"); sys.exit(0)
if a[:1] == ["apply"] and "--dry-run=client" in a:
    text = sys.stdin.read()
    if fail_mode == "client": fail('error: error validating data: ValidationError(Deployment.spec): unknown field "bogus"')
    if fail_mode == "crd": fail('error: resource mapping not found for name: "app1" namespace: "" from "STDIN": no matches for kind "ServiceMonitor" in version "monitoring.coreos.com/v1"')
    sys.exit(0)
if a[:2] == ["get", "namespace"]:
    names = open(os.path.join(state, "namespaces")).read().split() if os.path.exists(os.path.join(state, "namespaces")) else []
    if a[2] in names: say("namespace/" + a[2]); sys.exit(0)
    fail('Error from server (NotFound): namespaces "%s" not found' % a[2])
if a[:2] == ["create", "namespace"]:
    open(os.path.join(state, "namespaces"), "a").write(a[2] + "\n"); say("namespace/%s created" % a[2]); sys.exit(0)
if a[:1] == ["apply"] and "--dry-run=server" in a:
    text = sys.stdin.read()
    if fail_mode == "server": fail('Error from server: admission webhook "validate.example" denied the request: replicas must not be negative')
    if fail_mode == "server-app2" and "name: app2" in text: fail("Error from server: invalid: app2")
    items = [{"apiVersion": "v1", "kind": d["kind"], "metadata": {"name": d["name"], "namespace": d["namespace"]},
              "spec": {"selector": {"matchLabels": d["labels"]}, "template": {"spec": {"containers": [{"image": i} for i in d["images"]]}}}} for d in docs(text)]
    say(json.dumps({"apiVersion": "v1", "kind": "List", "items": items})); sys.exit(0)
if a[:1] == ["apply"] and "--server-side" in a:
    text = sys.stdin.read()
    if fail_mode == "apply": fail("error: failed to apply: the server is unavailable")
    for d in docs(text): say("%s/%s serverside-applied" % (d["kind"].lower(), d["name"]))
    open(os.path.join(state, "applied"), "a").write(text); sys.exit(0)
if a[:2] == ["rollout", "status"]:
    if fail_mode == "rollout": fail('error: deployment "%s" exceeded its progress deadline' % a[2].split("/")[-1])
    say("%s successfully rolled out" % a[2]); sys.exit(0)
if a[:2] == ["get", "pods"]:
    digests = json.loads(env.get("FAKE_DIGESTS", "{}"))
    sel = a[a.index("-l") + 1] if "-l" in a else ""
    items = []
    for ref, dig in digests.items():
        name = ref.rsplit("/", 1)[-1].split(":")[0]
        if sel == "" or name in sel or sel.split("=")[-1] in name:
            items.append({"metadata": {"name": name + "-x", "deletionTimestamp": None}, "status": {"phase": "Running", "containerStatuses": [{"ready": True, "image": ref, "imageID": ref.split(":")[0] + "@" + dig}]}})
    say(json.dumps({"items": items})); sys.exit(0)
fail("fake kubectl: unexpected call: " + " ".join(args), 99)
'''

FAKE_REGISTRY = '''#!/usr/bin/env bash
# fake scripts/images/registry-exists.sh: image tag -> digest, or "not found" for the tags in FAKE_MISSING_TAGS
case ",${FAKE_MISSING_TAGS:-}," in *,"$2",*) echo "ERROR: $1:$2 not found" >&2; exit 1 ;; esac
echo "sha256:$(printf '%s' "$1$2" | sha256sum | cut -c1-64)"
'''

OVERLAY = "apps/{app}/overlays/{env}/kustomization.yaml"


def run(cmd, cwd, env=None, check=True):
    e = dict(os.environ, **(env or {}))
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=e)
    if check and p.returncode != 0:
        raise RuntimeError(f"{cmd}: {p.stderr}")
    return p


def git(cwd, *args, check=True):
    return run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *args], cwd, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}, check).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.origin, self.clone, self.bin, self.fake = (os.path.join(t, d) for d in ("origin.git", "clone", "bin", "fake"))
        for d in (self.bin, self.fake):
            os.makedirs(d)
        self.kubeconfig = os.path.join(t, "dev-cluster.kubeconfig")
        open(self.kubeconfig, "w").write("apiVersion: v1\nkind: Config\n")
        for name, body in (("kubectl", FAKE_KUBECTL), ("registry-exists.sh", FAKE_REGISTRY)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(body)
            os.chmod(p, 0o755)
        os.symlink(KUSTOMIZE, os.path.join(self.bin, "kustomize"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        os.makedirs(self.clone)
        git(self.clone, "init", "-q", "-b", "main")
        for d in ("apps", "scripts/images/images.tsv", "scripts/promote/promote.py"):
            src = os.path.join(REPO, d)
            dst = os.path.join(self.clone, d)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, dst)
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "base")
        git(self.clone, "remote", "add", "origin", self.origin)
        git(self.clone, "push", "-q", "origin", "main")
        git(self.clone, "fetch", "-q", "origin")
        self.head = git(self.clone, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **kw):
        e = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_DIR": self.fake, "FAKE_ENV": "dev", "CD_REGISTRY_EXISTS": os.path.join(self.bin, "registry-exists.sh"),
             "HOME": self.tmp.name, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "KUBECONFIG": "/nonexistent"}
        e.update({k: v for k, v in kw.items()})
        return e

    def apply(self, *args, env=None, cwd=None, script="apply-env.sh"):
        a = list(args) or ["--env", "dev", "--all"]
        if "--kubeconfig" not in a:
            a += ["--kubeconfig", self.kubeconfig]
        p = subprocess.run(["bash", os.path.join(CD, script), *a], cwd=cwd or self.clone, capture_output=True, text=True, env={**os.environ, **self.env(**(env or {}))})
        return p.returncode, p.stdout, p.stderr

    def calls(self):
        p = os.path.join(self.fake, "calls.log")
        return [l for l in open(p).read().splitlines() if not l.startswith("  ->")] if os.path.exists(p) else []

    def idx(self, calls, needle, start=0):
        for i in range(start, len(calls)):
            if needle in calls[i]:
                return i
        return -1

    def set_tag(self, app, env, tag, push=True):
        p = os.path.join(self.clone, OVERLAY.format(app=app, env=env))
        t = open(p).read()
        open(p, "w").write(re.sub(r"(newTag:\s*)\S+", lambda m: m.group(1) + tag, t))
        git(self.clone, "commit", "-q", "-am", f"{app} {env} {tag}")
        if push:
            git(self.clone, "push", "-q", "origin", "main")
            git(self.clone, "fetch", "-q", "origin")


class Apply(Base):
    def test_the_order_of_the_calls(self):
        rc, out, err = self.apply()
        self.assertEqual(rc, 0, out + err)
        c = self.calls()
        order = [self.idx(c, n) for n in ("get --raw /readyz", "--dry-run=client --validate=strict", "get namespace", "create namespace", "--server-side --dry-run=server", "--server-side --field-manager=push-cd", "rollout status")]
        self.assertTrue(all(i >= 0 for i in order), c)
        self.assertEqual(order, sorted(order), "the stages must come in this order")
        self.assertEqual(len([x for x in c if "rollout status" in x]), 4, "every workload of app1, app2 and php-web-app (two) is waited for")
        self.assertIn(f"COMMIT {self.head}", out)

    def test_every_call_names_the_kubeconfig_file(self):
        self.apply()
        for l in self.calls():
            self.assertIn(f"--kubeconfig {self.kubeconfig}", l, l)
        self.assertNotIn("use-context", "\n".join(self.calls()))

    def test_namespaces_are_created_only_when_missing(self):
        open(os.path.join(self.fake, "namespaces"), "w").write("app1-dev\n")
        self.apply()
        created = [l for l in self.calls() if "create namespace" in l]
        self.assertEqual(sorted(l.split()[-1] for l in created), ["app2-dev", "php-web-app-dev"])

    def test_one_application_only(self):
        rc, out, err = self.apply("--env", "dev", "--app", "app2")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len([x for x in self.calls() if "rollout status" in x]), 1)

    def test_nothing_is_applied_before_every_application_is_validated(self):
        rc, out, err = self.apply(env={"FAKE_FAIL": "server-app2"})
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.idx(self.calls(), "--server-side --field-manager=push-cd"), -1, "app1 must not be applied when app2 is invalid")

    def test_the_digest_of_the_running_image_is_checked(self):
        images = [{"name": n, "ref": f"ghcr.io/triplom/{n}:{t}", "tag": t, "digest": "sha256:" + d * 64}
                  for n, t, d in (("app2", self.tag("app2"), "a"),)]
        path = os.path.join(self.tmp.name, "images.json")
        json.dump(images, open(path, "w"))
        ok = {images[0]["ref"]: "sha256:" + "a" * 64}
        rc, out, err = self.apply("--env", "dev", "--app", "app2", "--images", path, env={"FAKE_DIGESTS": json.dumps(ok)})
        self.assertEqual(rc, 0, out + err)
        bad = {images[0]["ref"]: "sha256:" + "b" * 64}
        rc, out, err = self.apply("--env", "dev", "--app", "app2", "--images", path, env={"FAKE_DIGESTS": json.dumps(bad)})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("digest", err)

    def tag(self, app, env="dev"):
        return re.search(r"newTag:\s*(\S+)", open(os.path.join(self.clone, OVERLAY.format(app=app, env=env))).read()).group(1)


class Refusals(Base):
    def refuse(self, *args, word, env=None, setup=None):
        if setup:
            setup()
        rc, out, err = self.apply(*args, env=env)
        self.assertEqual(rc, 2, out + err)
        self.assertIn(word, out + err)
        cluster = [l for l in self.calls() if any(x in l for x in ("get --raw", "apply", "create namespace", "rollout"))]
        self.assertEqual(cluster, [], "a refusal must come before any call to a cluster")

    def test_a_dirty_tree(self):
        self.refuse(word="not clean", setup=lambda: open(os.path.join(self.clone, "apps/app1/base/service.yaml"), "a").write("# dirty\n"))

    def test_a_commit_that_is_not_published(self):
        def local_commit():
            self.set_tag("app2", "dev", "sha-1234567", push=False)
        self.refuse(word="not on origin/main", setup=local_commit)

    def test_a_branch_that_does_not_exist(self):
        self.refuse("--env", "dev", "--all", "--branch", "nope", word="nope")

    def test_mutable_tags_are_refused_before_any_cluster_call(self):
        for bad in ("latest", "main-abc1234", "sha-ABCDEF1", "v1.2.3"):
            with self.subTest(tag=bad):
                self.set_tag("app1", "dev", bad)
                self.refuse(word=bad)
                self.set_tag("app1", "dev", "sha-9d2ac38")
                open(os.path.join(self.fake, "calls.log"), "w").close()

    def test_an_image_that_is_not_in_the_list(self):
        def other():
            p = os.path.join(self.clone, OVERLAY.format(app="app1", env="dev"))
            text = open(p).read().replace("- name: ghcr.io/triplom/app1\n", "- name: ghcr.io/triplom/app1\n  newName: ghcr.io/triplom/stranger\n")
            open(p, "w").write(text)
            git(self.clone, "commit", "-q", "-am", "stranger")
            git(self.clone, "push", "-q", "origin", "main")
            git(self.clone, "fetch", "-q", "origin")
        self.refuse(word="stranger", setup=other)

    def test_the_kubeconfig_of_another_environment(self):
        self.refuse("--env", "qa", "--all", word="kind-qa-cluster", env={"FAKE_ENV": "dev"})

    def test_a_server_that_is_not_loopback(self):
        self.refuse(word="loopback", env={"FAKE_SERVER": "https://example.invalid:6443"})

    def test_a_kubeconfig_that_is_not_readable(self):
        self.refuse("--env", "dev", "--all", "--kubeconfig", os.path.join(self.tmp.name, "absent.kubeconfig"), word="absent.kubeconfig")

    def test_usage(self):
        self.refuse("--env", "staging", "--all", word="staging")
        self.refuse("--env", "dev", word="--app")
        self.refuse("--env", "dev", "--app", "nope", word="nope")
        self.refuse("--env", "dev", "--app", "app1", "--all", word="--app")
        self.refuse("--env", "dev", "--all", "--rollout-timeout", "soon", word="--rollout-timeout")


class Failures(Base):
    def fails(self, mode, word, *args):
        rc, out, err = self.apply(*args, env={"FAKE_FAIL": mode})
        self.assertEqual(rc, 1, out + err)
        self.assertIn(word, out + err)
        if mode != "rollout":
            self.assertEqual(self.idx(self.calls(), "--server-side --field-manager=push-cd"), -1, "nothing may be applied when a step before the apply fails")
        return out + err

    def test_an_unreachable_or_stale_cluster(self):
        self.fails("unreachable", "x509")

    def test_an_invalid_manifest_fails_the_client_dry_run(self):
        self.fails("client", "unknown field")

    def test_a_rejected_manifest_fails_the_server_dry_run(self):
        self.fails("server", "admission webhook")

    def test_a_missing_crd_names_the_kind(self):
        self.fails("crd", "ServiceMonitor")

    def test_a_rollout_that_does_not_finish_fails_the_job(self):
        msg = self.fails("rollout", "exceeded its progress deadline")
        self.assertIn("rollout", msg)

    def test_a_tag_that_is_not_in_the_registry(self):
        rc, out, err = self.apply("--env", "dev", "--all", "--verify-registry", env={"FAKE_MISSING_TAGS": "sha-2b010fa"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("sha-2b010fa", out + err)
        self.assertEqual([l for l in self.calls() if "apply" in l or "create namespace" in l], [], "nothing is applied or created when a tag is missing")


class Promote(Base):
    def older_qa(self):
        for app, tag in (("app1", "sha-0000001"), ("app2", "sha-0000002")):
            self.set_tag(app, "qa", tag)

    def promote(self, *args, env=None):
        a = list(args) or ["--from", "dev", "--to", "qa", "--all"]
        a += ["--kubeconfig", self.kubeconfig]
        p = subprocess.run(["bash", os.path.join(CD, "promote-apply.sh"), *a], cwd=self.clone, capture_output=True, text=True, env={**os.environ, **self.env(**{"FAKE_ENV": "qa", **(env or {})})})
        return p.returncode, p.stdout, p.stderr

    def origin_head(self):
        return git(self.origin, "rev-parse", "main")

    def test_commit_then_push_then_apply(self):
        self.older_qa()
        before = self.origin_head()
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, out + err)
        after = self.origin_head()
        self.assertNotEqual(before, after)
        files = git(self.origin, "diff", "--name-only", before, after).split()
        self.assertEqual(files, ["apps/app1/overlays/qa/kustomization.yaml", "apps/app2/overlays/qa/kustomization.yaml"])
        self.assertNotIn("[skip ci]", git(self.origin, "log", "-1", "--format=%B", "main"))
        self.assertLess(out.index("PUSHED"), out.index(f"COMMIT {after}"), "the commit is pushed before it is applied, and the commit applied is the pushed one")
        self.assertGreaterEqual(self.idx(self.calls(), "--server-side --field-manager=push-cd"), 0)

    def test_the_applied_manifests_are_those_of_the_commit(self):
        self.older_qa()
        self.promote()
        applied = open(os.path.join(self.fake, "applied")).read()
        self.assertIn("namespace: app1-qa", applied)
        self.assertNotIn("sha-0000001", applied)

    def qa_as_dev(self):
        """qa on the tags of dev in the clone, whatever the repository holds: the experiment of spec 013e commits a qa that lags (one release behind on one application) to main, and a test that
        assumed 'qa equals dev' turned red on that commit."""
        for app in sorted(os.listdir(os.path.join(self.clone, "apps"))):
            dev, qa = (re.search(r"newTag:\s*(\S+)", open(os.path.join(self.clone, OVERLAY.format(app=app, env=env))).read()).group(1) for env in ("dev", "qa"))
            if dev != qa:
                self.set_tag(app, "qa", dev)

    def test_a_qa_that_lags_on_one_application_is_one_commit_of_one_file(self):
        self.qa_as_dev()
        self.set_tag("app2", "qa", "sha-0000002")
        before = self.origin_head()
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, out + err)
        after = self.origin_head()
        self.assertNotEqual(before, after)
        self.assertEqual(git(self.origin, "diff", "--name-only", before, after).split(), ["apps/app2/overlays/qa/kustomization.yaml"])
        self.assertEqual(git(self.origin, "diff", "--numstat", before, after).split()[:2], ["1", "1"])

    def test_nothing_to_promote_still_applies(self):
        self.qa_as_dev()
        before = self.origin_head()
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.origin_head(), before, "no commit")
        self.assertIn("nothing to promote", out)
        self.assertGreaterEqual(self.idx(self.calls(), "--server-side --field-manager=push-cd"), 0, "the apply still runs")

    def test_a_refused_promotion_changes_nothing(self):
        before = self.origin_head()
        for args in (["--from", "dev", "--to", "prod", "--all"], ["--from", "qa", "--to", "dev", "--all"]):
            rc, out, err = self.promote(*args)
            self.assertEqual(rc, 2, out + err)
        self.set_tag("app1", "dev", "latest")
        before = self.origin_head()
        rc, out, err = self.promote()
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.origin_head(), before)
        self.assertEqual([l for l in self.calls() if "apply" in l or "get --raw" in l], [])

    def test_a_failed_apply_after_the_push_leaves_git_ahead_and_a_rerun_converges(self):
        self.older_qa()
        rc, out, err = self.promote(env={"FAKE_FAIL": "apply"})
        self.assertEqual(rc, 1, out + err)
        pushed = self.origin_head()
        self.assertIn("PUSHED", out)
        self.assertIn("Git is ahead of the cluster", out + err)
        open(os.path.join(self.fake, "calls.log"), "w").close()
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.origin_head(), pushed, "the re-run makes no new commit")
        self.assertIn("nothing to promote", out)
        self.assertGreaterEqual(self.idx(self.calls(), "--server-side --field-manager=push-cd"), 0)

    def test_a_commit_that_landed_on_main_meanwhile_is_rebased_over(self):
        self.older_qa()
        other = os.path.join(self.tmp.name, "other")
        subprocess.run(["git", "clone", "-q", self.origin, other], check=True)
        open(os.path.join(other, "NOTE.md"), "w").write("x")
        git(other, "add", "NOTE.md")
        git(other, "commit", "-q", "-m", "meanwhile")
        git(other, "push", "-q", "origin", "main")
        rc, out, err = self.promote()
        self.assertEqual(rc, 0, out + err)
        log = git(self.origin, "log", "--format=%s", "-3").splitlines()
        self.assertTrue(log[0].startswith("promote"), log)
        self.assertEqual(log[1], "meanwhile")

    def test_the_applications_option_of_the_workflow(self):
        self.older_qa()
        rc, out, err = self.promote("--from", "dev", "--to", "qa", "--applications", "app2")
        self.assertEqual(rc, 0, out + err)
        files = git(self.origin, "diff", "--name-only", "HEAD~1", "HEAD").split()
        self.assertEqual(files, ["apps/app2/overlays/qa/kustomization.yaml"], "only the named application is promoted")
        self.assertEqual(len([x for x in self.calls() if "rollout status" in x]), 1, "and only it is applied")
        for bad in ("all,app1", "app1;id", "App1", ""):
            rc, out, err = self.promote("--from", "dev", "--to", "qa", "--applications", bad)
            self.assertEqual(rc, 2, f"{bad!r}: {out}{err}")

    def test_the_target_cluster_is_checked_after_the_commit_is_not_made_for_the_wrong_one(self):
        self.older_qa()
        before = self.origin_head()
        rc, out, err = self.promote(env={"FAKE_ENV": "dev"})
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.origin_head(), before, "no commit is made when the kubeconfig is not the target's")


MUTATIONS = (
    ("a dirty tree is applied", 'git status --porcelain --untracked-files=no', 'git status --porcelain --untracked-files=no -- nothing-matches-this'),
    ("a commit that is not published is applied", 'git merge-base --is-ancestor HEAD "origin/${BRANCH}"', 'true'),
    ("a mutable tag is accepted", 'sha-[0-9a-f]{7}', '.*'),
    ("an application is applied before the others are validated", '# PHASE_A_END', 'kc apply --server-side --field-manager=push-cd --force-conflicts -f - <"${WORK}/${app}.yaml" >/dev/null'),
    ("the rollout failure is swallowed", '--timeout="${ROLLOUT_TIMEOUT}s" ||', '--timeout="${ROLLOUT_TIMEOUT}s" || true ||'),
    ("the cluster identity is not checked", 'kind-${ENV_NAME}-cluster', '${CLUSTER_NAME}'),
    ("the registry is not asked", '--verify-registry) VERIFY=1', '--verify-registry) VERIFY=0'),
    ("the promotion commit is not pushed", 'git push -q origin "HEAD:refs/heads/${BRANCH}"', 'true'),
    ("a promotion commit carries [skip ci]", 'commit -q -m "${MSG}"', 'commit -q -m "${MSG} [skip ci]"'),
)


def self_test():
    failed = 0
    for name, old, new in MUTATIONS:
        found = False
        with tempfile.TemporaryDirectory() as d:
            for f in ("lib.sh", "apply-env.sh", "promote-apply.sh"):
                src = os.path.join(CD, f)
                if not os.path.exists(src):
                    continue
                t = open(src).read()
                if old in t:
                    found = True
                    t = t.replace(old, new)
                open(os.path.join(d, f), "w").write(t)
            if not found:
                print(f"FAIL self-test: cannot apply the defect '{name}' (pattern not found)")
                failed = 1
                continue
            r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, env=dict(os.environ, CD_SCRIPTS=d))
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
    tests = list(_iter(suite))
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    if report:
        bad = {getattr(t, "test_case", t).id() for t, _ in res.failures + res.errors}
        json.dump({"tests": res.testsRun, "failures": len(res.failures), "errors": len(res.errors),
                   "cases": [{"case": f"{t.__class__.__name__}.{t._testMethodName}", "result": "FAIL" if t.id() in bad else "ok"} for t in tests]}, open(report, "w"), indent=1)
    return 0 if res.wasSuccessful() else 1


def _iter(s):
    for x in s:
        if isinstance(x, unittest.TestSuite):
            yield from _iter(x)
        else:
            yield x


if __name__ == "__main__":
    sys.exit(main())
