# Git history rewrite of 2026-12-08 (secrets removal)

Tracked by issue #12 (finding P-15). This file lists classes of findings and counts only, never secret values.

## What was found
The first run of the `gitleaks` quality gate (spec 001) found 9 findings in the public history of this repository:

| Class | Count | Where | Date |
|---|---|---|---|
| Classic GitHub personal access token | 1 | `infrastructure/github-registry/github-setup.sh` | 2025-06-09 (removed the same day) |
| KIND kubeconfig client private key | 8 | `dev-cluster-kubeconfig`, `qa-cluster-kubeconfig`, `prod-cluster-kubeconfig` | 2025-04-23 |

The findings were on `main` and on the stale branch `update-app-image`. The current tree was already clean.

## What was done
- `git filter-repo` on a fresh clone: removed the three kubeconfig files from all history and replaced GitHub token and PEM private-key patterns with `REDACTED_*` markers.
- Deleted the branch `update-app-image`, which also carried the findings.
- Force-pushed `main` and recreated the tags `thesis-v13-baseline` and `thesis-v14-pre-remediation` on the rewritten commits.
- The tree of `main` is byte-identical before and after the rewrite. One commit became empty and was pruned (91 to 90 commits).
- `.gitleaksignore` is now empty. It must stay empty for any secret that is still valid.
- Secret scanning and push protection are enabled on the repository.

Every commit SHA changed. The old-to-new map and bundles of the old history are kept offline by the owner and are not published. The thesis cites repository URLs, not SHAs.

## What the rewrite does not do
Pull request refs (`refs/pull/*`) cannot be removed by a force-push, and they keep the old commits reachable by SHA. The old
content therefore stays retrievable until GitHub Support purges it. Treat every credential listed above as compromised.

## Owner checklist
- [ ] Revoke the GitHub token at https://github.com/settings/tokens (even if GitHub already auto-revoked it).
- [ ] Ask GitHub Support to remove cached views and `refs/pull/*` references to the old commits ("Remove sensitive data" request).
- [ ] The kubeconfig keys belonged to local KIND clusters; recreate those clusters if any still exists.

## Verify
```bash
git clone https://github.com/triplom/infrastructure-repo.git && cd infrastructure-repo
make test        # gitleaks gate scans the whole history with an empty .gitleaksignore
```

## If you have an older clone
Do not merge or push from it, because that would reintroduce the old history. Make a fresh clone.
