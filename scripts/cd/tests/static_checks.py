#!/usr/bin/env python3
"""Static checks of the push CD (spec 005): deploy-apps.yaml, promote-apps.yaml, scripts/cd/*.sh, the legacy list of the runner checks, the documents.

usage: static_checks.py [--root DIR] [--self-test]
Each check prints "ok   ..." or "FAIL ..."; exit 1 when any failed. --self-test applies one deliberate drift at a time to a copy of the repository and requires the
checks to fail for each.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import platform_checks  # noqa: E402  (spec 006: the platform checks live in their own module)
import monitoring_checks  # noqa: E402  (spec 007)
import events_checks  # noqa: E402  (spec 008)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
DEPLOY = ".github/workflows/deploy-apps.yaml"
PROMOTE = ".github/workflows/promote-apps.yaml"
CHECKS_WF = ".github/workflows/cd-checks.yaml"
SCRIPTS = ("scripts/cd/lib.sh", "scripts/cd/apply-env.sh", "scripts/cd/promote-apply.sh")
SELF_HOSTED = ["self-hosted", "linux", "kind"]
FORBIDDEN = {
    "simulation mode": r"simulation mode",
    "masked failure": r"\|\|\s*true\b|continue-on-error:\s*true",
    "context switch": r"use-context|set-context",
    "kubeconfig secret": r"secrets\.KUBECONFIG|KUBECONFIG_SECRET|base64 -d",
    "personal token": r"secrets\.PAT\b",
    "mutable image reference": r":latest\b|newTag:\s*latest",
    "the ArgoCD CLI": r"\bargocd\s+(login|app|proj|cluster|repo|admin|version)\b",
    "secret other than the workflow token": r"secrets\.(?!GITHUB_TOKEN\b)\w+",
}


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


def load(root, rel):
    try:
        return yaml.safe_load(read(root, rel))
    except (OSError, yaml.YAMLError):
        return None


def triggers(doc):
    on = doc.get(True, doc.get("on")) or {}
    return on if isinstance(on, dict) else {k: {} for k in (on if isinstance(on, list) else [on])}


def check_workflow_common(root, res, rel, doc):
    name = os.path.basename(rel)
    text = code(read(root, rel))
    for what, rx in FORBIDDEN.items():
        res.check(not re.search(rx, text), f"{name}: no {what}", f"{name}: contains {what}")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", text) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, f"{name}: actions pinned by commit SHA", f"{name}: unpinned actions {unpinned}")
    runs = [s.get("run", "") for j in (doc.get("jobs") or {}).values() for s in (j.get("steps") or []) if isinstance(s, dict)]
    res.check(not any("${{" in r for r in runs), f"{name}: no expression inside a run script (inputs and outputs reach scripts through the environment)", f"{name}: a run script contains ${{{{ }}}}: use env: (script injection)")
    res.check(not re.search(r"\bkubectl\b|\bkustomize\s+build\b", "\n".join(runs)), f"{name}: the workflow calls scripts only, never kubectl or kustomize build itself", f"{name}: a run step calls kubectl or kustomize build directly")
    res.check((doc.get("permissions") or {}) == {"contents": "read"}, f"{name}: top-level permissions contents: read", f"{name}: top-level permissions must be exactly contents: read")
    t = triggers(doc)
    res.check(not ({"pull_request", "pull_request_target", "workflow_run", "schedule", "issue_comment"} & set(t)), f"{name}: no pull-request, workflow_run or schedule trigger", f"{name}: has a trigger that could run self-hosted jobs for a pull request or automatically")
    for jid, job in (doc.get("jobs") or {}).items():
        if "uses" in job:
            continue
        res.check(isinstance(job.get("timeout-minutes"), int), f"{name} job {jid}: explicit timeout-minutes", f"{name} job {jid}: timeout-minutes is missing")
        sh = job.get("runs-on") == SELF_HOSTED
        if sh:
            res.check(bool(job.get("environment")), f"{name} job {jid}: self-hosted and in an Environment", f"{name} job {jid}: a self-hosted job must declare environment:")
        else:
            res.check(not re.search(r"KUBECONFIG|kubeconfig|/srv/gh-runner", yaml.dump(job)), f"{name} job {jid}: a hosted job never mentions a kubeconfig", f"{name} job {jid}: a hosted job mentions a kubeconfig")
            res.check(not job.get("environment"), f"{name} job {jid}: a hosted job needs no Environment", f"{name} job {jid}: a hosted job must not declare an Environment (the gate belongs to the job that reaches the cluster)")


def check_deploy(root, res):
    if not exists(root, DEPLOY):
        res.check(False, "", f"{DEPLOY} is missing")
        return
    doc = load(root, DEPLOY) or {}
    check_workflow_common(root, res, DEPLOY, doc)
    t = triggers(doc)
    res.check(set(t) == {"push", "workflow_dispatch"} and (t["push"] or {}).get("branches") == ["main"], f"{DEPLOY}: triggered by a push to main and by hand only", f"{DEPLOY}: must be triggered only by push to main and workflow_dispatch")
    jobs = doc.get("jobs") or {}
    res.check(set(jobs) == {"build", "tag", "apply"}, f"{DEPLOY}: jobs build, tag, apply", f"{DEPLOY}: jobs must be build, tag and apply (got {sorted(jobs)})")
    build, tag, apply = jobs.get("build") or {}, jobs.get("tag") or {}, jobs.get("apply") or {}
    res.check(build.get("uses") == "./.github/workflows/build-images.yaml", f"{DEPLOY}: build is the shared image workflow", f"{DEPLOY}: build must call ./.github/workflows/build-images.yaml")
    res.check(tag.get("needs") == "build" and tag.get("runs-on") == "ubuntu-latest" and tag.get("permissions") == {"contents": "write"}, f"{DEPLOY}: tag runs hosted after build with contents: write only", f"{DEPLOY}: job tag must need build, run on ubuntu-latest and have permissions contents: write only")
    res.check(sorted(apply.get("needs") or []) == ["build", "tag"] and apply.get("runs-on") == SELF_HOSTED and apply.get("environment") == "dev" and apply.get("permissions") == {"contents": "read"},
              f"{DEPLOY}: apply needs tag, runs on the runner in Environment dev with contents: read only", f"{DEPLOY}: job apply must need build and tag, run on {SELF_HOSTED} in environment dev with permissions contents: read only")
    steps = apply.get("steps") or []
    co = next((s for s in steps if "actions/checkout" in str(s.get("uses", ""))), {})
    res.check((co.get("with") or {}).get("ref") == "${{ needs.tag.outputs.sha }}" and (co.get("with") or {}).get("persist-credentials") is False, f"{DEPLOY}: apply checks out the commit that holds the tags (the tag job's output), without persisting credentials", f"{DEPLOY}: apply must check out ref ${{{{ needs.tag.outputs.sha }}}} with persist-credentials: false")
    res.check(any("scripts/cd/apply-env.sh --env dev" in s.get("run", "") for s in steps), f"{DEPLOY}: apply calls scripts/cd/apply-env.sh for dev", f"{DEPLOY}: apply must call scripts/cd/apply-env.sh --env dev")
    res.check(all(j.get("if") == "github.ref == 'refs/heads/main'" for j in (tag, apply)), f"{DEPLOY}: tag and apply run only from main", f"{DEPLOY}: tag and apply must run only when github.ref is refs/heads/main")
    conc = doc.get("concurrency") or {}
    res.check(conc.get("group") == "deploy-apps-dev" and conc.get("cancel-in-progress") is False, f"{DEPLOY}: one deploy per environment at a time, never cancelled", f"{DEPLOY}: concurrency group deploy-apps-dev with cancel-in-progress false")


def check_promote(root, res):
    if not exists(root, PROMOTE):
        res.check(False, "", f"{PROMOTE} is missing")
        return
    doc = load(root, PROMOTE) or {}
    check_workflow_common(root, res, PROMOTE, doc)
    t = triggers(doc)
    res.check(set(t) == {"workflow_dispatch"}, f"{PROMOTE}: only workflow_dispatch triggers it (a promotion is a deliberate act)", f"{PROMOTE}: must be triggered only by workflow_dispatch")
    ins = (t.get("workflow_dispatch") or {}).get("inputs") or {}
    res.check({"source", "target", "applications"} <= set(ins) and ins["source"].get("options") == ["dev", "qa"] and ins["target"].get("options") == ["qa", "prod"], f"{PROMOTE}: inputs source (dev, qa), target (qa, prod), applications", f"{PROMOTE}: inputs must be source (options dev, qa), target (qa, prod) and applications")
    jobs = doc.get("jobs") or {}
    job = jobs.get("promote") or {}
    res.check(set(jobs) == {"promote"}, f"{PROMOTE}: one job, so that approval, commit and apply cannot be separated", f"{PROMOTE}: must have exactly one job, promote")
    res.check(job.get("runs-on") == SELF_HOSTED and job.get("environment") == "${{ inputs.target }}", f"{PROMOTE}: the job runs on the runner in the Environment of the target (the approval gate)", f"{PROMOTE}: job promote must run on {SELF_HOSTED} with environment ${{{{ inputs.target }}}}")
    res.check(job.get("permissions") == {"contents": "write"}, f"{PROMOTE}: the job has contents: write only (it commits the promotion)", f"{PROMOTE}: job permissions must be exactly contents: write")
    env = job.get("env") or {}
    res.check(env.get("GH_TOKEN") == "${{ github.token }}" and env.get("SOURCE") == "${{ inputs.source }}" and env.get("TARGET") == "${{ inputs.target }}" and env.get("APPLICATIONS") == "${{ inputs.applications }}",
              f"{PROMOTE}: the workflow token and the inputs reach the script through the environment", f"{PROMOTE}: env must carry GH_TOKEN ${{{{ github.token }}}} and the three inputs")
    steps = job.get("steps") or []
    co = next((s for s in steps if "actions/checkout" in str(s.get("uses", ""))), {})
    res.check((co.get("with") or {}).get("ref") == "main" and (co.get("with") or {}).get("persist-credentials") is False, f"{PROMOTE}: checks out main without persisting credentials", f"{PROMOTE}: checkout must use ref: main and persist-credentials: false")
    res.check(any("scripts/cd/promote-apply.sh" in s.get("run", "") and "--verify-registry" in s.get("run", "") for s in steps), f"{PROMOTE}: calls scripts/cd/promote-apply.sh with --verify-registry", f"{PROMOTE}: must call scripts/cd/promote-apply.sh --verify-registry")
    res.check("[skip ci]" not in read(root, PROMOTE) and "[ci skip]" not in read(root, PROMOTE), f"{PROMOTE}: no [skip ci]", f"{PROMOTE}: a promotion must not be hidden from CI with [skip ci]")
    conc = doc.get("concurrency") or {}
    res.check(str(conc.get("group", "")).startswith("promote-") and "inputs.target" in str(conc.get("group")) and conc.get("cancel-in-progress") is False, f"{PROMOTE}: one promotion per target at a time, never cancelled", f"{PROMOTE}: concurrency group promote-${{{{ inputs.target }}}} with cancel-in-progress false")


def check_scripts(root, res):
    for rel in SCRIPTS:
        if not exists(root, rel):
            res.check(False, "", f"{rel} is missing")
            continue
        c = code(read(root, rel))
        if not rel.endswith("lib.sh"):
            res.check(re.search(r"^set -euo pipefail", c, re.M) is not None, f"{rel}: set -euo pipefail", f"{rel}: must start with set -euo pipefail")
        for what in ("masked failure", "context switch", "kubeconfig secret", "mutable image reference"):
            res.check(not re.search(FORBIDDEN[what], c), f"{rel}: no {what}", f"{rel}: contains {what}")
        res.check(not re.search(r"git\s+(?:-c\s+\S+\s+)*push\b[^\n]*(--force|-f\b|--force-with-lease)", c) and not re.search(r"git\s+add\s+(-A|\.|--all)\b", c), f"{rel}: never pushes with force and never stages everything", f"{rel}: contains git push --force or git add -A")
        res.check(not re.search(r"\bKUBECONFIG\b(?!_)", re.sub(r"[\"']?KUBECONFIG[\"']? *\)", "", c)) or rel.endswith("lib.sh"), f"{rel}: never reads or sets the KUBECONFIG variable", f"{rel}: uses the KUBECONFIG variable (every call names its kubeconfig file)")
        raw = [l for l in c.splitlines() if re.search(r"(^|[^\w-])kubectl\s+(?!--kubeconfig)", l) and not re.search(r"command -v|for t in|die |echo |log |warn |scripts/ci/install-tools|^\s*kc\(\)|printf|#", l)]
        res.check(not raw, f"{rel}: every kubectl call goes through kc() (an explicit kubeconfig file)", f"{rel}: kubectl called without kc(): {raw[:2]}")
    lib = code(read(root, "scripts/cd/lib.sh")) if exists(root, "scripts/cd/lib.sh") else ""
    res.check('kubectl --kubeconfig "${KUBECONFIG_FILE}"' in lib, "scripts/cd/lib.sh: kc() names the kubeconfig file", "scripts/cd/lib.sh: kc() must call kubectl --kubeconfig \"${KUBECONFIG_FILE}\"")
    pa = code(read(root, "scripts/cd/promote-apply.sh")) if exists(root, "scripts/cd/promote-apply.sh") else ""
    pushes = re.findall(r"git\s+push\b[^\n]*", pa)
    res.check(len(pushes) == 2 and all('"HEAD:refs/heads/${BRANCH}"' in p for p in pushes) and not any("${GH_TOKEN}" in p for p in pushes), "scripts/cd/promote-apply.sh: pushes HEAD to the branch only, the token is never in the push command line", f"scripts/cd/promote-apply.sh: git push must be `origin \"HEAD:refs/heads/${{BRANCH}}\"` (two forms: with and without the token header) and never carry the token: {pushes}")
    tok = [l for l in pa.splitlines() if "GH_TOKEN" in l and "x-access-token:%s" not in l and "-n \"${GH_TOKEN:-}\"" not in l]
    res.check(not tok, "scripts/cd/promote-apply.sh: the token is used only to build the environment of one git process", f"scripts/cd/promote-apply.sh: GH_TOKEN appears outside the environment of git: {tok[:2]}")
    ae = code(read(root, "scripts/cd/apply-env.sh")) if exists(root, "scripts/cd/apply-env.sh") else ""
    for needle, msg in (("check_published", "refuses a state that is not committed and published"), ("check_kubeconfig", "checks the identity of the cluster"), ("--dry-run=server", "validates on the server before it applies"), ("rollout status", "waits for the rollouts with a timeout"), ("--server-side", "applies server side")):
        res.check(needle in ae, f"scripts/cd/apply-env.sh: {msg}", f"scripts/cd/apply-env.sh must contain `{needle}` ({msg})")
    res.check("--prune" not in ae and "prune" not in re.sub(r"#.*", "", ae).replace("Nothing is pruned", ""), "scripts/cd/apply-env.sh: nothing is pruned (decision D-2)", "scripts/cd/apply-env.sh must not prune (decision D-2)")


def check_real_runs(root, res):
    for rel in ("scripts/cd/tests/real-runs.sh", "scripts/cd/tests/real-platform-runs.sh", "scripts/cd/tests/real-monitoring-runs.sh"):
        check_real_run(root, res, rel)
    check_grafana_window(root, res)


def check_grafana_window(root, res):
    rel = "scripts/cd/tests/grafana_window.py"
    if not exists(root, rel):
        res.check(False, "", f"{rel} is missing")
        return
    c = code(read(root, rel))
    res.check('("127.0.0.1", a.port)' in c and '"--address", "127.0.0.1"' in c and "0.0.0.0" not in c, f"{rel}: listens on loopback only, and so does its port-forward", f"{rel}: must bind 127.0.0.1 only (never 0.0.0.0)")
    res.check("is not loopback" in c and "REFUSING" in c, f"{rel}: refuses a kubeconfig whose API server is not loopback", f"{rel}: must refuse a non-loopback API server")
    res.check(not re.search(r"print\([^)]*password", c) and not re.search(r"(write|dump)\([^)]*(password|auth)\b", c), f"{rel}: the password is never printed or written", f"{rel}: must not print or write the password")
    res.check("seconds" in c and "Timer" in c, f"{rel}: stops by itself", f"{rel}: must stop after --seconds")


def check_real_run(root, res, rel):
    if not exists(root, rel):
        res.check(False, "", f"{rel} is missing")
        return
    c = code(read(root, rel))
    res.check(re.search(r"^set -euo pipefail", c, re.M) is not None, f"{rel}: set -euo pipefail", f"{rel}: must start with set -euo pipefail")
    for what in ("masked failure", "context switch", "kubeconfig secret"):
        res.check(not re.search(FORBIDDEN[what], c), f"{rel}: no {what}", f"{rel}: contains {what}")
    res.check(not re.search(r"pending_deployments|--admin\b|gh\s+pr\s+review|--approve", c), f"{rel}: never approves anything (the owner approves the production job in the UI)", f"{rel}: must not approve a deployment or a pull request")
    p = subprocess.run(["bash", os.path.join(root, rel), "--phase", "prepare", "--evidence", "/nonexistent-evidence-dir"], cwd=root, capture_output=True, text=True, timeout=60)
    res.check(p.returncode == 2 and "REFUSING" in p.stderr and not os.path.exists("/nonexistent-evidence-dir"), f"{rel} refuses to run without --github, before it creates anything (exit 2)", f"{rel} must refuse without --github with exit 2 (exit {p.returncode}: {p.stderr.strip()[:100]!r})")


def check_crds_in_tests(root, res):
    # the applications render HTTPRoutes (spec 006a): a cluster without the Gateway API CRDs rejects them, so every test that applies applications installs the pinned bundle
    for rel in ("scripts/cd/tests/acceptance.sh", "scripts/cd/tests/real-runs.sh"):
        if not exists(root, rel):
            continue
        res.check(re.search(r"scripts/platform/gateway-api-crds\.sh\"\s+--apply", read(root, rel)) is not None, f"{rel} installs the pinned Gateway API CRDs on every cluster",
                  f"{rel} must run scripts/platform/gateway-api-crds.sh --apply on every cluster before the applications are applied (spec 006a)")


def check_rest(root, res):
    lg = read(root, "runner/tests/static_checks.py") if exists(root, "runner/tests/static_checks.py") else ""
    m = re.search(r"LEGACY_HOSTED_KUBECONFIG = \(([^)]*)\)", lg)
    res.check(m is not None and "deploy-apps.yaml" not in m.group(1) and "promote-apps.yaml" not in m.group(1), "the legacy list of the runner checks no longer holds deploy-apps and promote-apps", "runner/tests/static_checks.py: deploy-apps.yaml and promote-apps.yaml must leave LEGACY_HOSTED_KUBECONFIG")
    missing = [f for f in ("scripts/cd/tests/stub_test.py", "scripts/cd/tests/acceptance.sh", "scripts/cd/tests/evidence_tables.py", "scripts/cd/tests/fixtures/servicemonitor-crd.yaml", CHECKS_WF, "docs/cd.md", "docs/decisions/005-push-cd.md") if not exists(root, f)]
    res.check(not missing, "the tests, the CI workflow and the documents exist", f"missing: {missing}")
    ci = code(read(root, CHECKS_WF)) if exists(root, CHECKS_WF) else ""
    res.check(all(w in ci for w in ("scripts/cd/tests/static-checks.sh --self-test", "scripts/cd/tests/stub_test.py --self-test", "scripts/cd/tests/acceptance.sh")), "cd-checks.yaml runs the static checks, the stub test with their self-tests and the acceptance test", "cd-checks.yaml must run the static checks, the stub test with their self-tests and the acceptance test")
    d = read(root, "docs/cd.md") if exists(root, "docs/cd.md") else ""
    need = ("apply-env.sh", "promote-apply.sh", "Git is ahead", "prun", "Environment", "origin/main", "ServiceMonitor", "reconcil")
    res.check(all(w in d for w in need), "docs/cd.md covers the scripts, the failure model, the limits (no pruning, no reconciliation) and the CRD prerequisite", f"docs/cd.md must mention {[w for w in need if w not in d]}")


def run_checks(root):
    res = Result()
    check_deploy(root, res)
    check_promote(root, res)
    check_scripts(root, res)
    check_real_runs(root, res)
    check_crds_in_tests(root, res)
    check_rest(root, res)
    platform_checks.check_all(sys.modules[__name__], root, res, check_workflow_common)
    monitoring_checks.check_all(sys.modules[__name__], root, res, check_workflow_common)
    events_checks.check_all(sys.modules[__name__], root, res, check_workflow_common)
    return res


def self_test():
    failed = 0
    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        for p in ("scripts/cd", ".github", "docs", "runner/tests", "infrastructure", "kind", "scripts/platform", ".quality-gates", "scripts/parity-files.txt", "versions.env", "Makefile", "scripts/events", "apps", "specs/008-push-instrumentation"):
            s = os.path.join(REPO, p)
            if os.path.isdir(s):
                shutil.copytree(s, os.path.join(base, p), ignore=shutil.ignore_patterns("__pycache__", ".tools"))
            elif os.path.exists(s):
                os.makedirs(os.path.dirname(os.path.join(base, p)), exist_ok=True)
                shutil.copy2(s, os.path.join(base, p))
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

        def create(rel, text):
            def f(root):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                with open(os.path.join(root, rel), "w", encoding="utf-8") as fh:
                    fh.write(text)
            return f

        def remove(rel):
            return lambda root: os.remove(os.path.join(root, rel))

        D, P = DEPLOY, PROMOTE
        AE, PA = "scripts/cd/apply-env.sh", "scripts/cd/promote-apply.sh"
        muts = [
            ("deploy has a pull_request trigger", sub(D, r"^on:\n", "on:\n  pull_request:\n    branches: [main]\n")),
            ("promote has an automatic trigger", sub(P, r"^on:\n", "on:\n  workflow_run:\n    workflows: ['Deploy Apps']\n    types: [completed]\n")),
            ("apply job on a hosted runner", sub(D, r"runs-on: \[self-hosted, linux, kind\]", "runs-on: ubuntu-latest")),
            ("apply job without an environment", sub(D, r"    environment: dev\n", "")),
            ("apply applies a commit other than the one with the tags", sub(D, r"ref: \$\{\{ needs\.tag\.outputs\.sha \}\}", "ref: main")),
            ("tag job with wider permissions", sub(D, r"    permissions:\n      contents: write\n    # One writer", "    permissions:\n      contents: write\n      packages: write\n    # One writer")),
            ("apply job may write", sub(D, r"(environment: dev\n    timeout-minutes: 30\n    permissions:\n      contents: )read", r"\1write")),
            ("deploy without a timeout", sub(D, r"    timeout-minutes: 30\n", "")),
            ("deploy without a concurrency group", sub(D, r"^concurrency:\n  group: deploy-apps-dev\n  cancel-in-progress: false\n", "")),
            ("deploy masks a failure", sub(D, r"^(          scripts/cd/apply-env\.sh --env dev[^\n]*)", r"\1 || true")),
            ("deploy in simulation mode", append(D, "\n      - run: echo 'simulation mode'\n")),
            ("deploy uses use-context", append(D, "\n      - run: kubectl config use-context kind-dev-cluster\n")),
            ("deploy with a kubeconfig secret", append(D, "\n      - run: echo ${{ secrets.KUBECONFIG }}\n")),
            ("deploy puts an output in a script", sub(D, r'printf \'%s\' "\$\{IMAGES\}" > images\.json\n          scripts/cd', 'printf \'%s\' "${{ needs.build.outputs.images }}" > images.json\n          scripts/cd')),
            ("deploy action unpinned", sub(D, r"(uses: actions/checkout)@[0-9a-f]{40}", r"\1@v4", count=2)),
            ("deploy applies from a branch other than main", sub(D, r"    if: github\.ref == 'refs/heads/main'\n    runs-on: \[self-hosted", "    runs-on: [self-hosted")),
            ("promote with a personal token", sub(P, r"GH_TOKEN: \$\{\{ github\.token \}\}", "GH_TOKEN: ${{ secrets.PAT }}")),
            ("promote carries [skip ci]", append(P, "\n      # message: promote [skip ci]\n") if False else sub(P, r"--verify-registry", "--verify-registry # [skip ci]")),
            ("promote without the registry check", sub(P, r" --verify-registry", "")),
            ("promote puts an input in a script", sub(P, r'--from "\$\{SOURCE\}"', '--from "${{ inputs.source }}"')),
            ("promote splits approval from the apply", sub(P, r"^jobs:\n  promote:", "jobs:\n  gate:\n    runs-on: ubuntu-latest\n    timeout-minutes: 1\n    steps:\n      - run: echo gate\n  promote:")),
            ("promote with the wrong target environment", sub(P, r"environment: \$\{\{ inputs\.target \}\}", "environment: qa")),
            ("promote may write more", sub(P, r"    permissions:\n      contents: write\n", "    permissions:\n      contents: write\n      pull-requests: write\n")),
            ("promote without a concurrency group", sub(P, r"^concurrency:\n  group: promote-\$\{\{ inputs\.target \}\}\n  cancel-in-progress: false\n", "")),
            ("apply-env masks a failure", append(AE, "\nfalse || true\n")),
            ("apply-env switches the context", append(AE, "\nkc config use-context x\n")),
            ("apply-env calls kubectl without kc", append(AE, "\nkubectl get nodes\n")),
            ("apply-env uses the KUBECONFIG variable", append(AE, '\nexport KUBECONFIG="${HOME}/.kube/config"\n')),
            ("apply-env prunes", sub(AE, r"--force-conflicts -f - <\"\$\{WORK\}/\$\{app\}\.yaml\" >\"\$\{WORK\}/\$\{app\}\.applied\"", "--force-conflicts --prune -l app -f - <\"${WORK}/${app}.yaml\" >\"${WORK}/${app}.applied\"")),
            ("apply-env without the published-state check", sub(AE, r"^check_published .*$", "")),
            ("apply-env without the server dry run", sub(AE, r"--dry-run=server", "--dry-run=none", count=0)),
            ("promote-apply forces the push", sub(PA, r"elif git push -q origin", "elif git push -f -q origin")),
            ("promote-apply stages everything", sub(PA, r"git add -- ", "git add -A ")),
            ("promote-apply puts the token in an argument", sub(PA, r'GIT_CONFIG_VALUE_0="\$\{auth\}"; git push -q origin "HEAD:refs/heads/\$\{BRANCH\}"\)', 'GIT_CONFIG_VALUE_0="${auth}"; git push -q "https://x:${GH_TOKEN}@github.com/x/y" "HEAD:refs/heads/${BRANCH}")')),
            ("legacy deploy-apps back in the runner list", sub("runner/tests/static_checks.py", r'LEGACY_HOSTED_KUBECONFIG = \(', 'LEGACY_HOSTED_KUBECONFIG = ("deploy-apps.yaml", ')),
            ("acceptance does not install the Gateway API CRDs", sub("scripts/cd/tests/acceptance.sh", r'gateway-api-crds\.sh" --apply', 'gateway-api-crds.sh" --check')),
            ("real-runs does not install the Gateway API CRDs", sub("scripts/cd/tests/real-runs.sh", r'gateway-api-crds\.sh" --apply', 'gateway-api-crds.sh" --check')),
            ("real-runs approves the production job", append("scripts/cd/tests/real-runs.sh", "\ngh api -X POST repos/x/y/actions/runs/1/pending_deployments\n")),
            ("real-platform-runs approves the production job", append("scripts/cd/tests/real-platform-runs.sh", "\ngh api -X POST repos/x/y/actions/runs/1/pending_deployments\n")),
            ("real-platform-runs runs without --github", sub("scripts/cd/tests/real-platform-runs.sh", r'\[ "\$\{GITHUB\}" = 1 \] \|\| \{ echo "REFUSING', '[ "${GITHUB}" = 1 ] || [ 1 = 1 ] || { echo "REFUSING')),
            ("real-monitoring-runs approves the production job", append("scripts/cd/tests/real-monitoring-runs.sh", "\ngh api -X POST repos/x/y/actions/runs/1/pending_deployments\n")),
            ("real-monitoring-runs runs without --github", sub("scripts/cd/tests/real-monitoring-runs.sh", r'\[ "\$\{GITHUB\}" = 1 \] \|\| \{ echo "REFUSING', '[ "${GITHUB}" = 1 ] || [ 1 = 1 ] || { echo "REFUSING')),
            ("real-monitoring-runs masks a failure", append("scripts/cd/tests/real-monitoring-runs.sh", "\nkind get clusters || true\n")),
            ("the Grafana window listens on every interface", sub("scripts/cd/tests/grafana_window.py", r'\("127\.0\.0\.1", a\.port\)', '("0.0.0.0", a.port)')),
            ("the Grafana window prints the password", append("scripts/cd/tests/grafana_window.py", "\nprint(password)\n")),
            ("real-runs runs without --github", sub("scripts/cd/tests/real-runs.sh", r'\[ "\$\{GITHUB\}" = 1 \] \|\| \{ echo "REFUSING', '[ "${GITHUB}" = 1 ] || [ 1 = 1 ] || { echo "REFUSING')),
            ("docs without the failure model", sub("docs/cd.md", r"Git is ahead", "Git leads", count=0)),
            ("CI without the acceptance test", sub(CHECKS_WF, r"scripts/cd/tests/acceptance\.sh", "echo skipped", count=0)),
        ]
        muts += platform_checks.mutations(sub, append, create, remove)
        muts += monitoring_checks.mutations(sub, append, create, remove)
        muts += events_checks.mutations(sub, append, create, remove)
        for name, mutate in muts:
            work = os.path.join(tmp, "m")
            if os.path.exists(work):
                shutil.rmtree(work)
            shutil.copytree(base, work)
            try:
                mutate(work)
            except (AssertionError, OSError) as e:
                print(f"FAIL self-test: cannot apply the drift '{name}': {e}")
                failed = 1
                continue
            r = run_checks(work)
            if r.fails:
                print(f"ok   self-test: '{name}' is caught")
            else:
                print(f"FAIL self-test: '{name}' was not detected")
                failed = 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=REPO)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    res = run_checks(a.root)
    print("\n".join(res.lines))
    print("cd static checks: all passed" if not res.fails else f"cd static checks: {res.fails} failure(s)")
    return 1 if res.fails else 0


if __name__ == "__main__":
    sys.exit(main())
