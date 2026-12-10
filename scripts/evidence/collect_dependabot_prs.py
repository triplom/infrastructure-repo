#!/usr/bin/env python3
"""Collect the pull requests that Dependabot opened from .github/dependabot.yml, and the update runs, as thesis evidence (spec 003b, E4).

usage: collect_dependabot_prs.py EVIDENCE_DIR OWNER/REPO [OWNER/REPO ...]

Writes into EVIDENCE_DIR: dependabot-prs.json (one entry per pull request labelled `deps`: number, title, state, branch, head commit, files,
check results), dependabot-prs/<repo>-<number>.diff, dependabot-runs.json (the Dependabot update runs per ecosystem and their conclusion) and,
through collect-ci-run.sh, ci/dependabot-<repo>-<number>/ (the quality-gates run on the pull request head). Needs gh, authenticated. No actor
other than the bot appears; security-update pull requests (label `dependencies`) are not part of this evidence.
"""
import json
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent


def gh(*args, check=True):
    r = subprocess.run(["gh", *args], capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"ERROR: gh {' '.join(args[:3])} failed: {r.stderr.strip()[:200]}")
    return r.stdout


def summary(rollup):
    total = len(rollup)
    ok = sum(1 for c in rollup if c.get("conclusion") == "SUCCESS")
    skipped = sum(1 for c in rollup if c.get("conclusion") in ("SKIPPED", "NEUTRAL"))
    bad = total - ok - skipped
    return f"{ok} of {total - skipped} passed" + (f", {skipped} skipped" if skipped else "") + (f", {bad} not passed" if bad else "")


def main(evid, repos):
    evid = pathlib.Path(evid)
    (evid / "dependabot-prs").mkdir(parents=True, exist_ok=True)
    prs, runs = [], []
    for repo in repos:
        short = repo.split("/")[1]
        listing = json.loads(gh("pr", "list", "--repo", repo, "--state", "all", "--limit", "50", "--label", "deps", "--json", "number"))
        for item in sorted(listing, key=lambda x: x["number"]):
            n = item["number"]
            d = json.loads(gh("pr", "view", str(n), "--repo", repo, "--json",
                              "number,title,state,createdAt,mergedAt,headRefName,headRefOid,labels,url,files,statusCheckRollup,additions,deletions"))
            if not d["headRefName"].startswith("dependabot/"):
                continue
            (evid / "dependabot-prs" / f"{short}-{n}.diff").write_text(gh("pr", "diff", str(n), "--repo", repo))
            quality = next((c for c in d["statusCheckRollup"] if c.get("workflowName") == "Quality gates"), None)
            run_id = None
            if quality and quality.get("detailsUrl"):
                m = re.search(r"/runs/(\d+)", quality["detailsUrl"])
                run_id = m.group(1) if m else None
            if run_id:
                subprocess.run([str(HERE / "collect-ci-run.sh"), repo, run_id, f"dependabot-{short}-{n}", str(evid / "ci")], check=True)
            prs.append({"repo": repo, "number": n, "title": d["title"], "state": d["state"], "created_at": d["createdAt"], "merged_at": d["mergedAt"],
                        "branch": d["headRefName"], "head": d["headRefOid"], "url": d["url"], "labels": [x["name"] for x in d["labels"]],
                        "files": [{"path": f["path"], "additions": f["additions"], "deletions": f["deletions"]} for f in d["files"]],
                        "checks": summary(d["statusCheckRollup"]), "quality_gates_run": run_id})
        for r in json.loads(gh("run", "list", "--repo", repo, "--limit", "60", "--json", "name,conclusion,createdAt,headSha,event")):
            if " - Update #" in r["name"] and " for " not in r["name"]:  # " for <dependency>" names the security-update runs
                runs.append({"repo": repo, "name": r["name"], "conclusion": r["conclusion"], "created_at": r["createdAt"], "commit": r["headSha"], "event": r["event"]})
    (evid / "dependabot-prs.json").write_text(json.dumps(prs, indent=2) + "\n")
    (evid / "dependabot-runs.json").write_text(json.dumps(sorted(runs, key=lambda x: (x["repo"], x["created_at"])), indent=2) + "\n")
    print(f"collected {len(prs)} Dependabot pull request(s) and {len(runs)} update run(s)")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
