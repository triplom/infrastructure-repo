"""Static checks of the timing events (spec 008): the shared schema, validator and document, the contract between the collector and the pipeline it reads (job names, step names, log lines),
the absence of the metrics that nothing produces (Appendix D of v13), the safety of the code and of the real-run script. Imported by static_checks.py (which owns the Result class, the helpers
and the self-test); nothing here runs a cluster or the network."""
import os
import re
import subprocess
import sys

EV = "scripts/events/events.py"
PUSH = "scripts/events/push_events.py"
TEST = "scripts/events/tests/events_test.py"
PUSH_TEST = "scripts/events/tests/push_events_test.py"
DOC = "docs/events.md"
DECISION = "docs/decisions/008-events.md"
REAL = "scripts/cd/tests/real-events-run.sh"
EVIDENCE = "scripts/cd/tests/events_evidence.sh"
TEST_TABLES = "scripts/cd/tests/events_test_tables.py"
TABLES = "scripts/cd/tests/events_tables.py"
DEPLOY = ".github/workflows/deploy-apps.yaml"
BUILD = ".github/workflows/build-images.yaml"
APPLY_ENV = "scripts/cd/apply-env.sh"
PROMOTE = ".github/workflows/promote-apps.yaml"
PROMOTE_APPLY = "scripts/cd/promote-apply.sh"
SHARED = (EV, TEST, DOC)
UNPRODUCED = ("deployment_duration_seconds", "pipeline_duration_seconds", "recovery_duration_seconds", "deployment_status_total", "argocd_app_synchronisation_total", "argocd_app_reconcile_count", "deployment_method")
SCAN_DIRS = ("infrastructure", "apps", "kind", "scripts", ".github", "runner", "docs")
SCAN_SKIP = (DOC, DECISION, "scripts/cd/tests/events_checks.py")


def consts(text):
    """BUILD_JOB, BUILD_STEP = "a", "b"  ->  {name: value}"""
    out = {}
    for m in re.finditer(r'^(\w+(?:,\s*\w+)*)\s*=\s*("[^"]*"(?:,\s*"[^"]*")*)\s*$', text, re.M):
        names = [n.strip() for n in m.group(1).split(",")]
        vals = re.findall(r'"([^"]*)"', m.group(2))
        if len(names) == len(vals):
            out.update(dict(zip(names, vals)))
    return out


def check_files(h, root, res):
    need = (EV, PUSH, TEST, PUSH_TEST, DOC, DECISION, REAL, TABLES, EVIDENCE, TEST_TABLES, "specs/008-push-instrumentation/spec.md", "specs/008-push-instrumentation/plan.md", "specs/008-push-instrumentation/tasks.md")
    missing = [f for f in need if not h.exists(root, f)]
    res.check(not missing, "the schema, the validator, the collector, their tests, the documents and the spec exist", f"missing: {missing}")


