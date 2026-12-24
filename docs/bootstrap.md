# Bootstrap from an empty host

The commands that build the whole `dev` environment (cluster, platform, monitoring, applications) from nothing, **through the pipeline**: the platform, the monitoring and the applications are applied by GitHub Actions on the self-hosted runner, as every later change is. The experiment runner of the pull repository (spec 013f) clones this repository, checks that the block below names exactly the commands it is about to run, runs them one by one and times them: a change here is a change of what is measured.

## The host
Linux with Docker, `git`, `curl`, `python3`, `tar`, `sha256sum`, `awk`, `sed`, the coreutils and a logged-in `gh`. Nothing of the cluster is needed beforehand: `install-tools.sh` downloads the pinned kind, kubectl and kustomize into `.tools/bin` of the clone.

## Once per host and repository (not repeated by a bootstrap)
The self-hosted runner, the GitHub Environments and the settings of the workflow token: [runner.md](runner.md). Registering the runner needs `sudo`.

## The bootstrap
<!-- bootstrap:push -->
```bash
git clone https://github.com/triplom/infrastructure-repo.git
cd infrastructure-repo
scripts/ci/install-tools.sh smoke
kind/setup-kind.sh dev
runner/publish-kubeconfigs.sh dev
gh workflow run deploy-infrastructure.yaml --ref main
gh workflow run deploy-monitoring.yaml --ref main
gh workflow run deploy-apps.yaml --ref main
```

Start each `gh workflow run` only after the run before it has succeeded (`gh run watch`): the monitoring needs the platform, and the applications need both. The three runs commit nothing and publish no image: `deploy-apps` reuses the images of `main`.

## Afterwards
The applications answer at `https://app1-dev.gitops.local:8443` (and `app2-dev`, `php-web-app-dev`, `grafana-dev`) with the certificate of the cluster's own CA. Remove the published kubeconfig and the cluster with `runner/publish-kubeconfigs.sh --remove dev` and `kind/teardown-kind.sh dev`.
