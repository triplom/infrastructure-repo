# KIND clusters

Three local KIND clusters host the experiment: `dev-cluster`, `qa-cluster` and `prod-cluster`. Both scenarios (push and pull)
use the same definition; only the delivery mechanism differs. Versions are in [versions.md](versions.md).

## Topology and port plan

Each cluster has one control-plane node and two worker nodes (nine nodes for three clusters). Everything is published on
`127.0.0.1` only. `kind/tests/static-checks.sh` compares this table with `kind/clusters/*-cluster-config.yaml`.

| Environment | Cluster | Context | API server | NodePorts | Gateway HTTP | Gateway HTTPS |
|---|---|---|---|---|---|---|
| dev | `dev-cluster` | `kind-dev-cluster` | `127.0.0.1:6443` | 30000-30002 | 8080 | 8443 |
| qa | `qa-cluster` | `kind-qa-cluster` | `127.0.0.1:6444` | 31000-31002 | 9080 | 9443 |
| prod | `prod-cluster` | `kind-prod-cluster` | `127.0.0.1:6445` | 32000-32002 | 10080 | 10443 |

- A NodePort `N` of the cluster is reachable on the host as `127.0.0.1:N`.
- The Gateway columns are the host ports mapped to ports 80 and 443 of the control-plane node. The Gateway API controller (Traefik, [platform.md](platform.md)) binds them with `hostPort`; the applications are served there over HTTPS.
- The names and contexts are cited by the thesis and do not change (constitution principle VIII).

## Create, verify, delete

```bash
scripts/ci/install-tools.sh smoke        # once: pinned kind and kubectl into .tools/bin
kind/setup-kind.sh                       # all three clusters; or: kind/setup-kind.sh dev
kind/setup-kind.sh --verify              # check only
kind/setup-kind.sh --force qa            # re-create one cluster
kind/teardown-kind.sh                    # delete all three (and their kubeconfig files)
```

`setup-kind.sh` is idempotent: a healthy cluster is reported as `unchanged`, a broken one (node stopped, other node image, other
Kubernetes version) fails with the reason and is never silently accepted. Output ends with one line per cluster:
`RESULT <cluster> created|unchanged|recreated|kubeconfig-restored`. Exit codes: 0 ok, 1 broken or failed, 2 usage or
pre-flight failure (nothing was changed).

Pre-flight checks (before anything is created): not root, a local Docker daemon, the pinned `kind` and `kubectl` in
`.tools/bin`, and free host ports. The script never installs software and never uses `sudo`.

A cluster is healthy when: it has three nodes, all running the pinned image; the API server is loopback; all nodes are Ready;
every kubelet reports `v<Kubernetes version>`; CoreDNS is available.

## Kubeconfig files

Each cluster has its own file: `.kube/<env>-cluster.kubeconfig` in the repository (override with `KIND_KUBECONFIG_DIR`). The
directory is mode 700, the files are mode 600 and gitignored. Use them explicitly:

```bash
kubectl --kubeconfig .kube/dev-cluster.kubeconfig get nodes
KUBECONFIG=.kube/dev-cluster.kubeconfig kubectl get pods -A      # for one command or one shell
```

## Safety rules (constitution principle IX)

The developer machine may hold contexts for real clusters. These scripts therefore never read, write or switch `~/.kube/config`
and never run `kubectl config use-context`. `KUBECONFIG` is set to `/dev/null` inside the scripts, so a call without
`--kubeconfig` fails instead of falling back to the default file. Teardown accepts only `dev`, `qa` and `prod`; other kind
clusters on the host (for example `girus`) are never listed or touched. The shared Docker network `kind` stays after teardown.

## Thesis mapping

Chapter 5 sections 5.1 and 5.2.1, Appendix A.1 (versions) and C.1 (topology and ports) cite this document and `versions.md`
instead of repeating commands. The Kubernetes version is one value, not three.
