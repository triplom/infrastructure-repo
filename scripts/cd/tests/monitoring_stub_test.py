#!/usr/bin/env python3
"""Stub test of scripts/cd/apply-monitoring.sh (spec 007): the script runs for real, with the REAL kustomize and the real manifests of this repository in a temporary clone, a LOCAL bare
repository as `origin`, a fake `kubectl` and a fake `helm` that log every call, and a fake script for the Grafana Secret. No cluster, no GitHub, no network. What it proves: every refusal
happens before a call that changes a cluster, a chart that does not match its pin is never installed (and nothing else is, either), a cluster without the platform is refused, the steps
come in the order that works (Secret, kube-prometheus-stack, metrics-server, manifests, readiness), every call names its kubeconfig, Helm keeps its state in a private directory, every
failure fails the job and stops the steps after it, and a second run repeats the same steps.

usage: monitoring_stub_test.py [--report FILE] | --self-test   (--self-test mutates a copy of the scripts one way at a time and requires the tests to fail for each defect)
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
sys.path.insert(0, HERE)
import platform_stub_test as P  # noqa: E402  (the helpers and the fake helm of the platform test)

REPO = P.REPO
CD = os.environ.get("CD_SCRIPTS", os.path.join(REPO, "scripts", "cd"))
KUSTOMIZE = P.KUSTOMIZE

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
    if "/readyz" in line: print("ok"); sys.exit(0)
    c = os.path.join(state, "query-polls")
    n = int(open(c).read()) if os.path.exists(c) else 0
    open(c, "w").write(str(n + 1))
    if n < int(env.get("FAKE_QUERY_DELAY", "0")): print('{"status":"success","data":{"resultType":"vector","result":[]}}'); sys.exit(0)
    print('{"status":"success","data":{"resultType":"vector","result":[{"metric":{"__name__":"up"},"value":[1,"1"]}]}}'); sys.exit(0)
if a[:2] == ["get", "crd"]:
    if env.get("FAKE_NO_PLATFORM") == "crd": fail('Error from server (NotFound): customresourcedefinitions "httproutes.gateway.networking.k8s.io" not found')
    print("customresourcedefinition.apiextensions.k8s.io/httproutes.gateway.networking.k8s.io"); sys.exit(0)
if "gateway" in a and "get" in a:
    if env.get("FAKE_NO_PLATFORM") == "gateway": fail('Error from server (NotFound): gateways "gitops-gateway" not found')
    print("gateway.gateway.networking.k8s.io/gitops-gateway"); sys.exit(0)
if "apply" in a and "--server-side" in a:
    text = sys.stdin.read()
    n = len([x for x in os.listdir(state) if x.startswith("applied-")])
    open(os.path.join(state, "applied-%d.yaml" % n), "w").write(text)
    print("applied"); sys.exit(0)
if a[:1] == ["top"]:
    c = os.path.join(state, "top-polls")
    n = int(open(c).read()) if os.path.exists(c) else 0
    open(c, "w").write(str(n + 1))
    if n < int(env.get("FAKE_TOP_DELAY", "0")): fail("error: Metrics API not available")
    print("NAME CPU MEMORY"); sys.exit(0)
if "wait" in a or "rollout" in a:
    print("ok"); sys.exit(0)
if "get" in a and "events" in a:
    print("events"); sys.exit(0)
if "get" in a and "pods" in a:
    print("pods"); sys.exit(0)
fail("fake kubectl: unexpected call: " + line, 99)
'''

FAKE_SECRET = '''#!/usr/bin/env bash
# fake scripts/platform/grafana-admin-secret.sh: logs the call
echo "secret $*" >>"${FAKE_DIR}/calls.log"
case ",${FAKE_FAIL:-}," in *,secret,*) echo "fake secret: forced failure" >&2; exit 1 ;; esac
'''

KPS_VERSION, MS_VERSION = "92.0.1", "3.0.1"


def digest(name, version):
    return hashlib.sha256(b"fake chart %s %s\n" % (name.encode(), version.encode())).hexdigest()


VERSIONS = f"""KUBE_PROMETHEUS_STACK_CHART_VERSION={KPS_VERSION}
KUBE_PROMETHEUS_STACK_CHART_REPO=https://charts.example.invalid/kps
KUBE_PROMETHEUS_STACK_CHART_SHA256={digest('kube-prometheus-stack', KPS_VERSION)}
METRICS_SERVER_CHART_VERSION={MS_VERSION}
METRICS_SERVER_CHART_REPO=https://charts.example.invalid/ms
METRICS_SERVER_CHART_SHA256={digest('metrics-server', MS_VERSION)}
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.origin, self.clone, self.bin, self.fake, self.home = (os.path.join(t, d) for d in ("origin.git", "clone", "bin", "fake", "home"))
        for d in (self.bin, self.fake, self.home):
            os.makedirs(d)
        self.kubeconfig = os.path.join(t, "dev-cluster.kubeconfig")
        open(self.kubeconfig, "w").write("apiVersion: v1\nkind: Config\n")
        for name, body in (("kubectl", FAKE_KUBECTL), ("helm", P.FAKE_HELM), ("fake-secret.sh", FAKE_SECRET)):
            p = os.path.join(self.bin, name)
            open(p, "w").write(body)
            os.chmod(p, 0o755)
        os.symlink(KUSTOMIZE, os.path.join(self.bin, "kustomize"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        os.makedirs(self.clone)
        P.git(self.clone, "init", "-q", "-b", "main")
        shutil.copytree(os.path.join(REPO, "infrastructure"), os.path.join(self.clone, "infrastructure"))
        open(os.path.join(self.clone, "versions.env"), "w").write(VERSIONS)
        P.git(self.clone, "add", "-A")
        P.git(self.clone, "commit", "-q", "-m", "base")
        P.git(self.clone, "remote", "add", "origin", self.origin)
        P.git(self.clone, "push", "-q", "origin", "main")
        P.git(self.clone, "fetch", "-q", "origin")
        self.head = P.git(self.clone, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **kw):
        e = {"PATH": self.bin + os.pathsep + os.environ["PATH"], "FAKE_DIR": self.fake, "FAKE_ENV": "dev", "CD_SECRET_SCRIPT": os.path.join(self.bin, "fake-secret.sh"),
             "HOME": self.home, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "KUBECONFIG": "/nonexistent"}
        e.update(kw)
        return e

    def monitoring(self, *args, env=None):
        a = list(args) or ["--env", "dev"]
        if "--kubeconfig" not in a:
            a += ["--kubeconfig", self.kubeconfig]
        p = subprocess.run(["bash", os.path.join(CD, "apply-monitoring.sh"), *a], cwd=self.clone, capture_output=True, text=True, env={**os.environ, **self.env(**(env or {}))})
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
        return all(" config view " in c for c in self.calls())


class Refusals(Base):
    def test_a_dirty_tree_is_refused_before_any_call(self):
        open(os.path.join(self.clone, "infrastructure", "monitoring", "values.yaml"), "a").write("# edited\n")
        rc, out, err = self.monitoring()
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.calls(), [])

    def test_a_commit_that_is_not_published_is_refused(self):
        open(os.path.join(self.clone, "NOTE.md"), "w").write("x")
        P.git(self.clone, "add", "NOTE.md")
        P.git(self.clone, "commit", "-q", "-m", "local only")
        rc, out, err = self.monitoring()
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.calls(), [])

    def test_the_kubeconfig_of_another_cluster_is_refused(self):
        rc, out, err = self.monitoring(env={"FAKE_CLUSTER": "kind-prod-cluster"})
        self.assertEqual(rc, 2, out + err)
        self.assertTrue(self.only_local_calls(), self.calls())

    def test_a_server_that_is_not_loopback_is_refused(self):
        rc, out, err = self.monitoring(env={"FAKE_SERVER": "https://10.1.2.3:6443"})
        self.assertEqual(rc, 2, out + err)
        self.assertIn("loopback", err)
        self.assertTrue(self.only_local_calls(), self.calls())

    def test_bad_arguments_are_refused(self):
        for args in (["--env", "staging"], ["--env", "dev", "--timeout", "0"], ["--env", "dev", "--nonsense"], ["--env", "dev", "--branch", "a b"]):
            rc, out, err = self.monitoring(*args)
            self.assertEqual(rc, 2, f"{args}: {out}{err}")
        self.assertEqual(self.calls(), [])


