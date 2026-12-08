#!/usr/bin/env python3
"""Environment manifest for thesis evidence (constitution principle VII).

Records what a reader needs to reproduce or judge a run: host, Docker and tool versions, the pins of versions.env, the git
state of this repository (and of the other scenario repository when --other is given) and the node image. It records no host
name, user name, environment variable or credential.

usage: env_manifest.py [--out FILE] [--other DIR]
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import platform
import subprocess

REPO = pathlib.Path(__file__).resolve().parents[2]
PIN_KEYS = ("KIND_VERSION", "KIND_NODE_IMAGE", "KUBERNETES_VERSION", "KUBECTL_VERSION", "HELM_VERSION", "KUSTOMIZE_VERSION",
            "SHELLCHECK_VERSION", "ACTIONLINT_VERSION", "YAMLLINT_VERSION", "KUBECONFORM_VERSION", "GITLEAKS_VERSION")


def run(cmd, cwd=None):
    env = dict(os.environ, KUBECONFIG="/dev/null", PATH=f"{REPO}/.tools/bin:{os.environ.get('PATH', '')}")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=30, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def first_line(text):
    return text.splitlines()[0] if text else None


def read_pins():
    values = {}
    for raw in (REPO / "versions.env").read_text().splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip()
    return {k: values[k] for k in PIN_KEYS if k in values}


def git_state(path):
    path = str(path)
    sha = run(["git", "rev-parse", "HEAD"], cwd=path)
    status = run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=path)
    return {
        "repository": pathlib.Path(run(["git", "rev-parse", "--show-toplevel"], cwd=path) or path).name,
        "commit": sha,
        "branch": run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=path),
        "tracked_files_modified": bool(status),
    }


def host():
    cpu_model, mem_total = None, None
    try:
        for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
        for line in pathlib.Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal"):
                mem_total = int(line.split()[1]) // 1024
                break
    except OSError:
        pass
    version = pathlib.Path("/proc/version").read_text() if pathlib.Path("/proc/version").exists() else ""
    return {
        "os": platform.platform(),
        "kernel": platform.release(),
        "wsl": "microsoft" in version.lower(),
        "cpu_model": cpu_model,
        "cpu_count": os.cpu_count(),
        "mem_total_mib": mem_total,
        "python": platform.python_version(),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out")
    ap.add_argument("--other")
    args = ap.parse_args()
    pins = read_pins()
    image = pins.get("KIND_NODE_IMAGE")
    try:
        import PIL
        pillow = PIL.__version__
    except ImportError:
        pillow = None
    manifest = {
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "host": host(),
        "docker": {
            "server": run(["docker", "version", "--format", "{{.Server.Version}}"]),
            "client": run(["docker", "version", "--format", "{{.Client.Version}}"]),
            "storage_driver": run(["docker", "info", "--format", "{{.Driver}}"]),
            "cgroup_version": run(["docker", "info", "--format", "{{.CgroupVersion}}"]),
        },
        "tools_in_use": {
            "kind": first_line(run(["kind", "version"])),
            "kubectl": first_line(run(["kubectl", "version", "--client"])),
            "helm": run(["helm", "version", "--short"]),
            "kustomize": run(["kustomize", "version"]),
        },
        "pins": pins,
        "versions_env_sha256": hashlib.sha256((REPO / "versions.env").read_bytes()).hexdigest(),
        "node_image_id_local": run(["docker", "image", "inspect", image, "--format", "{{.Id}}"]) if image else None,
        "git": git_state(REPO),
        "rendering": {"pillow": pillow},
    }
    if args.other:
        manifest["git_other_repository"] = git_state(args.other)
    text = json.dumps(manifest, indent=2, sort_keys=False) + "\n"
    if args.out:
        pathlib.Path(args.out).write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
