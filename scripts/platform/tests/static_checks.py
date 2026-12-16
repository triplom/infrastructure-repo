#!/usr/bin/env python3
"""Static checks of the platform contract shared by both scenarios (spec 006a).

usage: static_checks.py [--root DIR] [--self-test]
Each check prints "ok   ..." or "FAIL ..."; exit 1 when any failed. --self-test applies one deliberate drift at a time to a copy of the repository and requires
the checks to fail for each.
"""
import argparse
import os
import re
import shutil
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ENVS = ("dev", "qa", "prod")
# application -> (name of its Service, port of the Service); the route's name is the application's name
APPS = {"app1": ("app1", 80), "app2": ("app2", 80), "php-web-app": ("nginx-service", 80)}
GATEWAY = {"name": "gitops-gateway", "namespace": "traefik", "sectionName": "https"}
CRDS_SCRIPT = "scripts/platform/gateway-api-crds.sh"
QUALITY = ".github/workflows/quality-gates.yaml"


class Result:
    def __init__(self):
        self.fails = 0
        self.lines = []

    def check(self, cond, ok_msg, fail_msg):
        if cond:
            self.lines.append(f"ok   {ok_msg}")
        else:
            self.fails += 1
            self.lines.append(f"FAIL {fail_msg}")


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def code(text):
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def host_for(app, env):
    return f"{app}.gitops.local" if env == "prod" else f"{app}-{env}.gitops.local"


def versions(root):
    out = {}
    for line in read(root, "versions.env").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def check_pins(root, res):
    v = versions(root)
    ver, url, sha = v.get("GATEWAY_CRDS_VERSION", ""), v.get("GATEWAY_CRDS_URL", ""), v.get("GATEWAY_CRDS_SHA256", "")
    res.check(re.fullmatch(r"v\d+\.\d+\.\d+", ver) is not None, f"versions.env pins the Gateway API version ({ver})", f"versions.env: GATEWAY_CRDS_VERSION must be vX.Y.Z (got {ver!r})")
    res.check(re.fullmatch(r"https://github\.com/kubernetes-sigs/gateway-api/releases/download/\$\{GATEWAY_CRDS_VERSION\}/standard-install\.yaml", url) is not None,
              "the bundle URL is the standard-install.yaml of the pinned release", f"versions.env: GATEWAY_CRDS_URL must be the standard-install.yaml of ${{GATEWAY_CRDS_VERSION}} on github.com/kubernetes-sigs/gateway-api (got {url!r})")
    res.check(re.fullmatch(r"[0-9a-f]{64}", sha) is not None, "the bundle SHA-256 is a full digest", f"versions.env: GATEWAY_CRDS_SHA256 must be 64 hex characters (got {sha!r})")
    res.check(exists(root, "docs/versions.md") and ver and ver in read(root, "docs/versions.md"), "docs/versions.md names the pinned bundle", "docs/versions.md does not name the pinned Gateway API version (run scripts/gen-versions-doc.sh)")


def check_script(root, res):
    if not exists(root, CRDS_SCRIPT):
        res.check(False, "", f"{CRDS_SCRIPT} is missing")
        return
    c = code(read(root, CRDS_SCRIPT))
    res.check(re.search(r"^set -euo pipefail", c, re.M) is not None, f"{CRDS_SCRIPT}: set -euo pipefail", f"{CRDS_SCRIPT}: must start with set -euo pipefail")
    res.check(not re.search(r"\|\|\s*true\b|continue-on-error", c), f"{CRDS_SCRIPT}: no masked failure", f"{CRDS_SCRIPT}: contains a masked failure")
    res.check(not re.search(r"use-context|set-context", c), f"{CRDS_SCRIPT}: never switches the context", f"{CRDS_SCRIPT}: switches the kubectl context")
    res.check("--server-side" in c and "sha256sum" in c and "bundle-version" in c, f"{CRDS_SCRIPT}: server-side apply, checksum and bundle-version checks", f"{CRDS_SCRIPT}: must apply server-side and verify the SHA-256 and the bundle-version")
    res.check(os.access(os.path.join(root, CRDS_SCRIPT), os.X_OK), f"{CRDS_SCRIPT} is executable", f"{CRDS_SCRIPT} is not executable")


