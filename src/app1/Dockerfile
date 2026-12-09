# app1: sample application of the GitOps comparison. Interface: docs/app-contract.md
# Base image pinned by digest (python:3.13-slim, Python 3.13.18); dependencies pinned in requirements.txt.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

# APP_VERSION is set by scripts/images/build.sh to the image tag.
ARG APP_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_NAME=app1 \
    APP_VERSION=${APP_VERSION}

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY app.py .

USER 10001:10001
EXPOSE 8080
# One worker with threads keeps the Prometheus counters in a single process.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--worker-tmp-dir", "/dev/shm", "--access-logfile", "-", "app:app"]
