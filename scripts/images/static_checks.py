#!/usr/bin/env python3
"""Static checks of the image sources, the app contract, the overlays and the build workflow (spec 003).

usage: static_checks.py [--root DIR] | --self-test
Exit codes: 0 all checks passed | 1 at least one check failed | 2 usage error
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
ENVS = ("dev", "qa", "prod")
APPS = ("app1", "app2")
SHA_PIN = re.compile(r"^[0-9a-f]{40}$")
TAG_RE = re.compile(r"^sha-[0-9a-f]{7}$")


class Result:
    def __init__(self):
        self.fails = 0
        self.lines = []

    def ok(self, msg):
        self.lines.append(f"ok   {msg}")

    def fail(self, msg):
        self.fails += 1
        self.lines.append(f"FAIL {msg}")

    def check(self, cond, ok_msg, fail_msg):
        (self.ok if cond else self.fail)(ok_msg if cond else fail_msg)


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def images(root):
    rows = []
    path = os.path.join(root, "scripts/images/images.tsv")
    if not os.path.exists(path):
        return None
    for line in open(path, encoding="utf-8"):
        if line.strip() and not line.startswith("#"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 3:
                rows.append(tuple(parts))
    return rows


def contract_rows(root):
    """Rows of the table in docs/app-contract.md: | image | port | user | ..."""
    rows = {}
    if not exists(root, "docs/app-contract.md"):
        return rows
    for line in read(root, "docs/app-contract.md").splitlines():
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 3 and re.fullmatch(r"[a-z0-9-]+", cells[0]) and cells[1].isdigit():
            rows[cells[0]] = (cells[1], cells[2])
    return rows


def check_images(root, res):
    rows = images(root)
    if rows is None:
        res.fail("scripts/images/images.tsv is missing")
        return
    res.check(len(rows) >= 4, f"images.tsv lists {len(rows)} images", "images.tsv must list the four standard images")
    contract = contract_rows(root)
    res.check(bool(contract), "docs/app-contract.md has an image table", "docs/app-contract.md is missing or has no image table")
    for name, ctx, _kind in rows:
        df = f"{ctx}/Dockerfile"
        if not exists(root, df):
            res.fail(f"{name}: {df} is missing")
            continue
        text = read(root, df)
        code = [ln for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        froms = [ln for ln in code if ln.upper().startswith("FROM ")]
        bad = [ln for ln in froms if not re.search(r"@sha256:[0-9a-f]{64}", ln)]
        res.check(froms and not bad, f"{name}: every FROM is pinned by digest", f"{name}: FROM without @sha256 digest: {bad or 'no FROM'}")
        res.check(not re.search(r":latest\b", text), f"{name}: no latest reference", f"{name}: Dockerfile references :latest")
        users = [ln.split(None, 1)[1].strip() for ln in code if ln.upper().startswith("USER ")]
        res.check(bool(users) and users[-1] not in ("root", "0") and re.fullmatch(r"\d+(:\d+)?", users[-1]) is not None,
                  f"{name}: runs as a numeric non-root user ({users[-1] if users else ''})", f"{name}: the last USER must be a numeric non-root id (got {users[-1] if users else 'none'})")
        res.check(not re.search(r"\b(sudo|curl[^|\n]*\|\s*(ba)?sh|wget[^|\n]*\|\s*(ba)?sh)\b", text), f"{name}: no sudo or pipe-to-shell", f"{name}: sudo or pipe-to-shell in Dockerfile")
        res.check(exists(root, f"{ctx}/.dockerignore"), f"{name}: has .dockerignore", f"{name}: {ctx}/.dockerignore is missing")
        exposed = [p for ln in code if ln.upper().startswith("EXPOSE ") for p in re.findall(r"\d+", ln)]
        want = contract.get(name)
        res.check(want is not None and exposed == [want[0]], f"{name}: EXPOSE {exposed} equals the contract", f"{name}: EXPOSE {exposed} differs from the contract port {want[0] if want else 'missing row'}")
        if want and users:
            res.check(users[-1].split(":")[0] == want[1], f"{name}: user equals the contract", f"{name}: USER {users[-1]} differs from the contract user {want[1]}")
        req = f"{ctx}/requirements.txt"
        if exists(root, req):
            lines = [ln.strip() for ln in read(root, req).splitlines() if ln.strip() and not ln.strip().startswith("#")]
            loose = [ln for ln in lines if not re.fullmatch(r"[A-Za-z0-9_.\-]+==[0-9][A-Za-z0-9_.\-+!]*", ln)]
            res.check(bool(lines) and not loose, f"{name}: {len(lines)} dependencies pinned exactly", f"{name}: requirements not pinned with ==: {loose or 'empty file'}")
    extra = set(contract) - {r[0] for r in rows}
    res.check(not extra, "the contract lists no image that is not in images.tsv", f"the contract lists images not in images.tsv: {sorted(extra)}")


def load_yaml(root, rel):
    try:
        return yaml.safe_load(read(root, rel))
    except (OSError, yaml.YAMLError):
        return None


def check_manifests(root, res):
    image_names = {"app1": ["app1"], "app2": ["app2"], "php-web-app": ["php-web-app-fpm", "php-web-app-nginx"]}
    for app, imgs in image_names.items():
        if not exists(root, f"apps/{app}"):
            continue
        base_text = ""
        for f in glob.glob(os.path.join(root, f"apps/{app}/base/*.y*ml")):
            base_text += open(f, encoding="utf-8").read()
        for img in imgs:
            ref = f"ghcr.io/triplom/{img}"
            tagged = re.findall(re.escape(ref) + r":\S+", base_text)
            res.check(ref in base_text and not tagged, f"apps/{app}/base references {img} without a tag", f"apps/{app}/base must reference {ref} without a tag (found {tagged or 'no reference'})")
        res.check("imagePullSecrets" not in base_text, f"apps/{app}/base has no imagePullSecrets (public images)", f"apps/{app}/base contains imagePullSecrets")
        res.check(not re.search(r"docker\.io|:latest\b", base_text), f"apps/{app}/base: no Docker Hub or latest", f"apps/{app}/base references Docker Hub or latest")
        for env in ENVS:
            rel = f"apps/{app}/overlays/{env}/kustomization.yaml"
            doc = load_yaml(root, rel) if exists(root, rel) else None
            if doc is None:
                res.fail(f"{rel} is missing or not valid YAML")
                continue
            entries = {e.get("name"): e for e in (doc.get("images") or [])}
            for img in imgs:
                ref = f"ghcr.io/triplom/{img}"
                e = entries.get(ref)
                tag = str((e or {}).get("newTag", ""))
                res.check(e is not None and TAG_RE.fullmatch(tag) is not None and (e.get("newName") in (None, ref)),
                          f"{rel}: {img} -> {tag}", f"{rel}: images entry for {ref} must set newTag: sha-<7 hex> (got {tag or 'none'})")


def check_workflows(root, res):
    wfdir = os.path.join(root, ".github/workflows")
    files = sorted(glob.glob(os.path.join(wfdir, "*.y*ml")))
    for f in files:
        rel = os.path.relpath(f, root)
        text = open(f, encoding="utf-8").read()
        res.check(not re.search(r"docker\.io|DOCKERHUB", text), f"{rel}: no Docker Hub", f"{rel}: references Docker Hub")
        owned = os.path.basename(f) in ("build-images.yaml", "quality-gates.yaml") or "build-images.yaml" in text
        for m in re.finditer(r"^\s*-?\s*uses:\s*([^\s#]+)", text, re.M):
            ref = m.group(1)
            if ref.startswith("./") or not owned:
                continue
            pin = ref.split("@", 1)[1] if "@" in ref else ""
            res.check(bool(SHA_PIN.match(pin)), f"{rel}: {ref.split('@')[0]} pinned by commit SHA", f"{rel}: action {ref} must be pinned by a 40-hex commit SHA")
    build = os.path.join(wfdir, "build-images.yaml")
    if not os.path.exists(build):
        res.fail(".github/workflows/build-images.yaml is missing")
    else:
        text = open(build, encoding="utf-8").read()
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as e:
            res.fail(f"build-images.yaml is not valid YAML: {str(e).splitlines()[0]}")
            return
        on = doc.get(True, doc.get("on")) or {}
        res.check(all(k in on for k in ("pull_request", "workflow_dispatch", "workflow_call")) and "push" not in on,
                  "build-images.yaml: triggers pull_request, workflow_dispatch, workflow_call (callers own the push trigger)",
                  "build-images.yaml must trigger on pull_request, workflow_dispatch and workflow_call, and not on push")
        res.check((doc.get("permissions") or {}) == {"contents": "read"}, "build-images.yaml: workflow permissions are contents: read", "build-images.yaml: top-level permissions must be exactly contents: read")
        pk = [j for j, v in (doc.get("jobs") or {}).items() if (v.get("permissions") or {}).get("packages") == "write"]
        res.check(len(pk) >= 1, f"build-images.yaml: packages: write only at job level ({', '.join(pk)})", "build-images.yaml: the publishing job must declare packages: write")
        res.check("concurrency" in doc and all("timeout-minutes" in v for v in doc["jobs"].values()), "build-images.yaml: concurrency group and job timeouts", "build-images.yaml needs a concurrency group and a timeout on every job")
        res.check(not re.search(r"KUBECONFIG|argocd|kubectl config|self-hosted|docker/login-action|secrets\.(?!GITHUB_TOKEN)", text), "build-images.yaml: no kubeconfig, argocd, self-hosted runner, login action or secret", "build-images.yaml contains a forbidden credential or runner reference")
        res.check(((doc.get("defaults") or {}).get("run") or {}).get("shell") == "bash",
                  "build-images.yaml: default shell is bash (pipefail), so a failure before a pipe is not masked",
                  "build-images.yaml must set defaults.run.shell: bash (the default shell has no pipefail: 'build.sh | tee' would hide a failure)")
        res.check("scripts/images/build.sh" in text, "build-images.yaml calls scripts/images/build.sh", "build-images.yaml must call scripts/images/build.sh")
    for f in files:
        rel = os.path.relpath(f, root)
        text = open(f, encoding="utf-8").read()
        if "build-images.yaml" in text and os.path.basename(f) != "build-images.yaml":
            try:
                caller = yaml.safe_load(text) or {}
            except yaml.YAMLError as e:
                res.fail(f"{rel}: not valid YAML: {str(e).splitlines()[0]}")
                continue
            for job, v in (caller.get("jobs") or {}).items():
                jt = yaml.dump(v)
                if re.search(r"build-images\.yaml", jt) or "update-dev" in job or "overlay" in job:
                    res.check(not re.search(r"KUBECONFIG|argocd|kubectl|self-hosted", jt), f"{rel}: job {job} has no cluster credential or access", f"{rel}: job {job} references a cluster credential, kubectl, argocd or a self-hosted runner")


def check_tag_script(root, res):
    if not exists(root, "scripts/images/image-tag.sh"):
        res.fail("scripts/images/image-tag.sh is missing")
        return
    if not os.path.isdir(os.path.join(root, ".git")) and subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True).returncode != 0:
        res.ok("image-tag.sh present (not a git checkout: tag derivation not exercised)")
        return
    rows = images(root) or []
    for name, ctx, _ in rows:
        r = subprocess.run(["bash", os.path.join(root, "scripts/images/image-tag.sh"), name], capture_output=True, text=True, cwd=root)
        tree = subprocess.run(["git", "-C", root, "rev-parse", f"HEAD:{ctx}"], capture_output=True, text=True)
        want = "sha-" + tree.stdout.strip()[:7] if tree.returncode == 0 else None
        res.check(r.returncode == 0 and TAG_RE.fullmatch(r.stdout.strip() or "") is not None and (want is None or r.stdout.strip() == want),
                  f"{name}: image-tag.sh prints {r.stdout.strip()}", f"{name}: image-tag.sh failed or differs from the tree hash (rc={r.returncode}, out={r.stdout.strip()!r}, want={want})")


def visible_to_git(root, rel):
    """True when git would see the file (tracked, or untracked and not ignored). Always True outside a git work tree."""
    if not os.path.isdir(os.path.join(root, ".git")):
        return True
    r = subprocess.run(["git", "-C", root, "ls-files", "--cached", "--others", "--exclude-standard", "--", rel], capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == rel


def check_evidence_tracked(root, res):
    """Every file named by a specs/*/evidence/SHA256SUMS must exist and be visible to git (a .gitignore rule once hid evidence/build/)."""
    sums = sorted(glob.glob(os.path.join(root, "specs", "*", "evidence", "SHA256SUMS")))
    bad = []
    n = 0
    for s in sums:
        base = os.path.dirname(s)
        for line in open(s, encoding="utf-8"):
            parts = line.rstrip("\n").split(None, 1)
            if len(parts) != 2:
                continue
            name = parts[1][1:] if parts[1].startswith("*") else parts[1]
            name = name[2:] if name.startswith("./") else name
            rel = os.path.relpath(os.path.join(base, name), root)
            n += 1
            if not os.path.exists(os.path.join(root, rel)) or not visible_to_git(root, rel):
                bad.append(rel)
    res.check(not bad, f"evidence: all {n} files named by the SHA256SUMS of the specs exist and are visible to git",
              f"evidence: {len(bad)} file(s) named by a SHA256SUMS are missing or hidden by .gitignore (a fresh checkout cannot verify them): {bad[:3]}")


DEPENDABOT = ".github/dependabot.yml"
MIN_COOLDOWN_DAYS = 7


def pin_sources(root):
    """(kind, directory) of every pin source of the standard app set: Dockerfiles and requirements files below src/, the workflows."""
    out = []
    for dirpath, _dirs, files in sorted(os.walk(os.path.join(root, "src"))):
        rel = "/" + os.path.relpath(dirpath, root).replace(os.sep, "/")
        if "Dockerfile" in files:
            out.append(("docker", rel))
        if "requirements.txt" in files:
            out.append(("pip", rel))
    if os.path.isdir(os.path.join(root, ".github/workflows")):
        out.append(("github-actions", "/"))
    return out


def dependabot_updates(root):
    """{(ecosystem, directory): update} from .github/dependabot.yml, or None if the file is missing or unreadable."""
    doc = load_yaml(root, DEPENDABOT) if exists(root, DEPENDABOT) else None
    if not isinstance(doc, dict) or doc.get("version") != 2 or not isinstance(doc.get("updates"), list):
        return None
    out = {}
    for u in doc["updates"]:
        if not isinstance(u, dict):
            continue
        dirs = u.get("directories") or ([u["directory"]] if u.get("directory") else [])
        for d in dirs:
            out[(u.get("package-ecosystem"), d)] = u
    return out


def coverage(root):
    """Rows (kind, path, ecosystem, covered) for the evidence table."""
    ups = dependabot_updates(root) or {}
    return [(kind, path, kind, "yes" if (kind, path) in ups else "no") for kind, path in pin_sources(root)]


def check_dependabot(root, res):
    ups = dependabot_updates(root)
    if ups is None:
        res.fail(f"{DEPENDABOT} is missing, not valid YAML or not 'version: 2' with an 'updates' list")
        return
    res.ok(f"{DEPENDABOT}: version 2, {len(ups)} (ecosystem, directory) pairs")
    sources = pin_sources(root)
    for kind, path in sources:
        res.check((kind, path) in ups, f"dependabot covers {kind} {path}", f"dependabot.yml has no '{kind}' entry for {path} (a pin source outside the automation)")
    for (eco, d) in sorted(ups, key=str):
        if eco == "github-actions":
            res.check(d == "/", "dependabot: github-actions uses directory /", f"dependabot: github-actions must use directory /, not {d}")
            continue
        manifest = {"docker": "Dockerfile", "pip": "requirements.txt"}.get(eco)
        if manifest is None:
            res.fail(f"dependabot: ecosystem '{eco}' ({d}) has no pin source in this repository")
        else:
            res.check(exists(root, f"{d.lstrip('/')}/{manifest}"), f"dependabot: {eco} {d} exists", f"dependabot: {eco} directory {d} has no {manifest} (typo: Dependabot would not update it)")
    for key, u in sorted(ups.items(), key=str):
        eco, d = key
        label = f"dependabot {eco} {d}"
        interval = (u.get("schedule") or {}).get("interval")
        res.check(bool(interval), f"{label}: schedule {interval}", f"{label}: no schedule.interval")
        res.check("deps" in (u.get("labels") or []), f"{label}: label deps", f"{label}: labels must contain 'deps'")
        days = (u.get("cooldown") or {}).get("default-days")
        res.check(isinstance(days, int) and days >= MIN_COOLDOWN_DAYS, f"{label}: cooldown {days} days", f"{label}: cooldown.default-days must be an integer >= {MIN_COOLDOWN_DAYS} (is {days!r})")
        res.check(bool((u.get("commit-message") or {}).get("prefix")), f"{label}: commit prefix {(u.get('commit-message') or {}).get('prefix')}", f"{label}: commit-message.prefix is required (Conventional Commits)")


def run_checks(root):
    res = Result()
    check_images(root, res)
    check_manifests(root, res)
    check_workflows(root, res)
    check_tag_script(root, res)
    check_dependabot(root, res)
    check_evidence_tracked(root, res)
    return res


def self_test():
    failed = 0
    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "base")
        os.makedirs(base)
        for p in ("src", "apps", "docs", "scripts/images", ".github/workflows"):
            s = os.path.join(REPO, p)
            if os.path.exists(s):
                shutil.copytree(s, os.path.join(base, p), ignore=shutil.ignore_patterns("__pycache__", "tests"))
        if os.path.exists(os.path.join(REPO, DEPENDABOT)):
            shutil.copy2(os.path.join(REPO, DEPENDABOT), os.path.join(base, DEPENDABOT))
        subprocess.run(["git", "init", "-q", base], check=True)
        subprocess.run(["git", "-C", base, "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A"], check=True)
        subprocess.run(["git", "-C", base, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x"], check=True)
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

        muts = [
            ("FROM without digest", sub("src/app1/Dockerfile", r"(FROM \S+?)@sha256:[0-9a-f]{64}", r"\1")),
            ("latest in a Dockerfile", append("src/app2/Dockerfile", "\n# base: python:latest\nRUN echo python:latest\n")),
            ("root user", sub("src/app1/Dockerfile", r"^USER .*$", "USER root")),
            ("contract port drift", sub("docs/app-contract.md", r"\| `app1` \| 8080 \|", "| `app1` | 8081 |")),
            ("unpinned requirement", sub("src/app1/requirements.txt", r"^(\w+)==", r"\1>=")),
            ("overlay tag main", sub("apps/app1/overlays/dev/kustomization.yaml", r"newTag: \"?sha-[0-9a-f]{7}\"?", "newTag: main")),
            ("Docker Hub in a workflow", append(".github/workflows/build-images.yaml", "\n# push to docker.io/triplom\n")),
            ("unpinned action", sub(".github/workflows/build-images.yaml", r"(uses: actions/checkout)@[0-9a-f]{40}", r"\1@v4")),
            ("masked pipe (no pipefail shell)", sub(".github/workflows/build-images.yaml", r"^defaults:\n  run:\n    shell: bash\n", "")),
            ("new Dockerfile outside dependabot", lambda r: (os.makedirs(os.path.join(r, "src/newapp")), open(os.path.join(r, "src/newapp/Dockerfile"), "w").write("FROM scratch\n"))),
            ("new requirements file outside dependabot", lambda r: (os.makedirs(os.path.join(r, "src/newpy")), open(os.path.join(r, "src/newpy/requirements.txt"), "w").write("flask==3.0.0\n"))),
            ("dependabot directory misspelled", sub(DEPENDABOT, r"/src/app1", "/src/appl")),
            ("dependabot without github-actions", sub(DEPENDABOT, r"package-ecosystem: \"?github-actions\"?", "package-ecosystem: npm")),
            ("dependabot without schedule", sub(DEPENDABOT, r"^(\s+)schedule:\n\s+interval: \"?weekly\"?\n(\s+day: \"?monday\"?\n)?", "")),
            ("dependabot without label", sub(DEPENDABOT, r"labels: \[\"?deps\"?\]", "labels: []")),
            ("dependabot cooldown too short", sub(DEPENDABOT, r"default-days: \d+", "default-days: 1")),
            ("evidence file hidden by .gitignore", lambda r: (open(os.path.join(r, ".gitignore"), "w").write("build/\n"), os.makedirs(os.path.join(r, "specs/999-x/evidence/build")),
                                                              open(os.path.join(r, "specs/999-x/evidence/build/x.json"), "w").write("{}\n"),
                                                              open(os.path.join(r, "specs/999-x/evidence/SHA256SUMS"), "w").write("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  ./build/x.json\n"))),
            ("evidence file missing", lambda r: (os.makedirs(os.path.join(r, "specs/999-x/evidence")),
                                                 open(os.path.join(r, "specs/999-x/evidence/SHA256SUMS"), "w").write("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  ./gone.json\n"))),
            ("dependabot without commit prefix", sub(DEPENDABOT, r"prefix: \"?[a-z]+\(deps\)\"?", "prefix: \"\"")),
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
    ap.add_argument("--coverage", action="store_true", help="print the tab-separated coverage of the pin sources by dependabot.yml")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if a.coverage:
        print("kind\tpath\tecosystem\tcovered")
        for row in coverage(os.path.abspath(a.root)):
            print("\t".join(row))
        return 0
    res = run_checks(os.path.abspath(a.root))
    print("\n".join(res.lines))
    if res.fails:
        print(f"image static checks: {res.fails} failure(s)")
        return 1
    print("image static checks: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
