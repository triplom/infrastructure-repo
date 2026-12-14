# Implementation Plan: Push CD for the applications

**Branch**: `005-push-cd-workflows` | **Date**: 2026-12-14 | **Spec**: [spec.md](spec.md)

## Summary
Two scripts hold the logic (`scripts/cd/apply-env.sh` applies a published commit to one environment and waits; `scripts/cd/promote-apply.sh` promotes with the shared `promote.py`, commits, pushes and then applies), two thin workflows call them on the self-hosted runner inside GitHub Environments, and four layers of tests prove them: static checks with deliberate drifts, a stub test (fake `kubectl` and `kustomize`, local bare repository) for the order of calls and every refusal, an acceptance test on real KIND clusters (the live sequence, the negative tests, the Git-ahead recovery), and finally the real workflows from `main` on the runner (an evidence PR after the merge). The legacy `deploy-apps.yaml` and `promote-apps.yaml` are replaced.

## Evidence plan (written first, docs/evidence.md)

| # | Evidence | Produced by | Thesis location | Claim |
|---|---|---|---|---|
| E1 | Table: the order of the calls of `apply-env.sh` and `promote-apply.sh` and every refusal (stub test cases and a self-test with deliberate defects of the scripts) | `scripts/cd/tests/stub_test.py` (`raw/stub-test.log`, `raw/stub-selftest.log`) | Ch. 5 §5.2 to §5.5; Appendix B.1 to B.4 | The pipeline applies only a clean, published commit, only immutable images, to the cluster of the environment, and checks before it changes anything |
| E2 | Tables: the live sequence on three clusters: per phase (baseline, dev apply, qa promotion, prod promotion, repeat) the tag in each overlay, the Deployment's tag, the running image digest, the registry digest and Ready replicas per cluster; seconds of each stage | `acceptance.sh` (`sequence.csv`, `running.csv`) | Ch. 5 §5.9; Ch. 6 §6.1.2 | Each target cluster runs the registry digest of the committed tag; the others did not move; a repeat changes nothing |
| E3 | Table: the negative tests with the exit code, the message and whether the cluster changed (invalid manifest, mutable tag, tag missing in the registry, wrong cluster, stale kubeconfig, rollout timeout, dirty tree, commit not on `main`, refused promotion) | `acceptance.sh` (`checks.tsv`, `raw/negative-*.txt`) | Appendix B.1 to B.4; Ch. 6 threats to validity | Every failure is loud and leaves nothing half-done where the spec says so |
| E4 | Table: the Git-ahead recovery: the promotion commit is pushed, the apply fails, Git is ahead of the cluster; the re-run applies `main` and converges | `acceptance.sh` (`recovery.csv`) | Ch. 5 §5.8.7; Ch. 6 threats to validity | The failure model of push CD is stated and recoverable |
| E5 | Table: static properties of both workflows and of the scripts (self-hosted + environment, permissions, concurrency, timeouts, no simulation, no `\|\| true`, no `use-context`, no kubeconfig on a hosted job, pinned actions, inputs through the environment, no automatic promotion trigger) with a deliberate drift for each | `scripts/cd/tests/static-checks.sh` (`raw/static-checks.log`) | Ch. 5 §5.2; Ch. 6 threats to validity | CI holds no credential beyond its own environment's kubeconfig file and cannot go green without deploying |
| E6 | The real workflows from `main` on the runner: a deploy, a qa promotion, a production promotion approved by the owner: runs, logs, the running digests, a screenshot of the approval (after the merge, evidence PR) | `collect-ci-run.sh`, API reads | Ch. 5 §5.9; Ch. 6 §6.1.2 | The pipelines of the push scenario work on the real runner and Environments |
| E7 | Documents: `docs/cd.md`, decision record 005 (D-1, D-2, the Git-ahead failure model, why no pruning) | written | Ch. 5; Ch. 6 threats to validity | What the push scenario does and does not guarantee, compared with ArgoCD |
| E8 | Terminal screenshots of the acceptance test; CI runs | `term_shot.py`, `collect-ci-run.sh` | Appendix B | The tests passing |

## Technical Context
Bash for the scripts and the acceptance test, Python 3 (stdlib: `unittest`, `json`) for the stub test and the evidence tables; `kubectl` 1.32.13, `kustomize` 5.8.3 (pinned, `scripts/ci/install-tools.sh smoke`), `kind` 0.27.0, KIND clusters of spec 002 (one control-plane, two workers); GHCR images (public); `scripts/promote/promote.py` (shared). Constraints: loopback clusters only, explicit kubeconfig files, no `use-context`, no secret stored, no `|| true`, no `latest`, `~/.kube/config` asserted unchanged (principle IX).

