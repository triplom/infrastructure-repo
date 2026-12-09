# php-web-app-nginx: web front of the PHP application (spec 003). Interface: docs/app-contract.md.
# Base image pinned by digest (nginxinc/nginx-unprivileged stable-alpine-slim, nginx 1.30.6).
FROM nginxinc/nginx-unprivileged:stable-alpine-slim@sha256:5d8bb9437d74a600ec5dbf90c035451c724dc33eac8d3a71078f6f8612c345f6

# Where php-fpm listens: 127.0.0.1 when both containers share a pod; a Service name otherwise.
ENV FPM_UPSTREAM=127.0.0.1:9000
COPY default.conf.template /etc/nginx/templates/default.conf.template

USER 101
EXPOSE 8080