def check_doc(h, root, res):
    doc = h.read(root, DOC) if h.exists(root, DOC) else ""
    res.check("gitops-events/1" in doc, "docs/events.md names the schema version", "docs/events.md must name gitops-events/1")
    table = ""
    if h.exists(root, EV):
        r = subprocess.run([sys.executable, os.path.join(root, EV), "vocabulary"], capture_output=True, text=True, timeout=30)
        table = r.stdout.strip()
    m = re.search(r"<!-- vocabulary:start -->\n(.*?)\n<!-- vocabulary:end -->", doc, re.S)
    res.check(bool(table) and m is not None and m.group(1).strip() == table, "the vocabulary table of docs/events.md is the one `events.py vocabulary` prints", "the vocabulary table of docs/events.md differs from `scripts/events/events.py vocabulary` (regenerate it)")
    chains = ""
    if h.exists(root, EV):
        r = subprocess.run([sys.executable, os.path.join(root, EV), "chains"], capture_output=True, text=True, timeout=30)
        chains = r.stdout.strip()
    mc = re.search(r"<!-- chains:start -->\n(.*?)\n<!-- chains:end -->", doc, re.S)
    res.check(bool(chains) and mc is not None and mc.group(1).strip() == chains, "the chain table of docs/events.md is the one `events.py chains` prints",
              "the chain table of docs/events.md differs from `scripts/events/events.py chains`: regenerate it, do not edit it by hand")
    missing = [n for n in UNPRODUCED if n not in doc]
    res.check(not missing, "docs/events.md lists every query of Appendix D that nothing produces and what replaces it", f"docs/events.md must name {missing}")
    res.check("No Prometheus metric is an instrument" in doc and "provably before its cause" in doc and "intersect" in doc, "docs/events.md states that no metric is an instrument, the order rule and the offset method", "docs/events.md must state: no Prometheus metric is an instrument, the order rule (provably before its cause) and the intersection of the offset windows")


    words = ("push_events.py github --failed", "push_events.py github --events", "push_events.py fault", "step-failed", "outage_started", "progressDeadlineSeconds")
    gone = [w for w in words if w not in doc]
    res.check(not gone, "docs/events.md documents `github --failed`, `github --events`, `fault`, the signal of a failed step and the pause of the node (spec 013c)", f"docs/events.md must name {gone}")
    words = ("push_events.py promotion", "promote-apps.yaml", "PUSHED", "TARGET")
    gone = [w for w in words if w not in doc]
    res.check(not gone, "docs/events.md documents `push_events.py promotion` and the lines of the log it reads (spec 013e)", f"docs/events.md must name {gone}")


def check_no_unproduced_metrics(h, root, res):
    hits = []
    for d in SCAN_DIRS:
        base = os.path.join(root, d)
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if x not in ("__pycache__", ".tools", "node_modules", "evidence")]
            for f in files:
                rel = os.path.relpath(os.path.join(dirpath, f), root)
                if rel in SCAN_SKIP or f.endswith((".png", ".gz", ".tgz")):
                    continue
                try:
                    text = h.read(root, rel)
                except (OSError, UnicodeDecodeError):
                    continue
                hits += [f"{rel}: {n}" for n in UNPRODUCED if n in text]
    res.check(not hits, "no file of the repository uses a metric name that nothing produces (Appendix D of v13)", f"metric names that nothing produces: {hits[:5]}")


def check_contract(h, root, res):
    push = h.read(root, PUSH) if h.exists(root, PUSH) else ""
    c = consts(push)
    deploy = h.read(root, DEPLOY) if h.exists(root, DEPLOY) else ""
    build = h.read(root, BUILD) if h.exists(root, BUILD) else ""
    ae = h.read(root, APPLY_ENV) if h.exists(root, APPLY_ENV) else ""
    caller = re.search(r"^  build:\n    name: (.+)$", deploy, re.M)
    called = re.search(r"^  build:\n    name: (.+)$", build, re.M)
    expected_build = f"{caller.group(1).strip()} / {called.group(1).strip()}" if caller and called else None
    res.check(expected_build is not None and c.get("BUILD_JOB") == expected_build, f"push_events.py reads the build job '{c.get('BUILD_JOB')}', which is what the API calls it", f"push_events.py BUILD_JOB ({c.get('BUILD_JOB')!r}) is not '<caller name> / <called name>' of deploy-apps.yaml and build-images.yaml ({expected_build!r})")
    res.check(f"- name: {c.get('BUILD_STEP')}\n" in build, "the step push_events.py reads in the build job exists in build-images.yaml", f"build-images.yaml has no step named {c.get('BUILD_STEP')!r}")
    for job_key, step_key, wf_job in (("TAG_JOB", "TAG_STEP", "tag"), ("APPLY_JOB", "APPLY_STEP", "apply")):
        jm = re.search(rf"^  {wf_job}:\n    name: (.+)$", deploy, re.M)
        res.check(jm is not None and jm.group(1).strip() == c.get(job_key), f"deploy-apps.yaml names the job '{c.get(job_key)}' as push_events.py reads it", f"deploy-apps.yaml: the job {wf_job} must be named {c.get(job_key)!r} (push_events.py {job_key})")
        res.check(re.search(rf"^      - name: {re.escape(c.get(step_key) or '@@')}", deploy, re.M) is not None, f"deploy-apps.yaml has a step starting '{c.get(step_key)}' in the job {wf_job}", f"deploy-apps.yaml has no step starting {c.get(step_key)!r} (push_events.py {step_key})")
    res.check('log "APPLIED ' in ae and 'log "ROLLOUT ok ' in ae and 'log "RESULT ok env=${ENV_NAME} commit=${COMMIT} ' in ae, "apply-env.sh prints the APPLIED, ROLLOUT ok and RESULT ok lines that the collector reads", "scripts/cd/apply-env.sh must keep log \"APPLIED <app> ...\", log \"ROLLOUT ok ...\" and log \"RESULT ok env=... commit=... \" (the contract of push_events.py)")
    for word in ('add_parser("fault")', '"--failed"', '"--events"', "completed_at", "step-failed", "NotReported"):
        res.check(word in push, f"push_events.py has {word} (spec 013c: the report of a failed run)", f"push_events.py must contain {word}")
    res.check("--rollout-timeout 300" in deploy, "deploy-apps.yaml gives the rollout 300 s: the interval apply_finished to fault_reported of a bad release is bounded by it", "deploy-apps.yaml must run apply-env.sh with --rollout-timeout 300 (docs/events.md and the validation matrix state it)")
    res.check("events" not in h.code(deploy).lower() and "events.py" not in ae, "the pipeline is not instrumented: deploy-apps.yaml and apply-env.sh do not call the events code (decision D1)", "deploy-apps.yaml and apply-env.sh must not call scripts/events (decision D1: observe from outside)")


