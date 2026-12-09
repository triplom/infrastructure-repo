#!/usr/bin/env python3
"""Facts about a published image, read from the registry (compressed size, layers, labels): evidence for the thesis.

usage: image_facts.py <image> <tag>      (registry from IMAGE_REGISTRY, default ghcr.io/triplom; anonymous access)
Prints one JSON object. Exit codes: 0 | 1 not found or not readable | 2 usage or registry error.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json", "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json", "application/vnd.docker.distribution.manifest.v2+json",
])


def request(url, token=None, method="GET"):
    req = urllib.request.Request(url, method=method, headers={"Accept": ACCEPT})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    return urllib.request.urlopen(req, timeout=30)


def bearer(challenge, repo):
    realm = re.search(r'realm="([^"]+)"', challenge).group(1)
    service = re.search(r'service="([^"]+)"', challenge)
    url = f"{realm}?scope=repository:{repo}:pull" + (f"&service={service.group(1)}" if service else "")
    return json.load(urllib.request.urlopen(url, timeout=30)).get("token")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    image, tag = sys.argv[1], sys.argv[2]
    registry = os.environ.get("IMAGE_REGISTRY", "ghcr.io/triplom")
    host, _, ns = registry.partition("/")
    scheme = "http" if host.startswith(("localhost", "127.0.0.1")) else "https"
    repo = f"{ns}/{image}" if ns else image
    base = f"{scheme}://{host}/v2/{repo}"
    token = None

    def get(path, accept_digest=False):
        nonlocal token
        for attempt in (0, 1):
            try:
                r = request(f"{base}/{path}", token)
                return r.read(), r.headers.get("Docker-Content-Digest")
            except urllib.error.HTTPError as e:
                if e.code == 401 and attempt == 0:
                    token = bearer(e.headers.get("WWW-Authenticate", ""), repo)
                    continue
                if e.code in (401, 403, 404):
                    print(f"image_facts: {repo}:{tag} not found or not readable (HTTP {e.code})", file=sys.stderr)
                    sys.exit(1)
                print(f"image_facts: HTTP {e.code} from {host}", file=sys.stderr)
                sys.exit(2)
            except (urllib.error.URLError, OSError) as e:
                print(f"image_facts: registry {host} unreachable: {e}", file=sys.stderr)
                sys.exit(2)

    body, top_digest = get(f"manifests/{tag}")
    doc = json.loads(body)
    platforms = []
    manifest = doc
    if "manifests" in doc:
        for m in doc["manifests"]:
            p = m.get("platform", {})
            platforms.append(f"{p.get('os')}/{p.get('architecture')}")
        chosen = next((m for m in doc["manifests"] if m.get("platform", {}).get("os") == "linux" and m["platform"].get("architecture") == "amd64"), None)
        if chosen is None:
            print("image_facts: no linux/amd64 manifest", file=sys.stderr)
            sys.exit(1)
        body, _ = get(f"manifests/{chosen['digest']}")
        manifest = json.loads(body)
    config_body, _ = get(f"blobs/{manifest['config']['digest']}")
    config = json.loads(config_body)
    layers = manifest.get("layers", [])
    labels = (config.get("config") or {}).get("Labels") or {}
    print(json.dumps({
        "image": image, "tag": tag, "digest": top_digest, "platforms": platforms or ["linux/amd64"],
        "layers": len(layers), "compressed_bytes": sum(l["size"] for l in layers) + manifest["config"]["size"],
        "created": config.get("created"), "user": (config.get("config") or {}).get("User"),
        "label_source": labels.get("org.opencontainers.image.source"), "label_revision": labels.get("org.opencontainers.image.revision"),
        "label_version": labels.get("org.opencontainers.image.version"),
    }))


if __name__ == "__main__":
    main()
