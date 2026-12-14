#!/usr/bin/env python3
"""Static checks of the self-hosted runner and credential model (spec 004).

usage: static_checks.py [--root DIR] [--self-test]
Each check prints "ok   ..." or "FAIL ..."; exit 1 when any failed. --self-test applies one deliberate drift at a time to a copy of the
repository and requires the checks to fail for each.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPTS = ("runner/setup-runner.sh", "runner/teardown-runner.sh", "runner/publish-kubeconfigs.sh", "runner/environments.sh", "runner/settings.sh", "runner/lib/common.sh")
UNIT = "runner/gh-runner.service.tmpl"
UNIT_REQUIRED = ("User=gh-runner", "NoNewPrivileges=yes", "ProtectHome=yes", "ProtectSystem=strict", "PrivateTmp=yes", "PrivateDevices=yes", "ProtectKernelTunables=yes",
                 "ProtectKernelModules=yes", "ProtectControlGroups=yes", "RestrictSUIDSGID=yes", "CapabilityBoundingSet=", "LockPersonality=yes")
UNIT_FORBIDDEN = (r"^User=(?!gh-runner\b)", r"^SupplementaryGroups=.*\bdocker\b", r"^Group=(docker|root|sudo)\b", r"^AmbientCapabilities=\S", r"^CapabilityBoundingSet=\S", r"^PermissionsStartOnly")
KEYS = ("RUNNER_VERSION", "RUNNER_URL", "RUNNER_SHA256", "RUNNER_USER", "RUNNER_BASE_DIR", "RUNNER_EXTRA_LABELS", "RUNNER_REPO")
# Legacy workflows (replaced by specs 006 and 007; deploy-apps and promote-apps by spec 005) that still use a kubeconfig on a hosted runner; the list only shrinks and a stale entry fails.
LEGACY_HOSTED_KUBECONFIG = ("deploy-infrastructure.yaml", "deploy-monitoring.yaml")
SELF_HOSTED_LABELS = ["self-hosted", "linux", "kind"]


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


def load_yaml_text(text):
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError:
        return None


def versions(root):
    out = {}
    if exists(root, "runner/versions.env"):
        for line in read(root, "runner/versions.env").splitlines():
            m = re.match(r"^([A-Z0-9_]+)=(\S*)$", line)
            if m:
                out[m.group(1)] = m.group(2)
    return out


def visible_to_git(root, rel):
    if not os.path.isdir(os.path.join(root, ".git")):
        return True
    r = subprocess.run(["git", "-C", root, "ls-files", "--cached", "--others", "--exclude-standard", "--", rel], capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == rel


def strip_comment(line):
    return line.split("#", 1)[0] if re.match(r"^\s*#", line) else line


def check_versions(root, res, v):
    res.check(exists(root, "runner/versions.env"), "runner/versions.env exists", "runner/versions.env is missing")
    for k in KEYS:
        res.check(bool(v.get(k)), f"versions.env defines {k}", f"versions.env does not define {k}")
    ver = v.get("RUNNER_VERSION", "")
    res.check(re.fullmatch(r"\d+\.\d+\.\d+", ver) is not None, f"RUNNER_VERSION {ver} is a full version", "RUNNER_VERSION must look like 2.338.2")
    res.check(re.fullmatch(r"[0-9a-f]{64}", v.get("RUNNER_SHA256", "")) is not None, "RUNNER_SHA256 is a SHA-256", "RUNNER_SHA256 must be 64 hex characters")
    want = f"https://github.com/actions/runner/releases/download/v{ver}/actions-runner-linux-x64-{ver}.tar.gz"
    res.check(v.get("RUNNER_URL", "").replace("${RUNNER_VERSION}", ver) == want, "RUNNER_URL is the release asset of the pinned version", f"RUNNER_URL must be {want}")
    res.check(v.get("RUNNER_USER") == "gh-runner", "RUNNER_USER is gh-runner", "RUNNER_USER must be gh-runner")
    res.check(v.get("RUNNER_BASE_DIR") == "/srv/gh-runner", "RUNNER_BASE_DIR is /srv/gh-runner", "RUNNER_BASE_DIR must be /srv/gh-runner")
    res.check(v.get("RUNNER_EXTRA_LABELS") == "kind", "the only custom label is kind (with the default self-hosted, linux, x64)", "RUNNER_EXTRA_LABELS must be kind")
    res.check(v.get("RUNNER_REPO") == "triplom/infrastructure-repo", "the runner is registered to triplom/infrastructure-repo only", "RUNNER_REPO must be triplom/infrastructure-repo (one repository, never an account)")


def check_unit(root, res):
    if not exists(root, UNIT):
        res.check(False, "", f"{UNIT} is missing")
        return
    text = "\n".join(strip_comment(l) for l in read(root, UNIT).splitlines())
    lines = text.splitlines()
    for opt in UNIT_REQUIRED:
        res.check(opt in lines, f"unit: {opt}", f"unit: {opt} is missing (hardening of the runner service)")
    for pat in UNIT_FORBIDDEN:
        res.check(re.search(pat, text, re.M) is None, f"unit: no line matches {pat}", f"unit: a forbidden setting matches {pat}")
    rw = [l for l in lines if l.startswith("ReadWritePaths=")]
    res.check(len(rw) == 1 and "/srv/gh-runner/runner" in rw[0] and "/home" not in rw[0], "unit: writes only below /srv/gh-runner/runner", "unit: ReadWritePaths must be exactly the runner directory")


def check_scripts(root, res):
    patterns = [l for l in read(root, "runner/tests/forbidden-patterns.txt").splitlines() if l.strip() and not l.startswith("#")] if exists(root, "runner/tests/forbidden-patterns.txt") else []
    res.check(bool(patterns), "forbidden-patterns.txt is present", "runner/tests/forbidden-patterns.txt is missing")
    res.check(not any("[[:" in p for p in patterns), "forbidden patterns use Python syntax", "forbidden-patterns.txt: POSIX classes do not work in Python (use \\s)")
    for rel in SCRIPTS:
        if not exists(root, rel):
            res.check(False, "", f"{rel} is missing")
            continue
        res.check(visible_to_git(root, rel), f"{rel}: visible to git", f"{rel}: ignored by .gitignore, so it would never be committed")
        text = "\n".join(strip_comment(l) for l in read(root, rel).splitlines())
        bad = [p for p in patterns if re.search(p, text, re.M)]
        res.check(not bad, f"{rel}: no forbidden pattern", f"{rel}: forbidden pattern(s) {bad}")
        res.check(rel.endswith("common.sh") or re.search(r"^set -euo pipefail", text, re.M) is not None, f"{rel}: set -euo pipefail", f"{rel}: must set -euo pipefail")
    if exists(root, "runner/setup-runner.sh"):
        s = "\n".join(strip_comment(l) for l in read(root, "runner/setup-runner.sh").splitlines())  # code only: a flag mentioned in a comment is not a flag
        res.check("--disableupdate" in s and "--unattended" in s, "setup: config.sh with --unattended --disableupdate (the version stays the pin)", "setup-runner.sh must call config.sh with --unattended and --disableupdate")
        res.check(re.search(r"sha256sum", s) is not None, "setup: verifies the tarball checksum", "setup-runner.sh must verify the SHA-256 of the tarball")
        res.check(re.search(r"useradd[^\n]*--system", s) is not None and "nologin" in s, "setup: system user with no login shell", "setup-runner.sh must create a system user with a nologin shell")
        res.check(re.search(r"https://github\.com/\$\{?RUNNER_REPO\}?", s) is not None, "setup: registers to RUNNER_REPO only", "setup-runner.sh must register with --url https://github.com/${RUNNER_REPO}")


def workflow_jobs(root):
    for path in sorted(glob.glob(os.path.join(root, ".github/workflows/*.y*ml"))):
        doc = load_yaml_text(open(path, encoding="utf-8").read())
        if not isinstance(doc, dict):
            continue
        on = doc.get(True, doc.get("on"))
        triggers = list(on.keys()) if isinstance(on, dict) else ([on] if isinstance(on, str) else list(on or []))
        yield os.path.basename(path), doc, triggers


def is_self_hosted(runs_on):
    labels = runs_on if isinstance(runs_on, list) else [runs_on]
    return any(isinstance(l, str) and l in ("self-hosted", "kind") for l in labels)


def check_workflows(root, res):
    legacy_seen = set()
    smoke = False
    for name, doc, triggers in workflow_jobs(root):
        for job_id, job in (doc.get("jobs") or {}).items():
            runs_on = job.get("runs-on")
            where = f"{name} job {job_id}"
            if is_self_hosted(runs_on):
                res.check(not {"pull_request", "pull_request_target"} & set(triggers), f"{where}: self-hosted job without a pull-request trigger", f"{where}: a self-hosted job must not run on pull_request or pull_request_target (a fork would run code on the host)")
                res.check(runs_on == SELF_HOSTED_LABELS, f"{where}: runs-on {SELF_HOSTED_LABELS}", f"{where}: runs-on must be exactly {SELF_HOSTED_LABELS}")
                res.check(bool(job.get("environment")), f"{where}: declares an environment (approval gate and branch policy)", f"{where}: a self-hosted job must declare environment:")
            else:
                text = yaml.dump(job)
                if job_id == "hosted-negative":
                    smoke = True
                    res.check("127.0.0.1" in text and "6443" in text, f"{where}: probes the loopback API port", f"{where}: the hosted negative job must probe 127.0.0.1:6443")
                elif re.search(r"KUBECONFIG|kubeconfig|/srv/gh-runner", text):
                    if name in LEGACY_HOSTED_KUBECONFIG:
                        legacy_seen.add(name)
                    else:
                        res.check(False, "", f"{where}: a job on a hosted runner uses a kubeconfig (hosted jobs never see cluster credentials)")
    res.check(smoke, "runner-smoke has the hosted negative job", "a workflow must define the job hosted-negative (proof that a hosted job has no cluster access)")
    for n in LEGACY_HOSTED_KUBECONFIG:
        res.check(n in legacy_seen, f"legacy workflow {n} still needs its exemption (spec 005 replaces it)",
                  f"legacy workflow {n} no longer uses a kubeconfig on a hosted runner (or is gone): remove it from LEGACY_HOSTED_KUBECONFIG so the list only shrinks")


def check_smoke_workflow(root, res):
    path = ".github/workflows/runner-smoke.yaml"
    if not exists(root, path):
        res.check(False, "", f"{path} is missing")
        return
    text = read(root, path)
    doc = load_yaml_text(text) or {}
    on = doc.get(True, doc.get("on"))
    res.check(isinstance(on, dict) and list(on.keys()) == ["workflow_dispatch"], "runner-smoke: workflow_dispatch only", "runner-smoke.yaml must be triggered by workflow_dispatch only")
    res.check((doc.get("permissions") or {}) == {"contents": "read"}, "runner-smoke: permissions contents: read", "runner-smoke.yaml: workflow permissions must be exactly contents: read")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", text) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, "runner-smoke: actions pinned by commit SHA", f"runner-smoke: unpinned actions {unpinned}")
    res.check("/srv/gh-runner/kubeconfig/" in text, "runner-smoke: reads the published kubeconfigs", "runner-smoke must use /srv/gh-runner/kubeconfig/<env>-cluster.kubeconfig")


def check_no_credential_files(root, res):
    bad = []
    for rel in ("actions-runner", ".env", ".credentials", ".credentials_rsaparams", ".runner"):
        if os.path.exists(os.path.join(root, rel)):
            bad.append(rel)
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", ".tools", ".kube", "node_modules")]
        for f in files:
            if f.endswith(".kubeconfig") or f in (".credentials", ".credentials_rsaparams"):
                bad.append(os.path.relpath(os.path.join(dirpath, f), root))
    res.check(not bad, "no runner or credential file in the repository tree", f"credential files inside the repository tree (they belong outside it; docs/runner.md): {bad[:4]}")


def check_docs(root, res, v):
    docs = read(root, "docs/runner.md") if exists(root, "docs/runner.md") else ""
    res.check(f"v{v.get('RUNNER_VERSION', '?')}" in docs and "gh-runner" in docs and "/srv/gh-runner/kubeconfig" in docs, "docs/runner.md names the pinned version, the user and the kubeconfig directory", "docs/runner.md must name the pinned runner version, gh-runner and /srv/gh-runner/kubeconfig")
    agents = read(root, "AGENTS.md") if exists(root, "AGENTS.md") else ""
    res.check("Do not touch `actions-runner/`" not in agents, "AGENTS.md no longer tells agents to keep credential files in the tree", "AGENTS.md still says not to touch actions-runner/ or .env: those files must not exist (docs/runner.md)")


def run_checks(root):
    res = Result()
    v = versions(root)
    check_versions(root, res, v)
    check_unit(root, res)
    check_scripts(root, res)
    check_workflows(root, res)
    check_smoke_workflow(root, res)
    check_no_credential_files(root, res)
    check_docs(root, res, v)
    return res


def self_test():
    failed = 0
    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        for p in ("runner", "docs", ".github/workflows"):
            s = os.path.join(REPO, p)
            if os.path.exists(s):
                shutil.copytree(s, os.path.join(base, p), ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("AGENTS.md", ".gitignore"):
            if os.path.exists(os.path.join(REPO, f)):
                shutil.copy2(os.path.join(REPO, f), os.path.join(base, f))
        subprocess.run(["git", "init", "-q", base], check=True)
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

        def write(rel, text):
            def f(root):
                os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
                open(os.path.join(root, rel), "w", encoding="utf-8").write(text)
            return f

        evil = ("name: evil\non:\n  pull_request:\n  workflow_dispatch:\njobs:\n  go:\n    runs-on: [self-hosted, linux, kind]\n    environment: dev\n    steps:\n      - run: echo hi\n")
        evil2 = ("name: evil2\non: [workflow_dispatch]\njobs:\n  go:\n    runs-on: ubuntu-latest\n    steps:\n      - run: kubectl --kubeconfig /srv/gh-runner/kubeconfig/dev-cluster.kubeconfig get nodes\n")
        evil3 = evil.replace("    environment: dev\n", "").replace("  pull_request:\n", "")
        evil4 = evil.replace("  pull_request:\n", "").replace("[self-hosted, linux, kind]", "[self-hosted, linux, x64]")
        muts = [
            ("unit without NoNewPrivileges", sub(UNIT, r"^NoNewPrivileges=yes\n", "")),
            ("unit without ProtectHome", sub(UNIT, r"^ProtectHome=yes\n", "")),
            ("unit runs as another user", sub(UNIT, r"^User=gh-runner", "User=marcel")),
            ("unit with the docker group", append(UNIT, "\nSupplementaryGroups=docker\n")),
            ("unit with capabilities", sub(UNIT, r"^CapabilityBoundingSet=\s*$", "CapabilityBoundingSet=CAP_SYS_ADMIN")),
            ("unit writes to /home", sub(UNIT, r"^ReadWritePaths=.*$", "ReadWritePaths=/srv/gh-runner/runner /home")),
            ("runner checksum malformed", sub("runner/versions.env", r"^RUNNER_SHA256=[0-9a-f]+", "RUNNER_SHA256=abc")),
            ("runner URL of another version", sub("runner/versions.env", r"^RUNNER_URL=.*$", "RUNNER_URL=https://github.com/actions/runner/releases/download/v2.300.0/actions-runner-linux-x64-2.300.0.tar.gz")),
            ("runner registered to an account", sub("runner/versions.env", r"^RUNNER_REPO=.*$", "RUNNER_REPO=triplom")),
            ("apt in the setup script", append("runner/setup-runner.sh", "\napt-get install -y libicu74\n")),
            ("masked failure in the setup script", append("runner/setup-runner.sh", "\nfalse || true\n")),
            ("docker group for the runner user", append("runner/setup-runner.sh", "\nusermod -aG docker gh-runner\n")),
            ("sudoers entry", append("runner/setup-runner.sh", "\necho 'gh-runner ALL=(ALL) NOPASSWD:ALL' >/etc/sudoers.d/gh\n")),
            ("trace mode in the setup script", append("runner/setup-runner.sh", "\nset -x\n")),
            ("token echoed", append("runner/setup-runner.sh", "\necho \"${RUNNER_REGISTRATION_TOKEN}\"\n")),
            ("no --disableupdate", sub("runner/setup-runner.sh", r"--disableupdate", "", count=0)),
            ("no checksum verification", sub("runner/setup-runner.sh", r"sha256sum", "true", count=0)),
            ("self-hosted job on pull_request", write(".github/workflows/evil.yaml", evil)),
            ("hosted job with a kubeconfig", write(".github/workflows/evil2.yaml", evil2)),
            ("self-hosted job without environment", write(".github/workflows/evil3.yaml", evil3)),
            ("self-hosted job with other labels", write(".github/workflows/evil4.yaml", evil4)),
            ("smoke workflow on pull_request", sub(".github/workflows/runner-smoke.yaml", r"^on:\n  workflow_dispatch:", "on:\n  pull_request:\n  workflow_dispatch:")),
            ("runner directory in the tree", write("actions-runner/.credentials", "x\n")),
            ("kubeconfig file in the tree", write("secrets/dev.kubeconfig", "x\n")),
            ("AGENTS.md keeps credential files", append("AGENTS.md", "\n- Do not touch `actions-runner/` or `.env` (local, ignored, contain credentials).\n")),
            ("docs without the version", sub("docs/runner.md", r"v\d+\.\d+\.\d+", "v0.0.0", count=0)),
            ("script hidden by .gitignore", lambda r: (append(".gitignore", "\nrunner/lib/\n")(r))),
        ]
        for name, fn in muts:
            work = os.path.join(tmp, "work")
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(base, work, symlinks=True)
            try:
                fn(work)
            except (AssertionError, OSError) as e:
                print(f"FAIL self-test: cannot apply the drift '{name}': {e}")
                failed = 1
                continue
            r = run_checks(work)
            if r.fails:
                print(f"ok   self-test: '{name}' is detected")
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
    res = run_checks(os.path.abspath(a.root))
    print("\n".join(l for l in res.lines if l.strip() != "ok"))
    if res.fails:
        print(f"runner static checks: {res.fails} failure(s)")
        return 1
    print("runner static checks: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
