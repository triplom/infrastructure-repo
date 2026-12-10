# CI quality gates

Spec: `specs/001-ci-quality-gates/`. Constitution principle VI: a spec is done only when its acceptance checks pass.

## Run
```bash
make test                                  # = make gates: install pinned tools, run all gates (never masks a failure)
scripts/ci/install-tools.sh gates          # tools into .tools/ (SHA-256 verified, no sudo, nothing outside the repo)
python3 scripts/ci/quality_gates.py        # all gates
python3 scripts/ci/quality_gates.py --gate shellcheck --gate yamllint
python3 scripts/ci/quality_gates.py --self-test      # proves every gate fails on bad input and passes on good input
scripts/ci/install-tools.sh smoke && scripts/ci/kind-smoke.sh   # KIND smoke test (needs Docker)
```
Exit codes: `0` ok, `1` gate failures, `2` missing/wrong tool. A missing tool never skips a gate silently.
The JSON report is written to `.tools/report/quality-gates.json`.

## Gates
| Gate | Checks | Target |
|---|---|---|
| `shellcheck` | `--severity=warning` | each `*.sh` / bash-shebang file |
| `actionlint` | workflow syntax + embedded shellcheck | each `.github/workflows/*.y*ml` |
| `yamllint` | `.yamllint.yaml` (relaxed, 120 columns) | each YAML file (Helm `templates/` excluded) |
| `gitleaks` | history (`git`) and tracked worktree (`dir`), `.gitleaks.toml` + `.gitleaksignore` | the repository |
| `kustomize` | `kustomize build` | each directory with a `kustomization.yaml` |
| `kubeconform` | strict schema validation of rendered output, Kubernetes 1.32.2 + CRD catalog at a pinned commit; `CustomResourceDefinition` objects are skipped (no schema is published; the API server validates them) | each rendered kustomization/chart |
| `helm` | `helm lint` and `helm template`; a chart with required values is checked with each of its `ci/*-values.yaml` (the Helm chart-testing convention), otherwise with its own defaults | each `Chart.yaml` directory |
| `constitution-lint` | rules below | each (file, rule) |
| `kind-smoke` | server-side dry run on a throwaway KIND cluster | each `apps/**` and `templates/**` kustomization |

`constitution-lint` rules: `IV-masked-failure` (`|| true`, `continue-on-error: true`), `IV-simulation` ("simulation mode"),
`IV-validate-false` (`--validate=false`), `I-mutable-reference` (`:latest`, `releases/latest`, `/stable/manifests`,
`stable.txt`, `@latest`), `I-floating-revision` (`targetRevision: HEAD|main|master`), `IX-use-context`
(`kubectl config use-context|set-context`). A line can be waived with a comment `# qg-allow: <rule> <reason>` on the
same or the previous line; waivers are reviewed like code.

## The ratchet
`.quality-gates/known-failures.txt` lists today's known defects as `gate  target  rule  finding  note`
(tab-separated). Each unit is one of:

| Result | Meaning | Run |
|---|---|---|
| pass | passes, not listed | ok |
| known | fails and is listed | ok |
| **FAIL** | fails, not listed (a new defect) | fails |
| **FIXED** | passes but is still listed | fails: remove the line |

So the baseline can only shrink. Every entry needs a finding ID from `specs/000-sdd-bootstrap/baseline.md`
(`UNTRIAGED` fails the run). `rule-findings.txt` maps rules to finding IDs; `--update-baseline` rewrites the
baseline from the current failures (review the diff by hand).
Secrets: the history is clean since the rewrite of 2026-12-08 (`docs/security/history-rewrite-2026-12-08.md`) and `.gitleaksignore`
is empty. Never add a fingerprint for a secret that is still valid: rotate it first and rewrite the history.

## Exclusions (single place: `EXCLUDES` in `scripts/ci/quality_gates.py`)
`.specify/`, `.opencode/`, `.tools/`, `actions-runner/`, `scripts/ci/tests/fixtures/`, `specs/`, plus everything git ignores.

## Adding or changing a gate
1. Add a failing fixture under `scripts/ci/tests/fixtures/bad/` and a passing one under `good/`.
2. Add the expectation to `self_test()` and see it fail.
3. Implement the gate in `quality_gates.py`; make the self-test pass.
4. Run on the repository, triage failures (fix or add to the baseline with a finding ID).
5. Pin any new tool in `versions.env` (version, URL, SHA-256) and `install-tools.sh`.

## Pinned tools
`versions.env` is the single source of truth (constitution principle I). To bump a tool, change version, URL and
SHA-256 together and run the installer; the runner refuses a tool whose version differs from the pin.

## Known limitations
linux-amd64 only; no application unit tests exist yet; kubeconform fetches CRD schemas from a pinned commit of
datreeio/CRDs-catalog (network needed); yamllint is installed from PyPI with a pinned version but without hash pinning.