def check_promotion_contract(h, root, res):
    """Spec 013e: the collector reads a run of promote-apps.yaml; the job and step names and the log lines are a contract with the pipeline."""
    push = h.read(root, PUSH) if h.exists(root, PUSH) else ""
    c = consts(push)
    wf = h.read(root, PROMOTE) if h.exists(root, PROMOTE) else ""
    pa = h.read(root, PROMOTE_APPLY) if h.exists(root, PROMOTE_APPLY) else ""
    ae = h.read(root, APPLY_ENV) if h.exists(root, APPLY_ENV) else ""
    res.check(c.get("PROMOTE_WORKFLOW") == "promote-apps.yaml" and h.exists(root, PROMOTE), f"push_events.py reads the workflow '{c.get('PROMOTE_WORKFLOW')}' for a promotion, and it exists", f"push_events.py PROMOTE_WORKFLOW ({c.get('PROMOTE_WORKFLOW')!r}) must be promote-apps.yaml, a file of .github/workflows")
    expected = (c.get("PROMOTE_JOB") or "@@").replace("{applications}", "${{ inputs.applications }}").replace("{source}", "${{ inputs.source }}").replace("{target}", "${{ inputs.target }}")
    jm = re.search(r"^  promote:\n    name: (.+)$", wf, re.M)
    res.check(jm is not None and jm.group(1).strip() == expected, f"promote-apps.yaml names its job '{c.get('PROMOTE_JOB')}' (built from the inputs) as push_events.py reads it", f"promote-apps.yaml: the job promote must be named {expected!r} (push_events.py PROMOTE_JOB {c.get('PROMOTE_JOB')!r})")
    res.check(re.search(rf"^      - name: {re.escape(c.get('PROMOTE_STEP') or '@@')}", wf, re.M) is not None, f"promote-apps.yaml has a step starting '{c.get('PROMOTE_STEP')}'", f"promote-apps.yaml has no step starting {c.get('PROMOTE_STEP')!r}")
    res.check('log "PUSHED ' in pa and 'log "TARGET ' in ae and 'log "APPLIED ' in ae and 'log "RESULT ok env=${ENV_NAME} commit=${COMMIT} ' in ae, "promote-apply.sh prints PUSHED, and apply-env.sh TARGET, APPLIED and RESULT ok, the lines that the collector reads for a promotion", "scripts/cd/promote-apply.sh must print the PUSHED line and scripts/cd/apply-env.sh the TARGET, APPLIED and RESULT ok lines (events.md, `push_events.py promotion`)")
    for word in ('add_parser("promotion")', "PUSHED", "TARGET"):
        res.check(word in push, f"push_events.py has {word} (spec 013e: the collector of a promotion)", f"push_events.py must contain {word}")
    res.check("events" not in h.code(wf).lower() and "events.py" not in pa, "the promotion pipeline is not instrumented: promote-apps.yaml and promote-apply.sh do not call the events code (decision D1)", "promote-apps.yaml and promote-apply.sh must not call scripts/events/")


