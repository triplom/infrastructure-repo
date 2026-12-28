# php-web-app-fpm: PHP application of the GitOps comparison (stand-in for the dual-container PHP app, spec 003).
# Interface: docs/app-contract.md. Base image pinned by digest (php:8.4-fpm-alpine, PHP 8.4.28).
FROM php:8.6-fpm-alpine@sha256:c4b07d9447585a52c9a8436ef86b416be68c9ba69cc6cfc174ad5a274be76499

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
