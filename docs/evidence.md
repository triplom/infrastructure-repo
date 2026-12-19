# Evidence for the thesis

Rule (constitution principle VII): every bootstrap, deployment, test and metric that the thesis mentions has evidence produced
by this repository: raw data, an environment manifest, generated tables and screenshots. A number, figure or table in the
thesis without a row in a `figure-map.md` that points to raw data is not allowed.

## Where evidence lives

| Kind | Directory |
|---|---|
| Evidence of a spec (bootstrap, deployment, acceptance tests, platform metrics) | `specs/NNN-short-name/evidence/` |
| Experiment runs (spec 010 harness) | `experiments/runs/<run-id>/`, immutable once written |

## Files in an evidence directory

| File | Content | How it is produced |
|---|---|---|
| `*.log` | complete transcript of the run, including failures | the test or script itself (`tee`) |
| `*.csv`, `*.tsv` | raw measurements and check results | the tools under test, `docker`, `/proc`; never typed |
| `env-manifest.json` | host, Docker, tool versions, pins, git commit, node image | `scripts/evidence/env_manifest.py` |
| `tables.md` | thesis-ready Markdown tables with caption and source file | a generator script reading the raw files |
| `screenshots/*.png` | terminal captures and UI screenshots | `scripts/evidence/term_shot.py`; Playwright for UIs |
| `screenshots/README.md` | what each image shows, URL or command, capture time, redactions | by hand |
| `ci/run.json`, `ci/*.log` | a CI run of the same code: jobs, results, durations, job log | `scripts/evidence/collect-ci-run.sh` (`gh run view --json ...` and `gh api .../actions/jobs/<id>/logs`) |
| `figure-map.md` | each artefact, its thesis location and the claim it supports | written by hand, reviewed with the thesis issue |
| `SHA256SUMS` | checksum of every file above | `sha256sum`, written last |

## Rules

1. **Produced, not transcribed.** Numbers come from the tools under test or from `docker`/`/proc`; tables are generated from the raw files.
2. **Traceable.** Run from a clean, committed tree: `env-manifest.json` must say `tracked_files_modified: false` and records the commit.
   Failures stay in the log; an inconclusive or negative result is reported as such.
3. **No secrets.** The manifest has no host name, user name or environment variable; `collect-ci-run.sh` redacts the "Machine name" line that a self-hosted runner prints in a job log. Screenshots never show tokens, passwords,
   kubeconfig contents or personal data; crop or redact, and note it in `screenshots/README.md`. The gitleaks gate scans these files too.
4. **Sequential and clean host.** Measurements run one at a time on a freshly reset host (principle VII); the manifest and
   `host.csv` show the memory and load at each phase.
5. **Screenshots.** Terminal output: render the log with `scripts/evidence/term_shot.py` (deterministic, no date, needs Pillow).
   Web UIs (ArgoCD, Grafana, GitHub Actions): headless browser at 1600x900, light theme, one subject per image, named
   `<subject>-<NN>.png` (the directory already names the spec). `screenshots/README.md` lists, per image, what it shows, the URL or command, the capture time and any redaction.
6. **Figure map.** `figure-map.md` has one row per artefact: file, thesis location (chapter and section, figure, table or appendix), claim.

## CI evidence

When a spec adds a CI job, keep the evidence of one passing run on a GitHub-hosted runner in `ci/`: `run.json` (commit, jobs,
results, start and end times; no actor), the job log (read through the API, `gh api repos/<repo>/actions/jobs/<id>/logs`: GitHub CLI 2.45 writes an empty file for `gh run view --job --log`, and `collect-ci-run.sh` fails on an empty log; secrets are masked by GitHub, scan before
committing) and a screenshot of the run page (`screenshots/ci-run-01.png`, anonymous view). Say in `figure-map.md` which commit
the CI run tested.

## Commands (spec 002)

```bash
make kind-evidence      # full lifecycle of dev, qa and prod from zero with a 60 s idle sample; writes specs/002-.../evidence/
```

The generated tables are turned into Word tables and figures by the thesis tooling (spec 012); the raw files stay the source.
