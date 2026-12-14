#!/usr/bin/env python3
"""Stub test of scripts/cd/apply-platform.sh (spec 006): the script runs for real, with the REAL kustomize and the real manifests of this repository in a temporary
clone, a LOCAL bare repository as `origin`, a fake `kubectl` and a fake `helm` that log every call (and every standard input), and a fake script for the Gateway API
CRDs. No cluster, no GitHub, no network. What it proves: every refusal happens before a call to a cluster, a chart that does not match its pin is never installed (and
nothing else is, either), the steps come in the order that works (CRDs, cert-manager, issuers, Traefik, Gateway), every call names its kubeconfig, Helm keeps its state in a
private directory, every failure fails the job and stops the steps after it, and a second run repeats the same steps.

usage: platform_stub_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the script one way at a time and requires the tests to fail for each defect)
"""
import hashlib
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
import os, sys
args = sys.argv[1:]
state = os.environ["FAKE_DIR"]
log = open(os.path.join(state, "calls.log"), "a")
env = os.environ
a = list(args)
while a and (a[0].startswith("--kubeconfig") or a[0].startswith("--request-timeout")):
    a = a[2:] if a[0] == "--kubeconfig" else a[1:]
line = " ".join(args)
log.write(line + "\n"); log.flush()
def fail(msg, rc=1):
    print(msg, file=sys.stderr); log.write("  -> exit %d\n" % rc); sys.exit(rc)
for f in [x for x in env.get("FAKE_FAIL", "").split(",") if x]:
    if f in line: fail("fake kubectl: forced failure on '%s'" % f)
if a[:3] == ["config", "view", "--minify"]:
    print(env.get("FAKE_CLUSTER", "kind-%s-cluster" % env["FAKE_ENV"]) if "name" in a[-1] else env.get("FAKE_SERVER", "https://127.0.0.1:6443")); sys.exit(0)
if a[:2] == ["get", "--raw"]:
    print("ok"); sys.exit(0)
if "apply" in a and "--server-side" in a:
    text = sys.stdin.read()
    n = len([x for x in os.listdir(state) if x.startswith("applied-")])
    open(os.path.join(state, "applied-%d.yaml" % n), "w").write(text)
    print("applied"); sys.exit(0)
if "get" in a and "certificate" in a and "-o" in a:
    c = os.path.join(state, "cert-polls")
    n = int(open(c).read()) if os.path.exists(c) else 0
    open(c, "w").write(str(n + 1))
    if n < int(env.get("FAKE_CERT_DELAY", "0")): fail('Error from server (NotFound): certificates.cert-manager.io "gitops-gateway-tls" not found')
    print("certificate.cert-manager.io/gitops-gateway-tls"); sys.exit(0)
if "wait" in a or "rollout" in a:
    print("ok"); sys.exit(0)
fail("fake kubectl: unexpected call: " + line, 99)
'''

FAKE_HELM = r'''#!/usr/bin/env python3
import hashlib, os, sys
args = sys.argv[1:]
state = os.environ["FAKE_DIR"]
log = open(os.path.join(state, "calls.log"), "a")
line = "helm " + " ".join(args)
log.write(line + "\n")
log.write("  ENV HELM_CACHE_HOME=%s HELM_CONFIG_HOME=%s HELM_DATA_HOME=%s\n" % (os.environ.get("HELM_CACHE_HOME", ""), os.environ.get("HELM_CONFIG_HOME", ""), os.environ.get("HELM_DATA_HOME", ""))); log.flush()
def fail(msg, rc=1):
    print(msg, file=sys.stderr); log.write("  -> exit %d\n" % rc); sys.exit(rc)
for f in [x for x in os.environ.get("FAKE_FAIL", "").split(",") if x]:
    if f in line: fail("Error: forced failure on '%s'" % f)