def check_code_safety(h, root, res):
    bad = []
    for rel in (EV, PUSH, REAL, TABLES):
        if not h.exists(root, rel):
            continue
        t = h.code(h.read(root, rel))
        for name, rx in (("shell=True", r"shell\s*=\s*True"), ("a masked failure", r"\|\|\s*true\b|except\s*:\s*pass"), ("a context switch", r"use-context|set-context"), ("an approval", r"pending_deployments")):
            if re.search(rx, t):
                bad.append(f"{rel}: {name}")
    res.check(not bad, "the events code and the real-run script have no shell=True, masked failure, context switch or approval", f"unsafe constructs: {bad}")
    ev = h.read(root, EV) if h.exists(root, EV) else ""
    m = re.search(r"def kubectl\(.*?\n(?:    .*\n)+", ev)
    res.check(m is not None and '"--kubeconfig"' in m.group(0), "every kubectl call of events.py names its kubeconfig file", "the kubectl helper of events.py must pass --kubeconfig")
    res.check("loopback" in ev and "kind-{env}-cluster" in ev, "events.py refuses a cluster that is not the loopback kind-<env>-cluster", "events.py must refuse a kubeconfig that is not the loopback cluster kind-<env>-cluster")


def check_real_run(h, root, res):
    t = h.read(root, REAL) if h.exists(root, REAL) else ""
    res.check('[ "${GITHUB}" = 1 ] || { echo "REFUSING' in t, "real-events-run.sh refuses to run without --github", "scripts/cd/tests/real-events-run.sh must refuse without --github")
    res.check(all(w in t for w in ("real_sha", "KUBE_BEFORE", "git revert", "validate", "--complete", "--expect-image", "clock-offset", "push_events.py")), "real-events-run.sh asserts ~/.kube/config unchanged, reverts the change and validates the collected sequence", "scripts/cd/tests/real-events-run.sh must assert ~/.kube/config unchanged, revert the change and validate the sequence (--complete, --expect-image, clock-offset)")
    pre = t.find("clock_agrees")
    gate = t.find('nothing is pushed" >&2; exit 1; }')
    push = t.find("gitc push -q origin main\nTS_PUSH")
    res.check(t.count("clock_agrees") >= 2 and 0 <= t.find('check "the host\'s clock agrees with GitHub') < t.find("host_row before"), "real-events-run.sh checks the host's clock against GitHub's before it creates anything", "scripts/cd/tests/real-events-run.sh must check the clock in the pre-flight (clock_agrees), before the cluster exists")
    res.check(0 <= pre and 0 <= gate < push, "real-events-run.sh pushes nothing when the clock cannot be compared with GitHub's", "scripts/cd/tests/real-events-run.sh must exit before the change is pushed when the clock-offset check failed")