class Prerequisites(Base):
    def test_a_chart_that_does_not_match_its_pin_is_refused_and_nothing_is_installed(self):
        rc, out, err = self.monitoring(env={"FAKE_TAMPER": "metrics-server"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("metrics-server", err)
        self.assertIn(digest("metrics-server", MS_VERSION), err)
        c = "\n".join(self.calls())
        for n in ("upgrade", "secret ", "apply"):
            self.assertNotIn(n, c, "nothing is installed when any chart is refused")
        self.assertEqual(self.applied(), [])

    def test_a_cluster_without_the_platform_is_refused_before_any_change(self):
        for what in ("crd", "gateway"):
            self.tearDown()
            self.setUp()
            rc, out, err = self.monitoring(env={"FAKE_NO_PLATFORM": what})
            self.assertEqual(rc, 1, f"{what}: {out}{err}")
            self.assertIn("apply-platform.sh", err)
            c = "\n".join(self.calls())
            for n in ("upgrade", "secret ", "apply --server-side"):
                self.assertNotIn(n, c, f"{what}: {n} ran without the platform")

    def test_helm_state_is_private(self):
        rc, out, err = self.monitoring()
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
        rc, out, err = self.monitoring()
        self.assertEqual(rc, 0, out + err)
        c = self.calls()
        marks = ("secret --kubeconfig", "upgrade --install kube-prometheus-stack", "upgrade --install metrics-server", "apply --server-side", "wait --for=jsonpath", "rollout status deployment/kube-prometheus-stack-operator",
                 "rollout status deployment/kube-prometheus-stack-grafana", "wait --for=condition=Available prometheus/kube-prometheus-stack-prometheus", "wait --for=condition=Available apiservice/v1beta1.metrics.k8s.io",
                 "/api/v1/query?query=up", "top nodes")
        order = [self.idx(c, m) for m in marks]
        self.assertTrue(all(i >= 0 for i in order), (order, c))
        self.assertEqual(order, sorted(order), "the steps must come in this order")
        self.assertEqual(len(self.applied()), 1, "the rules, the dashboards and the route are applied once")
        a = self.applied()[0]
        for kind in ("kind: PrometheusRule", "kind: HTTPRoute", "kind: ConfigMap"):
            self.assertIn(kind, a)
        self.assertIn("namespace: monitoring", a)
        self.assertIn(f"RESULT ok env=dev commit={self.head}", out)
        for v in (KPS_VERSION, MS_VERSION):
            self.assertIn(v, out)

    def test_every_call_names_the_kubeconfig_file_and_helm_is_atomic(self):
        self.monitoring()
        calls = self.calls()
        for l in calls:
            if l.startswith("secret") or l.startswith("helm pull"):
                continue
            self.assertIn(f"--kubeconfig {self.kubeconfig}", l, l)
        self.assertNotIn("use-context", "\n".join(calls))
        helm = [l for l in calls if "upgrade --install" in l]
        self.assertEqual(len(helm), 2)
        for l in helm:
            for w in ("--atomic", "--wait", "--timeout"):
                self.assertIn(w, l)
        self.assertTrue(any(l.startswith("secret --kubeconfig " + self.kubeconfig) for l in calls), "the Secret script gets the same kubeconfig file")
        self.assertIn(" -f infrastructure/monitoring/values.yaml ", [l for l in helm if "kube-prometheus-stack " in l][0] + " ")
        self.assertIn(" -f infrastructure/monitoring/metrics-server-values.yaml ", [l for l in helm if "metrics-server " in l][0] + " ")

    def test_the_grafana_host_follows_the_environment(self):
        for env, host in (("dev", "grafana-dev.gitops.local"), ("qa", "grafana-qa.gitops.local"), ("prod", "grafana.gitops.local")):
            self.tearDown()
            self.setUp()
            kc = os.path.join(self.tmp.name, f"{env}-cluster.kubeconfig")
            open(kc, "w").write("apiVersion: v1\nkind: Config\n")
            rc, out, err = self.monitoring("--env", env, "--kubeconfig", kc, env={"FAKE_ENV": env})
            self.assertEqual(rc, 0, out + err)
            self.assertIn(f"- {host}", self.applied()[0], env)

    def test_a_second_run_repeats_the_same_steps(self):
        self.monitoring()
        first = list(self.calls())
        open(os.path.join(self.fake, "calls.log"), "w").write("")
        rc, out, err = self.monitoring()
        self.assertEqual(rc, 0, out + err)
        norm = lambda ls: [re.sub(r"/tmp/tmp\.\w+", "/tmp/W", l.replace(self.kubeconfig, "K")) for l in ls]
        self.assertEqual(norm(self.calls()), norm(first))

    def test_a_stack_that_answers_late_is_waited_for(self):
        rc, out, err = self.monitoring("--env", "dev", "--timeout", "30", env={"FAKE_QUERY_DELAY": "2", "FAKE_TOP_DELAY": "2"})
        self.assertEqual(rc, 0, out + err)
        self.assertGreaterEqual(len([l for l in self.calls() if "query?query=up" in l]), 3)
        self.assertGreaterEqual(len([l for l in self.calls() if "top nodes" in l]), 3)


class Failures(Base):
    def assertStops(self, fail, last, never):
        rc, out, err = self.monitoring("--env", "dev", "--timeout", "3", env={"FAKE_FAIL": fail})
        self.assertEqual(rc, 1, out + err)
        c = "\n".join(self.calls())
        self.assertIn(last, c)
        for n in never:
            self.assertNotIn(n, c, f"{n} ran after {fail} failed")
        self.assertNotIn("RESULT ok", out)
        for h in ("pods of kind-dev-cluster after the failure", "warning events in monitoring and kube-system", "why the pods of monitoring that are not ready or restarted"):
            self.assertIn(h, err, "a failed step must say what the cluster looked like")

    def test_the_secret_cannot_be_created(self):
        self.assertStops("secret", "secret --kubeconfig", ("upgrade --install kube-prometheus-stack", "upgrade --install metrics-server"))

    def test_the_stack_does_not_install(self):
        self.assertStops("upgrade --install kube-prometheus-stack", "upgrade --install kube-prometheus-stack", ("upgrade --install metrics-server", "apply --server-side"))

    def test_metrics_server_does_not_install(self):
        self.assertStops("upgrade --install metrics-server", "upgrade --install metrics-server", ("apply --server-side",))

    def test_the_manifests_are_not_applied(self):
        self.assertStops("apply --server-side", "apply --server-side", ("rollout status",))

    def test_the_route_is_not_accepted(self):
        self.assertStops("wait --for=jsonpath", "wait --for=jsonpath", ("rollout status",))

    def test_grafana_does_not_roll_out(self):
        self.assertStops("rollout status deployment/kube-prometheus-stack-grafana", "rollout status deployment/kube-prometheus-stack-grafana", ("prometheus/kube-prometheus-stack-prometheus", "top nodes"))

    def test_prometheus_is_not_available(self):
        self.assertStops("wait --for=condition=Available prometheus/", "prometheus/kube-prometheus-stack-prometheus", ("apiservice", "top nodes"))

    def test_the_metrics_api_is_not_available(self):
        self.assertStops("wait --for=condition=Available apiservice", "apiservice/v1beta1.metrics.k8s.io", ("top nodes",))

    def test_prometheus_never_answers_with_data(self):
        rc, out, err = self.monitoring("--env", "dev", "--timeout", "3", env={"FAKE_QUERY_DELAY": "9999"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("Prometheus did not answer", err)
        self.assertNotIn("top nodes", "\n".join(self.calls()))

    def test_kubectl_top_never_works(self):
        rc, out, err = self.monitoring("--env", "dev", "--timeout", "3", env={"FAKE_TOP_DELAY": "9999"})
        self.assertEqual(rc, 1, out + err)
        self.assertIn("kubectl top", err)


MUTATIONS = (
    ("a dirty tree is applied", 'git status --porcelain --untracked-files=no', 'git status --porcelain --untracked-files=no -- nothing-matches-this'),
    ("a commit that is not published is applied", 'git merge-base --is-ancestor HEAD "origin/${BRANCH}"', 'true'),
    ("the cluster identity is not checked", 'kind-${ENV_NAME}-cluster', '${CLUSTER_NAME}'),
    ("a chart that does not match its pin is installed", 'if [ "${ACTUAL}" != "${EXPECTED}" ]; then', 'if false; then'),
    ("only the first chart is verified", 'for NAME in kube-prometheus-stack metrics-server; do verify_chart', 'for NAME in kube-prometheus-stack; do verify_chart'),
    ("a cluster without the platform is accepted", '|| die 1 "the platform is missing', '|| echo "the platform is missing'),
    ("Helm installs without --atomic", '--atomic', ''),
    ("Helm does not name the kubeconfig", 'helm --kubeconfig "${KUBECONFIG_FILE}"', 'helm'),
    ("Helm keeps its state in the home directory", 'export HELM_CONFIG_HOME=', 'export HELM_X_HOME='),
    ("a failure says nothing about the events and the container states", 'echo "--- warning events in monitoring and kube-system ---" >&2', ':'),
    ("a failed step does not fail the job", "exit 1' ERR", "exit 0' ERR"),
    ("every environment gets the dev route", 'infrastructure/monitoring/manifests/overlays/${ENV_NAME}', 'infrastructure/monitoring/manifests/overlays/dev'),
    ("metrics-server is installed before the stack", 'step_stack\nstep_metrics_server', 'step_metrics_server\nstep_stack'),
    ("the Secret is not created", 'step_secret\n', ''),
    ("readiness is not checked", 'step_ready\n', ''),
    ("Prometheus is not asked for data", """ && "${out}" == *'"result":[{'*""", ""),
)


def self_test():
    failed = 0
    for name, old, new in MUTATIONS:
        found = False
        with tempfile.TemporaryDirectory() as d:
            for f in ("lib.sh", "apply-monitoring.sh"):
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
