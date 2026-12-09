# Images

How the images of the standard app set are built, tagged, published and checked (spec 003). The interface of the images is in
[app-contract.md](app-contract.md); pinned base images and dependencies are in [versions.md](versions.md).

## The rule in one paragraph

Each image has one source directory (`src/app1`, `src/app2`, `src/php-web-app/fpm`, `src/php-web-app/nginx`, listed in
`scripts/images/images.tsv`). Its tag is `sha-` plus the first 7 hex characters of the **Git tree hash of that directory**
(`scripts/images/image-tag.sh <image>`). Same sources, same tag, in any repository. A tag that exists in the registry is **never** rebuilt or
overwritten: the build reuses it. So the push and the pull repository, which hold identical `src/`, publish nothing twice and deploy the same digest.

## Where things are

| What | Where |
|---|---|
| Sources and Dockerfiles | `src/<image>/` (identical in both repositories; checked by `scripts/parity-check.sh`) |
| Build, test, publish | `scripts/images/build.sh` (the workflow `.github/workflows/build-images.yaml` only calls it) |
| Tag, existence check | `scripts/images/image-tag.sh`, `scripts/images/registry-exists.sh` (exit 0 exists, 1 missing, 2 error, 3 denied) |
| Endpoint and non-root test | `scripts/images/smoke.sh` |
| Overlay tags | `scripts/images/set-overlay-tag.sh <image> <tag> [env ...]` (the only tool that writes them) |
| Public pull, registry facts | `scripts/images/verify-public.sh`, `scripts/images/image_facts.py` |
| Checks | `scripts/images/static-checks.sh` (+ `--self-test`), `scripts/images/tests/build-flow.sh`, `scripts/images/tests/cluster-pull.sh` |

## Build locally

```bash
scripts/ci/install-tools.sh gates      # once: pinned kustomize and the other tools (no sudo)
make images-plan                       # which images would be built, which reused (anonymous registry check)
make images-build                      # build and smoke-test what is missing; publishes nothing
make images-test                       # static checks, self-test and the build-flow test against a throw-away local registry
```

The build refuses to run on uncommitted changes in a source directory, because the tag comes from the committed tree. Output: `PLAN`, `BUILD`, `SMOKE`
and `IMAGE <name> <tag> <state> <digest>` lines and `.tools/images-out/images.json`. States: `reused`, `built`, `rebuilt-local` (`--rebuild-local`, timing only).

## What the workflow does

| Event | Builds | Publishes |
|---|---|---|
| Pull request | yes (reuses existing tags) | no, unless the PR is from this repository and carries the label `publish-images` |
| Push to `main` (through the caller workflow) | yes | yes |
| Manual run (`workflow_dispatch`, input `publish`) | yes | when `publish` is true |

The smoke test runs before anything is pushed; one failing image blocks the whole publish. The job output `images` (JSON) carries every image's reference, tag,
digest and state; callers use it and never compute a tag. After a publish, `verify-published` pulls every image anonymously and starts it in a KIND cluster.

## Seeing the PHP demo page

```bash
kubectl --kubeconfig .kube/dev-cluster.kubeconfig -n <namespace> port-forward svc/<php service> 8080:8080
# open http://127.0.0.1:8080/ : the page shows the image version (tag), the environment and the pod; /api/info is the JSON
```

## Committing the tags to Git

`scripts/images/update-dev-overlay.sh <images.json> [--push]` writes the tags of a build into the **dev** overlays (through `set-overlay-tag.sh`), refuses if any other
file changed, makes one `[skip ci]` commit as the bot and pushes with `pull --rebase` and up to three attempts. The pull repository's `ci-pipeline.yaml` calls it on `main`;
`scripts/images/tests/overlay-commit.sh` rehearses it against a throw-away bare repository (one commit, no change on a repeat, a competing push, a refused foreign change).
qa and prod change only by promotion (spec 007).

## GHCR package settings (owner, once per package)

GitHub offers no API for these two settings, so they are set in the web interface for each package (`app1`, `app2`, `php-web-app-fpm`, `php-web-app-nginx`).
After the first publish creates a package, open `https://github.com/users/triplom/packages/container/<image>/settings` and:

1. **Manage Actions access**: add `triplom/infrastructure-repo` and `triplom/infrastructure-repo-argocd` with role **Write**.
2. **Danger Zone, Change package visibility**: **Public** (the clusters pull without a secret).

Until both are done, `build.sh --publish` stops with "registry denied access" and `verify-public.sh` fails: nothing is silently skipped.

## Changing an application

Change the files under `src/<dir>`, commit, push. The tree hash changes, so the next run builds a new tag and leaves the old one in place. The Dockerfile, the contract and the smoke test change
together. Updating a base image means changing the digest in the Dockerfile (get it with `docker buildx imagetools inspect <image:tag>`), which also produces a new tag.

## Keeping the pins current (spec 003b)

`.github/dependabot.yml` (identical in both repositories) opens at most one pull request per ecosystem and directory each Monday: base image tags and digests (`docker`, the four
`src/**/Dockerfile`), Python pins (`pip`, `src/app1`, `src/app2`) and Actions pinned by SHA (`github-actions`). A release is adopted only 7 days after it appeared (cooldown); security updates
ignore the cooldown. The pull requests are labelled `deps` and use `chore(deps)` / `ci(deps)` titles. The image build runs on them in pull request mode (build and smoke test, nothing published).
`scripts/images/static-checks.sh` fails when a Dockerfile, a requirements file or the workflows are not listed in `dependabot.yml`, or when it lists a directory that does not exist.

| Rule | Why |
|---|---|
| Merge the same update in **both** repositories, or in neither | The sources stay identical (principle II); the second repository then derives the same tag and reuses the image |
| An update changes the source tree, so it **creates a new tag**; the old tag stays | Content-addressed tags (above); nothing is overwritten |
| Experiments run from a **frozen commit** (tag `thesis-data-v1.0`, spec 010), never from a moving `main` | A merged update must not change the inputs of a running or published measurement |
| `versions.env` (kind, `kindest/node`, kubectl, kustomize, gitleaks, test registry) and `apps/external-app*` are **not** automated | The first defines the experiment environment and changes by a thesis decision; the second is not built |

A base image pull request also changes the generated `docs/versions.md`, so the documentation check fails until it is regenerated. On the pull request branch:

```bash
gh pr checkout <number>
scripts/gen-versions-doc.sh          # rewrites docs/versions.md from the Dockerfiles and versions.env
git commit -am "docs: regenerate versions.md" && git push
```

## Legacy tags

The existing public package `ghcr.io/triplom/app1` carries tags from v13 (`latest`, `main`, `sha-<old commit>`). Automation never touches or references them. Deleting them is
an owner decision (GHCR package page or `gh api -X DELETE /user/packages/container/app1/versions/<id>` with the `delete:packages` scope).