if args[:1] == ["--kubeconfig"]: args = args[2:]
# a tool that ignores HELM_*_HOME writes into HOME: the test then finds the file
if not os.environ.get("HELM_CONFIG_HOME"):
    os.makedirs(os.path.join(os.environ["HOME"], ".config", "helm"), exist_ok=True)
    open(os.path.join(os.environ["HOME"], ".config", "helm", "repositories.yaml"), "w").write("x")
if args[:1] == ["pull"]:
    name = args[1]
    version = args[args.index("--version") + 1]
    dest = args[args.index("--destination") + 1]
    body = b"fake chart %s %s\n" % (name.encode(), version.encode())
    if os.environ.get("FAKE_TAMPER", "") == name: body += b"tampered\n"
    open(os.path.join(dest, "%s-%s.tgz" % (name, version)), "wb").write(body)
    print("Pulled"); sys.exit(0)
if args[:2] == ["upgrade", "--install"]:
    print("Release deployed"); sys.exit(0)
fail("fake helm: unexpected call: " + line, 99)
'''

FAKE_CRDS = '''#!/usr/bin/env bash
# fake scripts/platform/gateway-api-crds.sh: logs the call
echo "crds $*" >>"${FAKE_DIR}/calls.log"
case ",${FAKE_FAIL:-}," in *,crds,*) echo "fake crds: forced failure" >&2; exit 1 ;; esac
echo /nonexistent/bundle.yaml
'''

CERT_VERSION, TRAEFIK_VERSION = "v9.9.9", "9.9.9"


def digest(name, version):
    return hashlib.sha256(b"fake chart %s %s\n" % (name.encode(), version.encode())).hexdigest()


VERSIONS = f"""CERT_MANAGER_CHART_VERSION={CERT_VERSION}
CERT_MANAGER_CHART_REPO=https://charts.example.invalid/cm
CERT_MANAGER_CHART_SHA256={digest('cert-manager', CERT_VERSION)}
TRAEFIK_CHART_VERSION={TRAEFIK_VERSION}
TRAEFIK_CHART_REPO=https://charts.example.invalid/tr
TRAEFIK_CHART_SHA256={digest('traefik', TRAEFIK_VERSION)}
GATEWAY_CRDS_VERSION=v9.9.9
"""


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
        self.origin, self.clone, self.bin, self.fake, self.home = (os.path.join(t, d) for d in ("origin.git", "clone", "bin", "fake", "home"))
        for d in (self.bin, self.fake, self.home):
            os.makedirs(d)
        self.kubeconfig = os.path.join(t, "dev-cluster.kubeconfig")
        open(self.kubeconfig, "w").write("apiVersion: v1\nkind: Config\n")
        for name, body in (("kubectl", FAKE_KUBECTL), ("helm", FAKE_HELM), ("fake-crds.sh", FAKE_CRDS)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(body)
            os.chmod(p, 0o755)
        os.symlink(KUSTOMIZE, os.path.join(self.bin, "kustomize"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        os.makedirs(self.clone)
        git(self.clone, "init", "-q", "-b", "main")
        shutil.copytree(os.path.join(REPO, "infrastructure"), os.path.join(self.clone, "infrastructure"))
        open(os.path.join(self.clone, "versions.env"), "w").write(VERSIONS)
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "base")
        git(self.clone, "remote", "add", "origin", self.origin)
        git(self.clone, "push", "-q", "origin", "main")
        git(self.clone, "fetch", "-q", "origin")
        self.head = git(self.clone, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **kw):
        e = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_DIR": self.fake, "FAKE_ENV": "dev", "CD_CRDS_SCRIPT": os.path.join(self.bin, "fake-crds.sh"),
             "HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "KUBECONFIG": "/nonexistent"}
        e.update(kw)
        return e

    def platform(self, *args, env=None):
        a = list(args) or ["--env", "dev"]
        if "--kubeconfig" not in a:
            a += ["--kubeconfig", self.kubeconfig]
        p = subprocess.run(["bash", os.path.join(CD, "apply-platform.sh"), *a], cwd=self.clone, capture_output=True, text=True, env={**os.environ, **self.env(**(env or {}))})
        return p.returncode, p.stdout, p.stderr

    def calls(self):
        p = os.path.join(self.fake, "calls.log")
        return [l for l in open(p).read().splitlines() if not l.startswith("  ")] if os.path.exists(p) else []

    def lines(self):
        p = os.path.join(self.fake, "calls.log")
        return open(p).read().splitlines() if os.path.exists(p) else []

    def idx(self, calls, needle, start=0):
        for i in range(start, len(calls)):
            if needle in calls[i]:
                return i
        return -1

    def applied(self):
        return [open(os.path.join(self.fake, f)).read() for f in sorted(os.listdir(self.fake)) if f.startswith("applied-")]

    def only_local_calls(self):
        """A refusal may only ask kubectl what the kubeconfig says (a local operation), never contact a cluster, install or apply."""
        return all(c.startswith("kubectl") and " config view " in c or c.startswith("--kubeconfig") and " config view " in c for c in self.calls())


ORDER = ("crds --apply", "helm --kubeconfig", "cert-manager", "issuers", "traefik", "gateway")


class Refusals(Base):
    def test_a_dirty_tree_is_refused_before_any_call(self):
        open(os.path.join(self.clone, "infrastructure", "traefik", "values.yaml"), "a").write("# edited\n")
        rc, out, err = self.platform()
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.calls(), [])

    def test_a_commit_that_is_not_published_is_refused(self):
        open(os.path.join(self.clone, "NOTE.md"), "w").write("x")
        git(self.clone, "add", "NOTE.md")
        git(self.clone, "commit", "-q", "-m", "local only")
        rc, out, err = self.platform()
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.calls(), [])

    def test_the_kubeconfig_of_another_cluster_is_refused(self):
        rc, out, err = self.platform(env={"FAKE_CLUSTER": "kind-prod-cluster"})
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(self.only_local_calls(), self.calls())

    def test_a_server_that_is_not_loopback_is_refused(self):
        rc, out, err = self.platform(env={"FAKE_SERVER": "https://10.1.2.3:6443"})
        self.assertEqual(rc, 2, out + err)
        self.assertIn("loopback", err)
        self.assertTrue(self.only_local_calls(), self.calls())

    def test_bad_arguments_are_refused(self):
        for args in (["--env", "staging"], ["--env", "dev", "--timeout", "0"], ["--env", "dev", "--nonsense"], ["--env", "dev", "--branch", "a b"]):
            rc, out, err = self.platform(*args)
            self.assertEqual(rc, 2, f"{args}: {out}{err}")
        self.assertEqual(self.calls(), [])


class Charts(Base):
    def test_a_chart_that_does_not_match_its_pin_is_refused_and_nothing_is_installed(self):
        rc, out, err = self.platform(env={"FAKE_TAMPER": "traefik"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("traefik", err)
        self.assertIn(digest("traefik", TRAEFIK_VERSION), err)
        c = "\n".join(self.calls())
        self.assertNotIn("upgrade", c, "no chart is installed when any chart is refused")
        self.assertNotIn("crds", c)
        self.assertNotIn("apply", c)
        self.assertEqual(self.applied(), [])

    def test_a_chart_that_cannot_be_downloaded_is_an_error(self):
        rc, out, err = self.platform(env={"FAKE_FAIL": "pull cert-manager"})
        self.assertEqual(rc, 1, out + err)
        self.assertNotIn("upgrade", "\n".join(self.calls()))

    def test_helm_state_is_private(self):
        rc, out, err = self.platform()
        self.assertEqual(rc, 0, out + err)
        envs = [l for l in self.lines() if l.startswith("  ENV")]
        self.assertTrue(envs)
        for l in envs:
            for part in l.split()[1:]:
                path = part.split("=", 1)[1]
                self.assertTrue(path and not path.startswith(self.home) and path.startswith(("/tmp", tempfile.gettempdir())), l)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".config", "helm")), "Helm wrote into the home directory")
        self.assertNotIn("repo add", "\n".join(self.calls()))


class Apply(Base):
    def test_the_order_of_the_steps(self):
        rc, out, err = self.platform()
        self.assertEqual(rc, 0, out + err)
        c = self.calls()
        marks = ("crds --apply", "upgrade --install cert-manager", "rollout status deployment/cert-manager-webhook", "apply --server-side", "wait --for=condition=Ready clusterissuer/gitops-local-ca",
                 "upgrade --install traefik", "rollout status deployment/traefik", "wait --for=condition=Accepted gatewayclass/traefik", "wait --for=condition=Programmed gateway/gitops-gateway",
                 "wait --for=condition=Ready certificate/gitops-gateway-tls")
        order = [self.idx(c, m) for m in marks]
        self.assertTrue(all(i >= 0 for i in order), (order, c))
        self.assertEqual(order, sorted(order), "the steps must come in this order")
        self.assertEqual(len(self.applied()), 2, "the issuers, then the Gateway, are applied")
        self.assertIn("kind: ClusterIssuer", self.applied()[0])
        self.assertIn("kind: Gateway", self.applied()[1])
        self.assertIn(f"RESULT ok env=dev commit={self.head}", out)
        for v in (CERT_VERSION, TRAEFIK_VERSION):
            self.assertIn(v, out)

    def test_every_call_names_the_kubeconfig_file_and_helm_is_atomic(self):
        self.platform()
        calls = self.calls()
        for l in calls:
            if l.startswith("crds") or l.startswith("helm pull"):
                continue
            self.assertIn(f"--kubeconfig {self.kubeconfig}", l, l)
        self.assertNotIn("use-context", "\n".join(calls))
        helm = [l for l in calls if "upgrade --install" in l]
        self.assertEqual(len(helm), 2)
        for l in helm:
            self.assertIn("--atomic", l)
            self.assertIn("--wait", l)
            self.assertIn("--timeout", l)
            self.assertIn(" -f infrastructure/", l)
        self.assertTrue(any(l.startswith("crds --apply " + self.kubeconfig) for l in calls), "the CRD script gets the same kubeconfig file")

    def test_the_gateway_overlay_follows_the_environment(self):
        for env, port in (("dev", "8443"), ("qa", "9443"), ("prod", "10443")):
            self.tearDown()
            self.setUp()
            kc = os.path.join(self.tmp.name, f"{env}-cluster.kubeconfig")
            open(kc, "w").write("apiVersion: v1\nkind: Config\n")
            rc, out, err = self.platform("--env", env, "--kubeconfig", kc, env={"FAKE_ENV": env})
            self.assertEqual(rc, 0, out + err)
            self.assertIn(f"port: {port}", self.applied()[1], env)
            self.assertEqual(self.applied()[1].count("port: 8443") + self.applied()[1].count("port: 9443") + self.applied()[1].count("port: 10443"), 2 if port != "8443" else 2, env)

    def test_a_second_run_repeats_the_same_steps(self):
        self.platform()
        first = list(self.calls())
        open(os.path.join(self.fake, "calls.log"), "w").write("")
        rc, out, err = self.platform()
        self.assertEqual(rc, 0, out + err)
        norm = lambda ls: [re.sub(r"/tmp/tmp\.\w+", "/tmp/W", l.replace(self.kubeconfig, "K")) for l in ls]
        self.assertEqual(norm(self.calls()), norm(first))

    def test_the_certificate_that_appears_late_is_waited_for(self):
        rc, out, err = self.platform("--env", "dev", "--timeout", "20", env={"FAKE_CERT_DELAY": "2"})
        self.assertEqual(rc, 0, out + err)
        self.assertGreaterEqual(len([l for l in self.calls() if "get certificate" in l]), 3)


class Failures(Base):
    def assertStops(self, fail, last, never):
        rc, out, err = self.platform("--env", "dev", "--timeout", "3", env={"FAKE_FAIL": fail})
        self.assertEqual(rc, 1, out + err)
        c = "\n".join(self.calls())
        self.assertIn(last, c)
        for n in never:
            self.assertNotIn(n, c, f"{n} ran after {fail} failed")
        self.assertNotIn("RESULT ok", out)

    def test_the_crds_fail(self):
        self.assertStops("crds", "crds --apply", ("upgrade --install cert-manager", "upgrade --install traefik"))

    def test_cert_manager_does_not_install(self):
        self.assertStops("upgrade --install cert-manager", "upgrade --install cert-manager", ("apply --server-side", "upgrade --install traefik"))

    def test_the_webhook_does_not_roll_out(self):
        self.assertStops("rollout status deployment/cert-manager-webhook", "rollout status", ("apply --server-side", "upgrade --install traefik"))

    def test_the_issuers_do_not_become_ready(self):
        self.assertStops("wait --for=condition=Ready clusterissuer/gitops-local-ca", "wait --for=condition=Ready clusterissuer", ("upgrade --install traefik", "gateway"))

    def test_traefik_does_not_install(self):
        self.assertStops("upgrade --install traefik", "upgrade --install traefik", ("gatewayclass", "gateway/gitops-gateway"))

    def test_the_gatewayclass_is_not_accepted(self):
        self.assertStops("wait --for=condition=Accepted gatewayclass/traefik", "gatewayclass/traefik", ("gateway/gitops-gateway", "certificate/gitops-gateway-tls"))

    def test_the_gateway_is_not_programmed(self):
        self.assertStops("wait --for=condition=Programmed gateway/gitops-gateway", "gateway/gitops-gateway", ("certificate/gitops-gateway-tls",))

    def test_the_certificate_never_appears(self):
        rc, out, err = self.platform("--env", "dev", "--timeout", "3", env={"FAKE_CERT_DELAY": "9999"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("gitops-gateway-tls", err)

    def test_the_certificate_is_not_ready(self):
        self.assertStops("wait --for=condition=Ready certificate/gitops-gateway-tls", "certificate/gitops-gateway-tls", ())

    def test_the_redirect_route_is_not_accepted(self):
        self.assertStops("httproute/https-redirect", "httproute/https-redirect", ())


MUTATIONS = (
    ("a dirty tree is applied", 'git status --porcelain --untracked-files=no', 'git status --porcelain --untracked-files=no -- nothing-matches-this'),
    ("a commit that is not published is applied", 'git merge-base --is-ancestor HEAD "origin/${BRANCH}"', 'true'),
    ("the cluster identity is not checked", 'kind-${ENV_NAME}-cluster', '${CLUSTER_NAME}'),
    ("a chart that does not match its pin is installed", 'if [ "${ACTUAL}" != "${EXPECTED}" ]; then', 'if false; then'),
    ("only the first chart is verified", 'for NAME in cert-manager traefik; do verify_chart', 'for NAME in cert-manager; do verify_chart'),
    ("Helm installs without --atomic", '--atomic', ''),
    ("Helm does not name the kubeconfig", 'helm --kubeconfig "${KUBECONFIG_FILE}"', 'helm'),
    ("Helm keeps its state in the home directory", 'export HELM_CONFIG_HOME=', 'export HELM_X_HOME='),
    ("a failed step does not fail the job", "exit 1' ERR", "exit 0' ERR"),
    ("every environment gets the dev Gateway", 'infrastructure/gateway/overlays/${ENV_NAME}', 'infrastructure/gateway/overlays/dev'),
    ("Traefik is installed before cert-manager", 'step_cert_manager\nstep_issuers\nstep_traefik', 'step_traefik\nstep_cert_manager\nstep_issuers'),
    ("the certificate is not waited for", 'step_certificate\n', ''),
    ("the CRDs are not installed", 'step_crds\n', ''),
)


def self_test():
    failed = 0
    for name, old, new in MUTATIONS:
        found = False
        with tempfile.TemporaryDirectory() as d:
            for f in ("lib.sh", "apply-platform.sh"):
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


def _iter(s):
    for x in s:
        if isinstance(x, unittest.TestSuite):
            yield from _iter(x)
        else:
            yield x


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


if __name__ == "__main__":
    sys.exit(main())
