#!/usr/bin/env python3
"""promote.py - promote the image tags of one environment overlay to the next (spec 007). A shared file: the push scenario promotes the same way.

  scripts/promote/promote.py --from dev --to qa  (--all | --app NAME [--app NAME ...]) [--root DIR] [--verify-registry] [--dry-run]
  scripts/promote/promote.py --from qa  --to prod --all

A promotion copies, for every image of the selected applications, the tag found in apps/<app>/overlays/<from>/kustomization.yaml to the same image in
apps/<app>/overlays/<to>/kustomization.yaml, and changes NOTHING else: only the `newTag:` values of the target overlay, quotes and comments kept. It is
idempotent. Only dev to qa and qa to prod are allowed. A source tag must be immutable: sha-<7 lowercase hex> (the content-addressed tags of spec 003);
`latest`, branch tags and digests are refused. Nothing is written unless every check passed. With --verify-registry the promoted tags must exist in
GHCR (anonymous, the images are public; PROMOTE_REGISTRY_URL points the check at another registry for tests).

Output: `CHANGE <app> <image> <old> -> <new>` per tag and `RESULT ...`. Exit codes: 0 promoted or nothing to promote | 1 a check against the registry failed
or could not be made | 2 usage or refusal (nothing was changed).
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

ALLOWED = (("dev", "qa"), ("qa", "prod"))
ENVS = ("dev", "qa", "prod")
TAG = re.compile(r"^sha-[0-9a-f]{7}$")
ACCEPT = ", ".join(("application/vnd.oci.image.index.v1+json", "application/vnd.docker.distribution.manifest.list.v2+json",
                    "application/vnd.oci.image.manifest.v1+json", "application/vnd.docker.distribution.manifest.v2+json"))


class Refusal(Exception):
    """usage or refusal: exit 2"""


class CheckFailed(Exception):
    """a check against the outside failed or could not be made: exit 1"""


def overlay_path(root, app, env):
    return os.path.join(root, "apps", app, "overlays", env, "kustomization.yaml")


def images(lines):
    """The entries of the `images:` list: name, tag, the line of newTag, and whether the entry pins a digest. Line based, so that the file is not reformatted."""
    start = next((i + 1 for i, l in enumerate(lines) if re.match(r"^images:\s*(#.*)?$", l)), None)
    items, cur = [], None
    if start is None:
        return items
    for j in range(start, len(lines)):
        l = lines[j]
        if l.strip() == "" or l.lstrip().startswith("#"):
            continue
        if re.match(r"^\S", l) and not l.startswith("-"):
            break
        m = re.match(r"^\s*-\s+name:\s*(\S+)\s*(#.*)?$", l)
        if m:
            cur = {"name": m.group(1), "tag": None, "line": None, "digest": False}
            items.append(cur)
        elif cur is not None:
            m = re.match(r"^\s+newTag:\s*\"?([^\"\s#]+)\"?", l)
            if m:
                cur["tag"], cur["line"] = m.group(1), j
            elif re.match(r"^\s+digest:", l):
                cur["digest"] = True
    return items


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read().split("\n")


def plan(root, src, dst, apps, explicit):
    """The list of changes, or a Refusal; nothing is written here."""
    changes, files, notes, used = [], {}, [], []
    for app in apps:
        sp, tp = overlay_path(root, app, src), overlay_path(root, app, dst)
        if not (os.path.isfile(sp) and os.path.isfile(tp)):
            if explicit:
                raise Refusal(f"application '{app}' has no {'source' if not os.path.isfile(sp) else 'target'} overlay ({sp if not os.path.isfile(sp) else tp})")
            notes.append(f"note: {app} skipped (no {dst} overlay)" if os.path.isfile(sp) else f"note: {app} skipped (no {src} overlay)")
            continue
        s_lines, t_lines = read(sp), read(tp)
        s_imgs, t_imgs = images(s_lines), images(t_lines)
        if not s_imgs:
            if explicit:
                raise Refusal(f"application '{app}' has no images in {sp}")
            notes.append(f"note: {app} skipped (no images in the {src} overlay)")
            continue
        used.append(app)
        by_name = {i["name"]: i for i in t_imgs}
        for im in s_imgs:
            if im["tag"] is None:
                raise Refusal(f"{app}: image {im['name']} in the {src} overlay has no newTag" + (" (it pins a digest: not promoted by tag)" if im["digest"] else ""))
            if not TAG.match(im["tag"]):
                raise Refusal(f"{app}: image {im['name']} has the tag '{im['tag']}' in the {src} overlay: only immutable tags sha-<7 hex> are promoted")
            ti = by_name.get(im["name"])
            if ti is None or ti["tag"] is None:
                raise Refusal(f"{app}: image {im['name']} of the {src} overlay is missing (or has no newTag) in the {dst} overlay {tp}")
            if ti["tag"] != im["tag"]:
                changes.append({"app": app, "image": im["name"], "old": ti["tag"], "new": im["tag"], "path": tp, "line": ti["line"]})
                files.setdefault(tp, t_lines)
    return changes, files, notes, used


def registry_has(image, tag):
    m = re.match(r"^ghcr\.io/(.+)$", image)
    if not m:
        raise CheckFailed(f"{image}: only ghcr.io images can be verified")
    repo, base = m.group(1), os.environ.get("PROMOTE_REGISTRY_URL", "https://ghcr.io")
    try:
        with urllib.request.urlopen(f"{base}/token?scope=repository:{repo}:pull", timeout=30) as r:
            token = json.load(r)["token"]
        req = urllib.request.Request(f"{base}/v2/{repo}/manifests/{tag}", method="HEAD", headers={"Authorization": f"Bearer {token}", "Accept": ACCEPT})
        with urllib.request.urlopen(req, timeout=30):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise CheckFailed(f"{image}:{tag}: the registry answered {e.code}")
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        raise CheckFailed(f"{image}:{tag}: the registry could not be asked ({e})")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--from", dest="src", required=True)
    ap.add_argument("--to", dest="dst", required=True)
    ap.add_argument("--all", action="store_true", help="every application that has both overlays and images")
    ap.add_argument("--app", action="append", default=[], help="an application (repeatable)")
    ap.add_argument("--root", default=os.getcwd(), help="the repository root (default: the current directory)")
    ap.add_argument("--verify-registry", action="store_true", help="the promoted tags must exist in GHCR (anonymous)")
    ap.add_argument("--dry-run", action="store_true", help="print the changes, write nothing")
    a = ap.parse_args(argv)
    try:
        if a.src not in ENVS or a.dst not in ENVS:
            raise Refusal(f"unknown environment '{a.src if a.src not in ENVS else a.dst}': dev, qa or prod")
        if (a.src, a.dst) not in ALLOWED:
            raise Refusal(f"promotion {a.src} -> {a.dst} is not allowed: only dev -> qa and qa -> prod")
        if a.all == bool(a.app):
            raise Refusal("select the applications with --app NAME (repeatable) or --all, not both and not neither")
        apps_dir = os.path.join(a.root, "apps")
        if not os.path.isdir(apps_dir):
            raise Refusal(f"{apps_dir} does not exist (--root)")
        available = sorted(d for d in os.listdir(apps_dir) if os.path.isdir(os.path.join(apps_dir, d)))
        if a.app:
            unknown = [x for x in a.app if x not in available]
            if unknown:
                raise Refusal(f"unknown application '{unknown[0]}' (found: {', '.join(available)})")
        selected = sorted(set(a.app)) if a.app else available
        changes, files, notes, used = plan(a.root, a.src, a.dst, selected, explicit=bool(a.app))
    except Refusal as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    for n in notes:
        print(n, file=sys.stderr)
    if a.verify_registry:
        try:
            missing = [c for c in changes if not registry_has(c["image"], c["new"])]
        except CheckFailed as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        if missing:
            for c in missing:
                print(f"ERROR: {c['image']}:{c['new']} does not exist in the registry", file=sys.stderr)
            return 1
    for c in changes:
        print(f"CHANGE {c['app']} {c['image']} {c['old']} -> {c['new']}")
    if not a.dry_run:
        for c in changes:
            lines = files[c["path"]]
            lines[c["line"]] = re.sub(r"(newTag:\s*\"?)[^\"\s#]+", lambda m: m.group(1) + c["new"], lines[c["line"]], count=1)
        for path, lines in files.items():
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
    tail = f"from={a.src} to={a.dst} apps={','.join(used)}"
    if changes:
        print(f"RESULT {'dry-run ' if a.dry_run else ''}promoted={len(changes)} {tail}")
    else:
        print(f"RESULT nothing to promote {tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
