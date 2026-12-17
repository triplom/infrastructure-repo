# Figure map (spec 008): evidence to thesis location

Evidence comes from a clean committed tree (`docs/evidence.md`); tables are generated from raw data by committed scripts (`scripts/cd/tests/events_evidence.sh`, `events_test_tables.py`). No host name, user name or home path appears in any file.

This directory holds the evidence of the instruments (E1 to E3). The evidence of the real run (E4 to E6: the clock samples, the events of one real `deploy-apps` run, the run page) is produced by `scripts/cd/tests/real-events-run.sh` after the host clock is healthy again (see the pull request) and is added in a separate evidence pull request.

| Evidence file | ID | Thesis location | Claim |
|---|---|---|---|
| `tables.md` (Table 1), `vocabulary.md` | E1 | Ch. 6 (definitions of the measurements); replaces Appendix D | What is measured is defined once, for both treatments: nine events and one meta event, each with its meaning in the push and the pull scenario, its source, clock and resolution; the table is printed by the code that the validator uses, so the document and the code cannot differ |
| `tables.md` (Tables 2 to 5); `cases.tsv`, `cases-events.tsv`, `cases-push.tsv`, `defects.tsv`, `exit-codes.tsv`, `raw/events-tests.log`, `raw/push-tests.log`, `raw/events-selftest.log`, `raw/push-selftest.log` | E2 | Appendix B | 73 cases without network (54 for the schema, the validator, the order rule and the clock arithmetic; 19 for the collector, read from recorded GitHub records with a fake `gh`) pass; 30 deliberate defects of the code (22 + 8) are each caught by at least one case |
| `tables.md` (Table 6); `raw/static-checks.log`, `raw/static-selftest.log` | E3 | Appendix B | The contract between the pipeline and the collector (job names, step names, the log lines `APPLIED`, `ROLLOUT ok`, `RESULT ok`), the six names that no instrument produces, the parity of the shared files and the safety of the real-run script are checked statically; 193 deliberate drifts (of all static checks of the push CD) are each caught |
| `screenshots/events-tests-01.png` | E2, E3 | Appendix B | The terminal view of the run of the suites (exit codes, counts) |
| `env-manifest.json`, `evidence.log`, `SHA256SUMS` | all | Appendix B (reproducibility) | The tools, their versions and the checksum of every file of this directory |