def load_docs(root, rel):
    try:
        return [d for d in yaml.safe_load_all(read(root, rel)) if d is not None]
    except (OSError, yaml.YAMLError):
        return None


def check_apps(root, res):
    bad_files = []
    for dirpath, _, files in os.walk(os.path.join(root, "apps")):
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), root)
            if f == "ingress.yaml" or (f.endswith((".yaml", ".yml")) and re.search(r"^kind:\s*Ingress\b|cert-manager\.io|kubernetes\.io/ingress\.class", read(root, rel), re.M)):
                bad_files.append(rel)
    res.check(not bad_files, "no application file is an Ingress or mentions cert-manager or an ingress class", f"applications must not carry an Ingress, a cert-manager annotation or an ingress class: {bad_files}")
    for app, (svc, port) in APPS.items():
        for env in ENVS:
            d = f"apps/{app}/overlays/{env}"
            tag = f"{d}"
            if not exists(root, f"{d}/kustomization.yaml"):
                res.check(False, "", f"{tag}: kustomization.yaml is missing")
                continue
            kdocs = load_docs(root, f"{d}/kustomization.yaml") or [{}]
            resources = kdocs[0].get("resources") or []
            res.check("httproute.yaml" in resources and "ingress.yaml" not in resources, f"{tag}: the kustomization lists httproute.yaml (no ingress.yaml)", f"{tag}: kustomization.yaml must list httproute.yaml and not ingress.yaml (resources: {resources})")
            docs = load_docs(root, f"{d}/httproute.yaml") if exists(root, f"{d}/httproute.yaml") else None
            if not docs or len(docs) != 1:
                res.check(False, "", f"{tag}/httproute.yaml: must exist and hold exactly one object")
                continue
            r = docs[0] or {}
            spec = r.get("spec") or {}
            res.check(r.get("apiVersion") == "gateway.networking.k8s.io/v1" and r.get("kind") == "HTTPRoute" and (r.get("metadata") or {}).get("name") == app,
                      f"{tag}: an HTTPRoute (gateway.networking.k8s.io/v1) named {app}", f"{tag}/httproute.yaml: must be gateway.networking.k8s.io/v1 HTTPRoute named {app}")
            res.check(spec.get("parentRefs") == [GATEWAY], f"{tag}: attaches to {GATEWAY['namespace']}/{GATEWAY['name']} listener {GATEWAY['sectionName']} only", f"{tag}/httproute.yaml: parentRefs must be exactly {GATEWAY} (got {spec.get('parentRefs')})")
            res.check(spec.get("hostnames") == [host_for(app, env)], f"{tag}: hostname {host_for(app, env)}", f"{tag}/httproute.yaml: hostnames must be exactly [{host_for(app, env)}] (got {spec.get('hostnames')})")
            rules = spec.get("rules") or []
            backends = rules[0].get("backendRefs") if len(rules) == 1 else None
            res.check(len(rules) == 1 and backends is not None and len(backends) == 1 and backends[0].get("name") == svc and backends[0].get("port") == port and not rules[0].get("filters"),
                      f"{tag}: one rule, one backend {svc}:{port}", f"{tag}/httproute.yaml: must have one rule with one backendRef {svc}:{port} and no filters (got {rules})")
            res.check(set(r.keys()) <= {"apiVersion", "kind", "metadata", "spec"} and set((r.get("metadata") or {}).keys()) <= {"name"},
                      f"{tag}: no annotations, labels or namespace on the route", f"{tag}/httproute.yaml: only metadata.name is allowed (the overlay sets the namespace)")


def check_scrape_contract(root, res):
    """A ServiceMonitor selects Services by label and scrapes a named port: the Service of the application must carry the labels and the port (spec 007: app2 had no label, and its target was
    never scraped, until the first real run of the monitoring found it)."""
    for app in ("app1", "app2"):
        sm = (load_docs(root, f"apps/{app}/base/service-monitor.yaml") or [{}])[0]
        svc = (load_docs(root, f"apps/{app}/base/service.yaml") or [{}])[0]
        want = ((sm.get("spec") or {}).get("selector") or {}).get("matchLabels") or {}
        have = (svc.get("metadata") or {}).get("labels") or {}
        ports = [p.get("name") for p in (svc.get("spec") or {}).get("ports") or []]
        endpoints = (sm.get("spec") or {}).get("endpoints") or []
        res.check(bool(want) and all(have.get(k) == v for k, v in want.items()), f"apps/{app}: the Service carries the labels its ServiceMonitor selects", f"apps/{app}: the Service must carry the labels {want} that the ServiceMonitor selects (it has {have}): the target would never be scraped")
        res.check(endpoints and all(e.get("port") in ports for e in endpoints), f"apps/{app}: the ServiceMonitor scrapes a named port of the Service ({ports})", f"apps/{app}: the ServiceMonitor endpoint ports {[e.get('port') for e in endpoints]} must be named ports of the Service ({ports})")


