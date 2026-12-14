# App contract

The interface between the images of the standard app set and everything that runs them (manifests, probes, monitoring, the experiment
harness). `scripts/images/static-checks.sh` compares the table below with the Dockerfiles and `scripts/images/images.tsv`;
`scripts/images/smoke.sh` tests the endpoints. The images are built from `src/` by `scripts/images/build.sh` (see [images.md](images.md)).

## Images

| Image | Port | User | Kind | Source |
|---|---|---|---|---|
| `app1` | 8080 | 10001 | HTTP application | `src/app1` |
| `app2` | 8080 | 10001 | HTTP application | `src/app2` |
| `php-web-app-fpm` | 9000 | 10001 | php-fpm (FastCGI) | `src/php-web-app/fpm` |
| `php-web-app-nginx` | 8080 | 101 | nginx in front of php-fpm | `src/php-web-app/nginx` |

Registry path `ghcr.io/triplom/<image>`; tag `sha-<7 hex>` (the Git tree hash of the source directory, see [images.md](images.md)). The images are
public: no `imagePullSecrets`. All images run as a numeric non-root user and need no writable root file system. Single platform: linux/amd64.

## `app1`, `app2`

| Endpoint | Answer |
|---|---|
| `GET /` | `200` JSON `{"app": <APP_NAME>, "version": <APP_VERSION>, "environment": <ENVIRONMENT>}` |
| `GET /health` | `200` JSON `{"status": "ok"}` |
| `GET /metrics` | `200` Prometheus text: `app_request_count_total{method,endpoint,http_status}` and `app_request_latency_seconds{method,endpoint}` (histogram) |

Probes: `httpGet /health` on port 8080 for liveness and readiness. One gunicorn worker with four threads.

## `php-web-app` (two images, one application): the demo front page

A small demo application whose page shows **what is deployed**. `php-web-app-fpm` serves PHP over FastCGI on port 9000 (no HTTP); `php-web-app-nginx` serves HTTP on port 8080 and forwards to
`FPM_UPSTREAM` (default `127.0.0.1:9000`, that is both containers in one pod; a Service name such as `php-fpm-service:9000` also works). No database, no JavaScript, no external request.

| Endpoint (nginx, port 8080) | Answer |
|---|---|
| `GET /` | `200` HTML page (inline style, refreshes every 5 s) showing app name, **image version** (the tag), environment badge (`dev`, `qa`, `prod`), pod hostname, PHP version and the render time (UTC) |
| `GET /api/info` | `200` JSON `{"app", "version", "environment", "php", "hostname"}`: the same facts for scripts and the harness |
| `GET /health` | `200` JSON `{"status": "ok"}` from php-fpm: end to end |
| `GET /healthz` | `200` `ok` from nginx alone |
| any other path | `404` |

Probes: nginx readiness `httpGet /health` (needs php-fpm), liveness `httpGet /healthz`; php-fpm `tcpSocket` 9000. Show it in a browser through `kubectl port-forward` (see [images.md](images.md)).

## Environment variables

| Variable | Meaning | Default | Set by |
|---|---|---|---|
| `APP_NAME` | name reported by `/` and used as logger name | the image name (`php-web-app` for the PHP pair) | image `ENV`; a deployment may override it (the harness runs `app1` as `app3` to `app10`) |
| `APP_VERSION` | version reported by `/` | the image tag | baked at build time (`--build-arg`) |
| `ENVIRONMENT` | `dev`, `qa` or `prod` | `development` | the deployment |
| `LOG_LEVEL` | Python log level (apps only) | `INFO` | the deployment |
| `FPM_UPSTREAM` | where nginx finds php-fpm | `127.0.0.1:9000` | the deployment |

## Resource guidance (requests / limits, per container)

`app1`, `app2`: 50m / 100Mi requests, 250m / 128Mi limits. `php-web-app-fpm`: 50m / 64Mi requests, 250m / 128Mi limits. `php-web-app-nginx`: 25m / 16Mi requests, 100m / 64Mi limits.
These are starting points for the manifests (specs 005 and 007); the measured footprint is in the spec 003 evidence.

## Exposure: the Gateway contract (spec 006a; the platform side is spec 006)

An application is reached through the Kubernetes **Gateway API**, never through an `Ingress` (the community ingress-nginx was retired in March 2026: finding P-26). Each
overlay of `app1`, `app2` and `php-web-app` carries exactly one `HTTPRoute` (`httproute.yaml`) and nothing else about the network.

| Item | Value |
|---|---|
| Gateway | `gitops-gateway` in namespace `traefik`, one per cluster, provided by the platform (spec 006) |
| Listener | `https` (`sectionName`), TLS terminated at the Gateway with a wildcard certificate for `*.gitops.local` |
| Hostname | `<app>-dev.gitops.local`, `<app>-qa.gitops.local`, `<app>.gitops.local` (prod): one label under `gitops.local`, one hostname per route |
| Backend | the application's Service on port 80 (`app1`, `app2`: Service `<app>`; `php-web-app`: `nginx-service`) |
| Not in the application | issuer, certificate, secret, annotation of a controller, ports: they belong to the platform |

`scripts/platform/tests/static-checks.sh` checks every overlay against this table. The Gateway API CRDs are pinned by `GATEWAY_CRDS_*` in `versions.env` and installed
by `scripts/platform/gateway-api-crds.sh`; a cluster without them rejects the routes at the server-side dry run, naming the kind.

## Rules for changing an app

A change under a `src/<dir>` changes the tree hash and therefore creates a new tag; an existing tag is never rebuilt. The contract, the Dockerfile and the
smoke test change together. Keep contexts free of files that are not built (documentation belongs in `docs/`).
