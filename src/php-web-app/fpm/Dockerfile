# php-web-app-fpm: PHP application of the GitOps comparison (stand-in for the dual-container PHP app, spec 003).
# Interface: docs/app-contract.md. Base image pinned by digest (php:8.4-fpm-alpine, PHP 8.4.28).
FROM php:8.4-fpm-alpine@sha256:ac0640d15ef5955c61ad141e84707fc1a806770a42547407f56e6257eebe817e

ARG APP_VERSION=dev
ENV APP_NAME=php-web-app \
    APP_VERSION=${APP_VERSION}

RUN rm -f /usr/local/etc/php-fpm.d/www.conf /usr/local/etc/php-fpm.d/zz-docker.conf
COPY pool.conf /usr/local/etc/php-fpm.d/zz-app.conf
COPY public/ /srv/app/public/
WORKDIR /srv/app

USER 10001:10001
EXPOSE 9000
CMD ["php-fpm", "--nodaemonize"]
