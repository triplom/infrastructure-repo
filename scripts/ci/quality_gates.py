#!/usr/bin/env python3
"""CI quality gates runner (spec 001-ci-quality-gates). Python 3 standard library only.

Runs the mandatory gates of constitution principle VI with the pinned tools in .tools/ (never global tools),
applies the ratchet over known legacy failures and writes a JSON report.

  quality_gates.py                      run all gates
  quality_gates.py --gate shellcheck    run selected gates
  quality_gates.py --list               list gates
  quality_gates.py --self-test          prove every gate fails on bad input and passes on good input
  quality_gates.py --update-baseline    rewrite .quality-gates/known-failures.txt from the current failures

Exit codes: 0 ok, 1 gate failures, 2 usage / missing or wrong tool.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT = pathlib.Path(__file__).resolve()
REPO = SCRIPT.parents[2]
TOOLS = REPO / ".tools"
BIN = TOOLS / "bin"
VERSIONS_FILE = REPO / "versions.env"
BASELINE_REL = ".quality-gates/known-failures.txt"
FINDINGS_REL = ".quality-gates/rule-findings.txt"

# Single place for exclusions (documented in docs/ci-gates.md).
EXCLUDES = (".specify/", ".opencode/", ".tools/", "actions-runner/", "scripts/ci/tests/fixtures/", "specs/")

GATES = ["shellcheck", "actionlint", "yamllint", "gitleaks", "kustomize", "kubeconform", "helm", "constitution-lint"]
GATE_TOOLS = {
    "shellcheck": ["shellcheck"],
    "actionlint": ["actionlint", "shellcheck"],
    "yamllint": ["yamllint"],
    "gitleaks": ["gitleaks"],
    "kustomize": ["kustomize"],
    "kubeconform": ["kustomize", "kubeconform", "helm"],
    "helm": ["helm"],
    "constitution-lint": [],
}
VERSION_CMD = {  # tool -> (argv, versions.env key, formatter of the expected substring)
    "shellcheck": (["shellcheck", "--version"], "SHELLCHECK_VERSION", lambda v: f"version: {v}"),
    "actionlint": (["actionlint", "-version"], "ACTIONLINT_VERSION", lambda v: v),
    "yamllint": (["yamllint", "--version"], "YAMLLINT_VERSION", lambda v: f"yamllint {v}"),
    "gitleaks": (["gitleaks", "version"], "GITLEAKS_VERSION", lambda v: v),
    "kustomize": (["kustomize", "version"], "KUSTOMIZE_VERSION", lambda v: f"v{v}"),
    "kubeconform": (["kubeconform", "-v"], "KUBECONFORM_VERSION", lambda v: f"v{v}"),
    "helm": (["helm", "version", "--short"], "HELM_VERSION", lambda v: f"v{v}"),
}

LINT_RULES = [
    ("IV-masked-failure", re.compile(r"\|\|\s*true\b|continue-on-error:\s*true\b")),
    ("IV-simulation", re.compile(r"simulation mode", re.I)),
    ("IV-validate-false", re.compile(r"--validate=false")),
    ("I-mutable-reference", re.compile(r":latest\b|releases/latest\b|/stable/manifests|stable\.txt|@latest\b")),
    ("I-floating-revision", re.compile(r"targetRevision:\s*[\"']?(HEAD|main|master)[\"']?\s*$")),
    ("IX-use-context", re.compile(r"kubectl\s+config\s+(use-context|set-context)\b")),
]
WAIVER = re.compile(r"qg-allow:\s*([A-Za-z0-9-]+)")


@dataclasses.dataclass
class Result:
    gate: str
    target: str
    rule: str
    ok: bool
    detail: str = ""
    status: str = ""  # filled by the ratchet: pass | known | fail | stale

    @property
    def key(self):
        return (self.gate, self.target, self.rule)


# ----------------------------------------------------------------------------- environment


def read_versions(path: pathlib.Path = VERSIONS_FILE) -> dict:
    values: dict = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = re.sub(r"\$\{(\w+)\}", lambda m: values.get(m.group(1), ""), v)
        values[k.strip()] = v.strip()
    return values


def tool_env() -> dict:
    env = dict(os.environ)
    env["PATH"] = f"{BIN}{os.pathsep}{env.get('PATH', '')}"
    return env


def run(cmd, cwd, timeout=600, extra_env=None):
    """Run a command; the first element is resolved inside .tools/bin when present."""
    cmd = [str(c) for c in cmd]
    exe = BIN / cmd[0]
    if exe.exists():
        cmd[0] = str(exe)
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env={**tool_env(), **(extra_env or {})})
    except FileNotFoundError:
        return 127, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s: {' '.join(cmd)}"
    return p.returncode, (p.stdout + p.stderr).strip()


def check_tools(gates, versions) -> list:
    problems = []
    needed = sorted({t for g in gates for t in GATE_TOOLS[g]})
    for tool in needed:
        exe = BIN / tool
        if not exe.exists():
            problems.append(f"{tool}: not installed in {BIN} (run scripts/ci/install-tools.sh)")
            continue
        argv, key, fmt = VERSION_CMD[tool]
        rc, out = run(argv, REPO)
        expected = fmt(versions[key])
        if rc != 0 or expected not in out:
            problems.append(f"{tool}: expected '{expected}', got '{' | '.join(out.splitlines()[:2])}'")
    return problems


# ----------------------------------------------------------------------------- enumeration


class Ctx:
    def __init__(self, root: pathlib.Path, versions: dict):
        self.root = root
        self.versions = versions
        self.files = self._list_files()
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="qg-", dir=TOOLS if TOOLS.exists() else None))
        self._rendered: dict | None = None

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _list_files(self):
        root = self.root
        if (root / ".git").exists():
            out = subprocess.run(["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                                 capture_output=True, check=True).stdout.decode()
            files = [f for f in out.split("\0") if f]
        else:
            files = [str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()]
        files = [f for f in files if (root / f).is_file() and not f.startswith(EXCLUDES)]
        return sorted(set(files))

    def is_helm_template(self, rel: str) -> bool:
        parts = pathlib.PurePosixPath(rel).parts
        for i, part in enumerate(parts[:-1]):
            if part == "templates" and (self.root / pathlib.PurePosixPath(*parts[:i]) / "Chart.yaml").exists():
                return True
        return False

    def is_shell(self, rel: str) -> bool:
        if rel.endswith(".sh"):
            return True
        p = self.root / rel
        if "." in p.name:
            return False
        try:
            first = p.open("rb").readline(200).decode("utf-8", "ignore")
        except OSError:
            return False
        return first.startswith("#!") and re.search(r"\b(ba)?sh\b", first) is not None

    def kustomize_dirs(self):
        names = {"kustomization.yaml", "kustomization.yml", "Kustomization"}
        return sorted({str(pathlib.PurePosixPath(f).parent) for f in self.files if pathlib.PurePosixPath(f).name in names})

    def chart_dirs(self):
        return sorted({str(pathlib.PurePosixPath(f).parent) for f in self.files if pathlib.PurePosixPath(f).name == "Chart.yaml"})

    def chart_variants(self, chart_dir: str) -> list:
        """Value files a chart is checked with: its ci/*-values.yaml (the Helm chart-testing convention), or [None] (the chart's own defaults)."""
        prefix = "" if chart_dir == "." else chart_dir + "/"
        found = sorted(f for f in self.files if re.fullmatch(re.escape(prefix) + r"ci/[^/]*-values\.ya?ml", f))
        return found or [None]

    def render(self) -> dict:
        """target -> (ok, text). Kustomize overlays and Helm charts rendered once and shared by gates."""
        if self._rendered is None:
            out = {}
            for d in self.kustomize_dirs():
                rc, text = run(["kustomize", "build", d], self.root)
                out[("kustomize", d)] = (rc == 0, text)
            for d in self.chart_dirs():
                runs = [run(["helm", "template", "qg", d] + (["-f", v] if v else []), self.root) for v in self.chart_variants(d)]
                out[("helm", d)] = (all(rc == 0 for rc, _ in runs), "\n---\n".join(text for _, text in runs))
            self._rendered = out
        return self._rendered


# ----------------------------------------------------------------------------- gates


def gate_shellcheck(ctx):
    res = []
    for f in ctx.files:
        if ctx.is_shell(f):
            rc, out = run(["shellcheck", "--severity=warning", "--format=gcc", f], ctx.root)
            res.append(Result("shellcheck", f, "-", rc == 0, out))
    return res


def gate_actionlint(ctx):
    res = []
    for f in ctx.files:
        if f.startswith(".github/workflows/") and f.endswith((".yaml", ".yml")):
            rc, out = run(["actionlint", "-no-color", f], ctx.root)
            res.append(Result("actionlint", f, "-", rc == 0, out))
    return res


def gate_yamllint(ctx):
    res = []
    cfg = REPO / ".yamllint.yaml"
    for f in ctx.files:
        if f.endswith((".yaml", ".yml")) and not ctx.is_helm_template(f):
            rc, out = run(["yamllint", "-c", cfg, "-f", "parsable", f], ctx.root)
            res.append(Result("yamllint", f, "-", rc == 0, out))
    return res


def gate_gitleaks(ctx):
    cfg = ctx.root / ".gitleaks.toml"
    base = ["--no-banner", "--redact", "--verbose", "--exit-code", "1", "--config", str(cfg if cfg.exists() else REPO / ".gitleaks.toml")]
    res = []
    if (ctx.root / ".git").exists():
        # Scan the history the PUBLIC remote has: local `git replace` refs (never pushed) must not hide findings.
        rc, out = run(["gitleaks", "git", *base, str(ctx.root)], ctx.root, extra_env={"GIT_NO_REPLACE_OBJECTS": "1"})
        res.append(Result("gitleaks", "repo", "git-history", rc == 0, out[-1500:]))
    # Worktree = files git would track (respects .gitignore and EXCLUDES); never the ignored .tools/ or runner directories.
    snap = ctx.tmp / "worktree"
    for f in ctx.files:
        dst = snap / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ctx.root / f, dst)
    snap.mkdir(parents=True, exist_ok=True)
    rc, out = run(["gitleaks", "dir", *base, str(snap)], ctx.root)
    res.append(Result("gitleaks", "repo", "worktree", rc == 0, out[-1500:]))
    return res


def gate_kustomize(ctx):
    return [Result("kustomize", d, "-", ok, "" if ok else text[-800:]) for (g, d), (ok, text) in sorted(ctx.render().items()) if g == "kustomize"]


def gate_kubeconform(ctx):
    v = ctx.versions
    catalog = (f"https://raw.githubusercontent.com/datreeio/CRDs-catalog/{v['CRD_CATALOG_COMMIT']}/"
               "{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json")
    res = []
    for (g, d), (ok, text) in sorted(ctx.render().items()):
        if not ok:
            continue  # the kustomize / helm gate reports the render failure
        if not text.strip():
            res.append(Result("kubeconform", d, "-", True, "no resources rendered"))
            continue
        slug = re.sub(r"[^A-Za-z0-9]+", "_", f"{g}_{d}")
        f = ctx.tmp / f"{slug}.yaml"
        f.write_text(text)
        rc, out = run(["kubeconform", "-strict", "-summary", "-output", "text", "-kubernetes-version", v["KUBERNETES_SCHEMA_VERSION"], "-skip", "CustomResourceDefinition",
                       "-schema-location", "default", "-schema-location", catalog, str(f)], ctx.root)
        res.append(Result("kubeconform", d, "-", rc == 0, out[-1200:]))
    return res


def gate_helm(ctx):
    res = []
    for d in ctx.chart_dirs():
        for v in ctx.chart_variants(d):
            rc, out = run(["helm", "lint", d] + (["-f", v] if v else []), ctx.root)
            res.append(Result("helm", d, "lint" if v is None else f"lint[{pathlib.PurePosixPath(v).name}]", rc == 0, out[-800:]))
        ok, text = ctx.render()[("helm", d)]
        res.append(Result("helm", d, "template", ok, "" if ok else text[-800:]))
    return res


def lint_file_candidates(ctx):
    for f in ctx.files:
        name = pathlib.PurePosixPath(f).name
        if f.startswith(".github/workflows/") or f.endswith((".sh", ".yaml", ".yml")) or name == "Makefile":
            yield f


def gate_constitution_lint(ctx):
    res = []
    for f in lint_file_candidates(ctx):
        try:
            lines = (ctx.root / f).read_text(errors="ignore").splitlines()
        except OSError:
            continue
        for rule, rx in LINT_RULES:
            hits = []
            for i, line in enumerate(lines):
                s = line.strip()
                if s.startswith("#") or not rx.search(line):
                    continue
                waived = {m.group(1) for src in (line, lines[i - 1] if i else "") for m in WAIVER.finditer(src)}
                if rule in waived:
                    continue
                hits.append(f"L{i + 1}: {s[:140]}")
            res.append(Result("constitution-lint", f, rule, not hits, "; ".join(hits[:3])))
    return res


GATE_FUNCS = {
    "shellcheck": gate_shellcheck, "actionlint": gate_actionlint, "yamllint": gate_yamllint, "gitleaks": gate_gitleaks,
    "kustomize": gate_kustomize, "kubeconform": gate_kubeconform, "helm": gate_helm, "constitution-lint": gate_constitution_lint,
}


def run_gates(root: pathlib.Path, gates, versions):
    ctx = Ctx(root, versions)
    try:
        results = []
        for g in gates:
            results += GATE_FUNCS[g](ctx)
        return results
    finally:
        ctx.close()


# ----------------------------------------------------------------------------- ratchet


def load_baseline(path: pathlib.Path) -> dict:
    base = {}
    if path.exists():
        for n, raw in enumerate(path.read_text().splitlines(), 1):
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            cols = raw.split("\t")
            if len(cols) < 4:
                raise SystemExit(f"{path}:{n}: expected 'gate<TAB>target<TAB>rule<TAB>finding[<TAB>note]'")
            base[(cols[0], cols[1], cols[2])] = (cols[3], cols[4] if len(cols) > 4 else "")
    return base


def apply_ratchet(results, baseline, gates):
    """pass / known (fails and is listed) / fail (fails, not listed) / stale (passes or vanished but is listed)."""
    seen = set()
    for r in results:
        seen.add(r.key)
        listed = r.key in baseline
        r.status = ("stale" if listed else "pass") if r.ok else ("known" if listed else "fail")
    extra = []
    for key, (finding, _note) in baseline.items():
        if key[0] in gates and key not in seen:
            extra.append(Result(key[0], key[1], key[2], True, "target no longer exists", "stale"))
    for key, (finding, _note) in baseline.items():
        if finding.strip().upper() in ("", "UNTRIAGED") and key[0] in gates:
            extra.append(Result(key[0], key[1], key[2], False, "baseline entry without a finding ID (triage required)", "fail"))
    return results + extra


def load_rule_findings(path: pathlib.Path) -> dict:
    m = {}
    if path.exists():
        for raw in path.read_text().splitlines():
            if raw.strip() and not raw.lstrip().startswith("#"):
                cols = raw.split("\t")
                m[cols[0]] = (cols[1], cols[2] if len(cols) > 2 else "")
    return m


def write_baseline(path: pathlib.Path, results, findings: dict, keep: dict):
    lines = ["# Known failures (ratchet). gate<TAB>target<TAB>rule<TAB>finding<TAB>note",
             "# A target listed here that passes makes the run FAIL ('stale'): remove the line when you fix the defect.",
             "# Finding IDs refer to specs/000-sdd-bootstrap/baseline.md. 'UNTRIAGED' is not accepted."]
    rows = dict(keep)
    for r in results:
        if not r.ok:
            f, note = findings.get(f"{r.gate}:{r.rule}") or findings.get(r.gate) or ("UNTRIAGED", "")
            clean = re.sub(r"/\S*?/(?=(apps|infrastructure|kind|scripts|\.github|\.tools)/)", "", r.detail.replace(str(REPO) + "/", ""))
            rows[r.key] = (f, note or clean.replace("\t", " ").replace("\n", " ")[:120])
    for (g, t, rule), (f, note) in sorted(rows.items()):
        lines.append("\t".join([g, t, rule, f, note]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    return len(rows)


# ----------------------------------------------------------------------------- reporting


def summarize(results, gates):
    out = {}
    for g in gates:
        rs = [r for r in results if r.gate == g]
        out[g] = {"targets": len({r.target for r in rs}), "units": len(rs), "pass": sum(r.status == "pass" for r in rs),
                  "known": sum(r.status == "known" for r in rs), "stale": sum(r.status == "stale" for r in rs),
                  "fail": sum(r.status == "fail" for r in rs)}
    return out


def print_summary(summary):
    print(f"\n{'gate':<18}{'targets':>8}{'units':>7}{'pass':>6}{'known':>7}{'stale':>7}{'FAIL':>6}")
    for g, s in summary.items():
        flag = "  <--" if s["fail"] or s["stale"] else ""
        print(f"{g:<18}{s['targets']:>8}{s['units']:>7}{s['pass']:>6}{s['known']:>7}{s['stale']:>7}{s['fail']:>6}{flag}")


def git_head() -> str:
    rc, out = run(["git", "rev-parse", "HEAD"], REPO)
    return out if rc == 0 else "unknown"


def write_report(path, results, summary, versions, gates):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "git_head": git_head(), "gates": gates,
        "versions_env_sha256": hashlib.sha256(VERSIONS_FILE.read_bytes()).hexdigest(),
        "tool_versions": {k: v for k, v in versions.items() if k.endswith("_VERSION")}, "summary": summary,
        "results": [dataclasses.asdict(r) for r in results if r.status != "pass"],
    }
    path.write_text(json.dumps(payload, indent=1))


# ----------------------------------------------------------------------------- self-test


def self_test(versions) -> int:
    fx = REPO / "scripts/ci/tests/fixtures"
    failures: list = []

    def check(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            failures.append(msg)

    print("[1] ratchet logic")
    r_pass, r_fail, r_known, r_stale = (Result("g", "a", "-", True), Result("g", "b", "-", False), Result("g", "c", "-", False), Result("g", "d", "-", True))
    base = {("g", "c", "-"): ("P-01", ""), ("g", "d", "-"): ("P-02", ""), ("g", "gone", "-"): ("P-03", "")}
    out = apply_ratchet([r_pass, r_fail, r_known, r_stale], base, ["g"])
    st = {r.target: r.status for r in out}
    check(st["a"] == "pass" and st["b"] == "fail" and st["c"] == "known" and st["d"] == "stale" and st["gone"] == "stale",
          "pass / unknown failure / known failure / fixed-but-listed / vanished-but-listed are classified correctly")
    out = apply_ratchet([Result("g", "x", "-", False)], {("g", "x", "-"): ("UNTRIAGED", "")}, ["g"])
    check(any(r.status == "fail" and "triage" in r.detail for r in out), "baseline entry without finding ID fails the run")

    tool_gates = [g for g in GATES if g != "gitleaks"]
    print("[2] every gate passes on the good fixtures (and has targets)")
    good = run_gates(fx / "good", tool_gates, versions)
    check(not [r for r in good if not r.ok], "no failures on good fixtures" + "".join(f"\n        {r.gate} {r.target} {r.rule}: {r.detail[:100]}" for r in good if not r.ok))
    for g in ("shellcheck", "actionlint", "yamllint", "kustomize", "kubeconform", "helm"):
        check(any(r.gate == g for r in good), f"{g} has at least one good target")
    check(len([r for r in good if r.gate == "constitution-lint"]) >= len(LINT_RULES), "constitution-lint evaluated every rule on good files")
    check(any(r.gate == "helm" and r.target == "charts/required-values" and r.rule == "lint[default-values.yaml]" and r.ok for r in good),
          "a chart with required values is linted and rendered with its ci/*-values.yaml")

    print("[3] every gate fails on its bad fixture")
    bad = run_gates(fx / "bad", tool_gates, versions)
    failed = {r.key for r in bad if not r.ok}
    expected = {
        ("shellcheck", "scripts/bad.sh", "-"), ("actionlint", ".github/workflows/bad-workflow.yaml", "-"), ("yamllint", "broken.yaml", "-"),
        ("kustomize", "kustomize/missing-resource", "-"), ("kubeconform", "kustomize/bad-schema", "-"), ("helm", "charts/bad-chart", "lint"),
        ("helm", "charts/required-no-ci", "lint"),
        ("constitution-lint", ".github/workflows/bad-masked.yaml", "IV-masked-failure"),
        ("constitution-lint", ".github/workflows/bad-simulation.yaml", "IV-simulation"),
        ("constitution-lint", "manifests/mutable.yaml", "I-mutable-reference"),
        ("constitution-lint", "scripts/bad-usecontext.sh", "IX-use-context"),
        ("constitution-lint", "scripts/bad-validate.sh", "IV-validate-false"),
    }
    for key in sorted(expected):
        check(key in failed, f"{key[0]} fails on {key[1]}" + (f" [{key[2]}]" if key[2] != "-" else ""))

    print("[4] gitleaks: generated secret is detected, clean directory passes")
    with tempfile.TemporaryDirectory(prefix="qg-leak-", dir=TOOLS) as d:
        dd = pathlib.Path(d)
        (dd / "clean.txt").write_text("nothing to see here\n")
        clean = run_gates(dd, ["gitleaks"], versions)
        check(all(r.ok for r in clean), "gitleaks passes on a clean directory")
        secret = "".join(chr(ord("a") + (i * 7) % 26) if i % 3 else str((i * 5) % 10) for i in range(40))
        (dd / "leak.env").write_text(f'api_key = "{secret}"\nsecret_key = "{secret[::-1]}"\n')
        leak = run_gates(dd, ["gitleaks"], versions)
        check(any(not r.ok for r in leak), "gitleaks fails on a generated high-entropy secret")

    print("[5] installer rejects a tampered artefact")
    sd = TOOLS / "selftest"
    shutil.rmtree(sd, ignore_errors=True)
    sd.mkdir(parents=True)
    vf = sd / "versions.env"
    vf.write_text(re.sub(r"^ACTIONLINT_SHA256=.*$", "ACTIONLINT_SHA256=" + "0" * 64, VERSIONS_FILE.read_text(), flags=re.M))
    env = dict(os.environ, QG_VERSIONS_FILE=str(vf), QG_TOOLS_DIR=str(sd / "tools"))
    p = subprocess.run([str(REPO / "scripts/ci/install-tools.sh"), "actionlint"], capture_output=True, text=True, env=env)
    check(p.returncode != 0 and "mismatch" in p.stderr, "installer fails on SHA-256 mismatch")
    check(not (sd / "tools/bin/actionlint").exists(), "no binary is left behind after a mismatch")
    shutil.rmtree(sd, ignore_errors=True)

    print(f"\nself-test: {'PASSED' if not failures else 'FAILED (' + str(len(failures)) + ' check(s))'}")
    return 0 if not failures else 1


# ----------------------------------------------------------------------------- main


def ratchet_file(a) -> int:
    gate, root = a.ratchet_gate, pathlib.Path(a.root).resolve()
    results = []
    for raw in pathlib.Path(a.ratchet_file).read_text().splitlines():
        cols = raw.split("\t")
        if len(cols) >= 2:
            results.append(Result(gate, cols[0], "-", cols[1] == "1", cols[2] if len(cols) > 2 else ""))
    baseline = {} if a.no_ratchet else load_baseline(root / BASELINE_REL)
    if a.update_baseline:
        keep = {k: v for k, v in baseline.items() if k[0] != gate}
        n = write_baseline(root / BASELINE_REL, results, load_rule_findings(root / FINDINGS_REL), keep)
        print(f"baseline written: {n} entries -> {BASELINE_REL}")
        baseline = load_baseline(root / BASELINE_REL)
    results = apply_ratchet(results, baseline, [gate])
    summary = summarize(results, [gate])
    print_summary(summary)
    for r in results:
        if r.status in ("fail", "stale"):
            print(f"\n{'FIXED (remove from known-failures)' if r.status == 'stale' else 'FAIL'}: {r.gate}: {r.target}")
            if r.detail:
                print("    " + r.detail.replace("\n", "\n    ")[:800])
    bad = sum(s["fail"] + s["stale"] for s in summary.values())
    print(f"\n{'OK' if not bad else 'FAILED'}: {bad} unexpected, {summary[gate]['known']} known failure(s) in the baseline")
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gate", action="append", choices=GATES, help="run only this gate (repeatable)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--root", default=str(REPO), help="directory to check (default: this repository)")
    ap.add_argument("--report", default=str(TOOLS / "report/quality-gates.json"))
    ap.add_argument("--update-baseline", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--no-ratchet", action="store_true", help="report raw results (every failure counts)")
    ap.add_argument("--ratchet-file", help="TSV 'target<TAB>1|0<TAB>detail' produced by another tool (for example kind-smoke.sh)")
    ap.add_argument("--ratchet-gate", default="external", help="gate name for --ratchet-file results")
    a = ap.parse_args(argv)

    if a.list:
        print("\n".join(GATES))
        return 0
    if a.ratchet_file:
        return ratchet_file(a)
    versions = read_versions()
    gates = a.gate or GATES
    problems = check_tools(gates if not a.self_test else GATES, versions)
    if problems:
        print("tool problems (no gate is skipped silently):", *problems, sep="\n  ", file=sys.stderr)
        return 2
    if a.self_test:
        return self_test(versions)

    root = pathlib.Path(a.root).resolve()
    t0 = time.time()
    results = run_gates(root, gates, versions)
    baseline = {} if a.no_ratchet else load_baseline(root / BASELINE_REL)
    if a.update_baseline:
        keep = {k: v for k, v in baseline.items() if k[0] not in gates}
        n = write_baseline(root / BASELINE_REL, results, load_rule_findings(root / FINDINGS_REL), keep)
        print(f"baseline written: {n} entries -> {BASELINE_REL}")
        baseline = load_baseline(root / BASELINE_REL)
    results = apply_ratchet(results, baseline, gates)
    summary = summarize(results, gates)
    print_summary(summary)
    for r in results:
        if r.status in ("fail", "stale"):
            label = "FIXED (remove from known-failures)" if r.status == "stale" else "FAIL"
            rule = f" [{r.rule}]" if r.rule != "-" else ""
            print(f"\n{label}: {r.gate}: {r.target}{rule}")
            if r.detail:
                print("    " + r.detail.replace("\n", "\n    ")[:1200])
    write_report(pathlib.Path(a.report), results, summary, versions, gates)
    bad = sum(s["fail"] + s["stale"] for s in summary.values())
    known = sum(s["known"] for s in summary.values())
    print(f"\n{'OK' if not bad else 'FAILED'}: {bad} unexpected, {known} known failure(s) in the baseline; {time.time() - t0:.0f}s; report: {a.report}")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
