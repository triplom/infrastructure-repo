# Checklist: Push CD for the applications (spec 005)

## Specification quality
- [x] Every user story has an independent test and acceptance scenarios
- [x] Evidence planned before implementation (plan.md, E1 to E8)
- [x] Scope bounded: infrastructure (#8), monitoring (#9) and timing events (#10) are other specs; the external-app trigger no longer exists
- [x] The facts the design rests on were checked on 2026-12-14 (legacy workflows, runner, manifests, images pipeline), not remembered
- [x] Owner decisions D-1 (direct commit after approval) and D-2 (no pruning) recorded in issue #7

## Findings during the work
1. Scoping this spec found that none of the application overlays of this repository rendered (P-16): split out and merged as spec 005a (manifests identical to the pull repository's up to the image tags).
2. **The manifests of `php-web-app` name no namespace** (the pull repository relies on ArgoCD's destination namespace). A plain `kubectl apply` would have put its objects into `default`. The apply now always targets the namespace `<app>-<env>` (constitution VIII) with `-n`, creating it when missing; objects that name another namespace are rejected by the API server.
3. **Writing the stub test first found what the scripts had to guarantee**: nothing is applied before every application is validated (an invalid `app2` must not leave `app1` applied), every refusal comes before any call to a cluster, and a promotion commit is pushed before the apply (and the apply refuses a commit that is not on `origin/main`, so a commit that was not pushed cannot be applied). Each is a case of `stub_test.py` and a deliberate defect of its self-test.
4. **The first full acceptance run (steps 1 to 7 green) failed step 8 because of the test, not the scripts**: the mutable-tag test left the bad overlay commit in the local origin (the "before" revision was taken after the bad commit), so the recovery step's promotion was refused (exit 2) for the right reason. Fixed in the harness.
5. **The first evidence run (42 checks, 0 failed) was discarded because its negative-test table carried a home path** (the refusal message of a wrong kubeconfig printed the temporary path of the file; evidence rule 3). Fixed twice over: the messages of `lib.sh` name the file by its base name, and the acceptance harness redacts the repository, temporary and home paths from everything it keeps (the log, the raw files, the first message of each negative test). The registry refusal also printed an empty reason (the registry script writes its message to stdout); both streams are kept now.