def check_wiring(h, root, res):
    pf = h.read(root, "scripts/parity-files.txt") if h.exists(root, "scripts/parity-files.txt") else ""
    lines = [l.strip() for l in pf.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    res.check(all(s in lines for s in SHARED), "scripts/parity-files.txt shares the events code, its tests and the document with the pull repository", f"scripts/parity-files.txt must list {list(SHARED)}")
    ck = h.read(root, ".github/workflows/cd-checks.yaml") if h.exists(root, ".github/workflows/cd-checks.yaml") else ""
    res.check(all(f"{t} --self-test" in ck and ck.count(t) >= 2 for t in (TEST, PUSH_TEST)), "cd-checks.yaml runs the events tests, the collector's tests and their self-tests", "cd-checks.yaml must run scripts/events/tests/events_test.py and push_events_test.py, each with --self-test")
    cd = h.read(root, "docs/cd.md") if h.exists(root, "docs/cd.md") else ""
    res.check("events.md" in cd and "APPLIED" in cd, "docs/cd.md points to the timing events and names the log lines they read", "docs/cd.md must point to events.md and name the APPLIED/ROLLOUT/RESULT lines the collector reads")


def check_all(h, root, res, common):
    check_files(h, root, res)
    check_doc(h, root, res)
    check_no_unproduced_metrics(h, root, res)
    check_contract(h, root, res)
    check_promotion_contract(h, root, res)
    check_code_safety(h, root, res)
    check_real_run(h, root, res)
    check_wiring(h, root, res)


def mutations(sub, append, create, remove):
    return [
        ("the events document is missing", remove(DOC)),
        ("the vocabulary table of the document drifts", sub(DOC, r"\| `all_ready` \| The latest `ready` of the change \|", "| `all_ready` | The first `ready` of the change |")),
        ("the chain table of the document drifts", sub(DOC, r"`drift_detected` \(optional\), `manual_action` \(optional\)", "`drift_detected`, `manual_action` (optional)")),
        ("the document forgets one query of Appendix D", sub(DOC, r"\| `pipeline_duration_seconds` \|", "| `pipeline_time` |")),
        ("the document drops the order rule", sub(DOC, r"provably before its cause", "before its cause", count=0)),
        ("a metric that nothing produces comes back in the rules", append("infrastructure/monitoring/manifests/base/prometheus-rules.yaml", "\n# deployment_duration_seconds\n")),
        ("a metric that nothing produces comes back in a doc", append("docs/monitoring.md", "\nSee deployment_status_total.\n")),
        ("the build job is renamed", sub(BUILD, r"^    name: build-images$", "    name: build-and-publish")),
        ("the publish step is renamed", sub(BUILD, r"- name: Build, smoke-test and publish", "- name: Build and publish")),
        ("the tag job is renamed", sub(DEPLOY, r"^    name: Commit the dev tags$", "    name: Tag the dev overlays")),
        ("the apply job is renamed", sub(DEPLOY, r"^    name: Apply to dev$", "    name: Deploy to dev")),
        ("the apply step is renamed", sub(DEPLOY, r"- name: Apply the dev overlays", "- name: Run the apply")),
        ("the promotion job is renamed", sub(PROMOTE, r"^    name: Promote \$\{\{ inputs\.applications \}\} ", "    name: Move ${{ inputs.applications }} ")),
        ("the promotion step is renamed", sub(PROMOTE, r"- name: Promote, commit to main, push", "- name: Promote and apply")),
        ("promote-apply.sh stops printing PUSHED", sub(PROMOTE_APPLY, r'log "PUSHED ', 'log "DONE ')),
        ("apply-env.sh stops printing TARGET", sub(APPLY_ENV, r'log "TARGET ', 'log "DESTINATION ')),
        ("the collector reads another workflow for a promotion", sub(PUSH, r'^PROMOTE_WORKFLOW = "promote-apps.yaml"', 'PROMOTE_WORKFLOW = "promote.yaml"')),
        ("the collector reads another job for a promotion", sub(PUSH, r'^PROMOTE_JOB = "Promote \{applications\}', 'PROMOTE_JOB = "Move {applications}')),
        ("the collector loses the promotion command", sub(PUSH, r'add_parser\("promotion"\)', 'add_parser("promote")')),
        ("the document forgets the promotion command", sub(DOC, r"push_events\.py promotion", "push_events.py promote", count=0)),
        ("the promotion pipeline is instrumented", append(PROMOTE_APPLY, "\nscripts/events/events.py emit --event apply_started\n")),
        ("the collector loses the fault command", sub(PUSH, r'add_parser\("fault"\)', 'add_parser("faults")')),
        ("the collector loses the flag that reads a failed run", sub(PUSH, r'"--failed"', '"--fail"')),
        ("the collector loses the flag that selects events", sub(PUSH, r'"--events"', '"--only"')),
        ("the collector reads the start of the step", sub(PUSH, r"completed_at", "started_at", count=0)),
        ("the document forgets the command that reads a failed run", sub(DOC, r"push_events\.py github --failed", "push_events.py github", count=0)),
        ("the document forgets the command that selects events", sub(DOC, r"push_events\.py github --events", "push_events.py github", count=0)),
        ("the document forgets the pause of the node", sub(DOC, r"`outage_started`", "the start", count=0)),
        ("the document forgets the progress deadline", sub(DOC, r"`progressDeadlineSeconds`", "the deadline", count=0)),
        ("the workflow gives the rollout another timeout", sub(DEPLOY, r"--rollout-timeout 300", "--rollout-timeout 30")),
        ("the collector reads another apply job", sub(PUSH, r'^APPLY_JOB, APPLY_STEP = "Apply to dev"', 'APPLY_JOB, APPLY_STEP = "Apply to prod"')),
        ("apply-env.sh stops printing APPLIED", sub(APPLY_ENV, r'log "APPLIED ', 'log "DONE ')),
        ("apply-env.sh stops printing RESULT ok", sub(APPLY_ENV, r'log "RESULT ok ', 'log "RESULT done ')),
        ("the pipeline is instrumented", sub(DEPLOY, r"          scripts/cd/apply-env\.sh --env dev", "          scripts/events/events.py emit --event apply_started\n          scripts/cd/apply-env.sh --env dev")),
        ("apply-env.sh calls the events code", append(APPLY_ENV, "\nscripts/events/events.py emit --event x\n")),
        ("the events code uses a shell", append(EV, "\nsubprocess.run('ls', shell=True)\n")),
        ("the events code masks a failure", append(EV, "\nsubprocess.run(['false'])  # || true\nx = 1 || true\n")),
        ("the events code switches the context", append(EV, "\nkubectl_use = 'kubectl config use-context x'\n")),
        ("the kubectl helper forgets the kubeconfig", sub(EV, r'\["kubectl", "--kubeconfig", kubeconfig, ', '["kubectl", ')),
        ("the cluster check forgets loopback", sub(EV, r"loopback", "network", count=0)),
        ("the real run approves the production job", append(REAL, "\ngh api -X POST repos/x/y/actions/runs/1/pending_deployments\n")),
        ("the real run runs without --github", sub(REAL, r'\[ "\$\{GITHUB\}" = 1 \] \|\| \{ echo "REFUSING', '[ "${GITHUB}" = 1 ] || [ 1 = 1 ] || { echo "REFUSING')),
        ("the real run forgets to revert", sub(REAL, r"git revert", "git log", count=0)),
        ("the real run does not validate", sub(REAL, r"--complete", "--lenient", count=0)),
        ("the real run masks a failure", append(REAL, "\nkind get clusters || true\n")),
        ("the real run does not check the clock in the pre-flight", sub(REAL, r'^check "the host\'s clock agrees with GitHub.*\n', "")),
        ("the real run pushes although the clock check failed", sub(REAL, r'^\[ "\$\{FAILED\}" -eq 0 \] \|\| \{ echo "the clock cannot be compared.*\n', "")),
        ("the parity list forgets the events document", sub("scripts/parity-files.txt", r"^docs/events\.md\n", "")),
        ("cd-checks forgets the events self-test", sub(".github/workflows/cd-checks.yaml", r"scripts/events/tests/events_test\.py --self-test", "echo skipped", count=0)),
        ("cd-checks forgets the collector's tests", sub(".github/workflows/cd-checks.yaml", r"push_events_test\.py", "other.py", count=0)),
        ("the collector's tests are missing", remove(PUSH_TEST)),
        ("docs/cd.md forgets the collector's contract", sub("docs/cd.md", r"APPLIED", "applied", count=0)),
        ("the spec is missing", remove("specs/008-push-instrumentation/spec.md")),
        ("the evidence script is missing", remove(EVIDENCE)),
    ]