def check_docs_and_ci(root, res):
    doc = read(root, "docs/app-contract.md") if exists(root, "docs/app-contract.md") else ""
    res.check(all(w in doc for w in ("gitops-gateway", "traefik", "HTTPRoute", "gitops.local")), "docs/app-contract.md states the Gateway contract", "docs/app-contract.md must state the Gateway name, namespace, the HTTPRoute and the hostname pattern")
    parity = read(root, "scripts/parity-files.txt") if exists(root, "scripts/parity-files.txt") else ""
    lines = [l.strip() for l in parity.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    res.check("scripts/platform/" in lines, "scripts/parity-files.txt shares scripts/platform/", "scripts/parity-files.txt must list scripts/platform/ (identical in both repositories)")
    q = read(root, QUALITY) if exists(root, QUALITY) else ""
    res.check(all(s in q for s in ("scripts/platform/tests/static-checks.sh", "scripts/platform/tests/crds_test.sh", "scripts/platform/tests/secret_test.sh")) and q.count("--self-test") >= 5, f"{QUALITY} runs these checks and their self-tests",
              f"{QUALITY} must run scripts/platform/tests/static-checks.sh, crds_test.sh and secret_test.sh, each with --self-test")


def run_checks(root):
    res = Result()
    check_pins(root, res)
    check_script(root, res)
    check_apps(root, res)
    check_scrape_contract(root, res)
    check_docs_and_ci(root, res)
    return res


def self_test():
    failed = 0
    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        for p in ("apps", "docs", "scripts/platform", "scripts/parity-files.txt", "versions.env", ".github/workflows/quality-gates.yaml"):
            s = os.path.join(REPO, p)
            d = os.path.join(base, p)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.isdir(s):
                shutil.copytree(s, d, ignore=shutil.ignore_patterns("__pycache__", ".tools"))
            else:
                shutil.copy2(s, d)
        res = run_checks(base)
        if res.fails:
            print("FAIL self-test: the unmodified copy must pass")
            print("\n".join(l for l in res.lines if l.startswith("FAIL")))
            return 1
        print("ok   self-test: the unmodified copy passes")

        def sub(rel, pat, repl, count=1):
            def f(root):
                p = os.path.join(root, rel)
                t = open(p, encoding="utf-8").read()
                n, c = re.subn(pat, repl, t, count=count, flags=re.M)
                assert c, f"pattern {pat!r} not found in {rel}"
                open(p, "w", encoding="utf-8").write(n)
            return f

        def append(rel, text):
            def f(root):
                with open(os.path.join(root, rel), "a", encoding="utf-8") as fh:
                    fh.write(text)
            return f

        def remove(rel):
            return lambda root: os.remove(os.path.join(root, rel))

        def write(rel, text):
            def f(root):
                with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                    fh.write(text)
            return f

        R1, K1 = "apps/app1/overlays/dev/httproute.yaml", "apps/app1/overlays/dev/kustomization.yaml"
        R2 = "apps/app2/overlays/prod/httproute.yaml"
        RP = "apps/php-web-app/overlays/qa/httproute.yaml"
        muts = [
            ("an Ingress comes back", write("apps/app1/overlays/dev/ingress.yaml", "apiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata:\n  name: app1\n")),
            ("the kustomization lists ingress.yaml", sub(K1, r"- httproute\.yaml", "- ingress.yaml")),
            ("a route is missing from a kustomization", sub(K1, r"- httproute\.yaml\n", "")),
            ("the route attaches to another Gateway", sub(R1, r"name: gitops-gateway", "name: other-gateway")),
            ("the route attaches to another namespace", sub(R1, r"namespace: traefik", "namespace: default")),
            ("the route attaches to the plain listener", sub(R1, r"sectionName: https", "sectionName: http")),
            ("a hostname outside gitops.local", sub(R2, r"app2\.gitops\.local", "app2.example.com")),
            ("a hostname of another environment", sub(RP, r"php-web-app-qa\.gitops\.local", "php-web-app-dev.gitops.local")),
            ("a second backend", sub(R1, r"(    - name: app1\n      port: 80\n)", r"\1    - name: app2\n      port: 80\n")),
            ("a wrong backend port", sub(R2, r"port: 80", "port: 8080")),
            ("a filter on the rule", sub(R1, r"(  - backendRefs:)", "  - filters:\n    - type: RequestRedirect\n      requestRedirect:\n        scheme: https\n    backendRefs:")),
            ("a cert-manager annotation on a route", sub(R1, r"^metadata:\n", "metadata:\n  annotations:\n    cert-manager.io/cluster-issuer: selfsigned-issuer\n")),
            ("a namespace on a route", sub(R1, r"^metadata:\n", "metadata:\n  namespace: app1-dev\n")),
            ("the route is a v1beta1 object", sub(R1, r"gateway\.networking\.k8s\.io/v1$", "gateway.networking.k8s.io/v1beta1")),
            ("the pinned version is not a release", sub("versions.env", r"^GATEWAY_CRDS_VERSION=.*$", "GATEWAY_CRDS_VERSION=latest")),
            ("the URL does not use the pinned version", sub("versions.env", r"^GATEWAY_CRDS_URL=.*$", "GATEWAY_CRDS_URL=https://github.com/kubernetes-sigs/gateway-api/releases/latest/download/standard-install.yaml")),
            ("the checksum is truncated", sub("versions.env", r"^GATEWAY_CRDS_SHA256=(.{12}).*$", r"GATEWAY_CRDS_SHA256=\1")),
            ("docs/versions.md forgets the bundle", sub("docs/versions.md", r"v\d+\.\d+\.\d+ \| standard channel", "x | standard channel")),
            ("the script loses set -euo pipefail", sub(CRDS_SCRIPT, r"^set -euo pipefail$", "set -eu")),
            ("the script masks a failure", append(CRDS_SCRIPT, "\nfalse || true\n")),
            ("the script switches the context", append(CRDS_SCRIPT, "\nkubectl config use-context x\n")),
            ("the script applies client-side", sub(CRDS_SCRIPT, r"--server-side ", "")),
            ("the script is not executable", lambda root: os.chmod(os.path.join(root, CRDS_SCRIPT), 0o644)),
            ("a Service loses the label its ServiceMonitor selects", sub("apps/app2/base/service.yaml", r"  labels:\n    app: app2\n", "")),
            ("a ServiceMonitor scrapes a port the Service does not name", sub("apps/app1/base/service-monitor.yaml", r"  - port: http", "  - port: metrics")),
            ("the contract forgets the Gateway", sub("docs/app-contract.md", r"gitops-gateway", "the-gateway", count=0)),
            ("the parity list forgets the scripts", sub("scripts/parity-files.txt", r"^scripts/platform/\n", "")),
            ("the quality gates do not run the checks", sub(QUALITY, r"scripts/platform/tests/static-checks\.sh", "scripts/platform/tests/other.sh", count=0)),
        ]
        for name, mutate in muts:
            work = os.path.join(tmp, "work")
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(base, work)
            try:
                mutate(work)
            except (AssertionError, OSError) as e:
                print(f"FAIL self-test: drift '{name}' could not be applied: {e}")
                failed += 1
                continue
            r = run_checks(work)
            if r.fails:
                print(f"ok   self-test: caught: {name}")
            else:
                print(f"FAIL self-test: NOT caught: {name}")
                failed += 1
        print(f"== self-test: {len(muts)} drifts, {failed} not caught")
        return 1 if failed else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=REPO)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    res = run_checks(a.root)
    print("\n".join(res.lines))
    print("platform static checks: " + ("all passed" if not res.fails else f"{res.fails} FAILED"))
    return 1 if res.fails else 0


if __name__ == "__main__":
    sys.exit(main())