## Constitution Check
I every image tag immutable and checked against the registry, kustomize and kubectl pinned; II the apps are the shared manifests (005a), `promote.py` is shared, only the delivery mechanism is new code; III the tag is committed and published before it is applied, and `apply-env.sh` refuses a state that is not on `origin/main`; IV every step fails the job, every wait has a timeout, no simulation, no `\|\| true`; V the runner and Environments of 004, `contents: write` only where a commit is made, no stored secret, the push token never in an argument list; VI static checks, the stub test and the acceptance test are written before the scripts (and shown to fail); VII every table from raw files; VIII cluster, namespace and application names unchanged; IX explicit kubeconfig files, loopback only, `~/.kube/config` asserted unchanged. The one stated limit (no continuous reconciliation, no pruning) is the push scenario's nature, written in `docs/cd.md`.

## Design decisions
- **D1 Logic in scripts, workflows thin.** Everything testable without GitHub is in `scripts/cd/`; the workflows only check out, point at the environment's kubeconfig file and call a script. The same code runs in the acceptance test and in the workflow.
- **D2 The sequence of `apply-env.sh`**: pre-flight (identity of the cluster, clean tree, HEAD on `origin/<branch>`) -> `kustomize build` -> immutable-image guard (+ registry check) -> client dry run with strict validation (no cluster change) -> create missing namespaces -> server dry run -> server-side apply (field manager `push-cd`) -> `rollout status` of every workload with a timeout -> optional digest check. A failure before the apply leaves the objects of the cluster unchanged; the only possible side effect before it is an empty namespace.
- **D3 Only published state is applied.** HEAD must be an ancestor of `origin/<branch>` (default `main`); a dirty tracked tree is refused. This is constitution III made executable and what makes the Git-ahead failure model the *only* way Git and cluster can disagree.
- **D4 The identity of the cluster is checked, not assumed.** The kubeconfig of an environment must name exactly `kind-<env>-cluster` with a loopback server; applying `qa` with the `dev` kubeconfig is refused.
- **D5 Namespaces and the CRD.** The manifests contain no `Namespace`; the script creates the namespaces named by the rendered objects (idempotent). A missing CRD (the `ServiceMonitor` of the monitoring stack) fails the dry run naming the kind; tests install the stub fixture, copied from the pull repository's, until specs 007/008 install the real stack.
- **D6 One job for a promotion (D-1).** Approval (Environment) -> `promote.py` -> commit only the target overlays -> push to `main` (rebase and retry, never forced) -> apply from the pushed commit -> wait. The token reaches `git push` through the environment (`GIT_CONFIG_*`), never an argument; the checkout does not persist credentials. Rejected: a hosted commit job plus a self-hosted apply job (two approvals for prod, and Git would change before the owner approved), and the pull-request flow (a repository setting, bot-opened pull requests with red checks, found in pull spec 007).
- **D7 A promotion with nothing to promote still applies** (re-run convergence after a failed apply).
- **D8 `deploy-apps` has no `pull_request` trigger** (it has a self-hosted job: a fork must never run code on the host); pull requests are built by `build-images.yaml` itself, manifests by the quality gates and the KIND smoke. A manual dispatch re-applies dev.
- **D9 No pruning (D-2)** and **no continuous reconciliation**: stated in `docs/cd.md` as the difference to the pull scenario.
- **D10 Real runs after the merge.** A workflow can be dispatched only from the default branch for qa and prod (Environment policy); the evidence PR runs the real workflows against a baseline that the experimenter sets up locally with `apply-env.sh` (qa and prod on an older real release, `app2:sha-9422a87`), so that the promotions change something and `main` ends where it started.

## Files
```
scripts/cd/{lib.sh,apply-env.sh,promote-apply.sh}
scripts/cd/tests/{static-checks.sh,static_checks.py,stub_test.py,acceptance.sh,evidence_tables.py,fixtures/servicemonitor-crd.yaml}
.github/workflows/{deploy-apps.yaml,promote-apps.yaml,cd-checks.yaml}      (the first two replace the legacy ones)
docs/{cd.md,decisions/005-push-cd.md}   runner/tests/static_checks.py (legacy list shrinks)   Makefile   AGENTS.md
specs/005-push-cd-workflows/{spec,plan,tasks}.md  checklists/requirements.md  evidence/
```

## Risks
- The acceptance test needs three KIND clusters, GHCR and the host's 4 CPU / 16 GB: it runs one phase at a time and removes the clusters.
- `kubectl rollout status` can return before pods of an old generation are gone: the digest check reads the Ready pods of the new generation.
- A promotion pushes to `main` from a self-hosted job: the workflow runs only from `main` (Environment policy) by `workflow_dispatch`; the runner is isolated (spec 004).
- The real runs need the owner to approve the production job in the UI (the evidence PR waits for it).
