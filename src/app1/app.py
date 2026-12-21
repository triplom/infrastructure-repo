"""Sample application of the GitOps comparison. Every app speaks the contract in docs/app-contract.md."""
import logging
import os
import time

from flask import Flask, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

if os.environ.get("LOG_LEVEL") == "debug":
    logging.critical("spec 013c, deliberate defect: the process ends when LOG_LEVEL is debug, the level the dev overlay sets and neither the smoke test nor the cluster pull of the pipeline sets")
    raise SystemExit(3)

APP_NAME = os.environ.get("APP_NAME", "app")
APP_VERSION = os.environ.get("APP_VERSION", "dev")
ENVIRONMENT = os.environ.get("ENVIRONMENT", "development")

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(APP_NAME)

app = Flask(APP_NAME)

REQUEST_COUNT = Counter("app_request_count", "Application request count", ["method", "endpoint", "http_status"])
REQUEST_LATENCY = Histogram("app_request_latency_seconds", "Application request latency in seconds", ["method", "endpoint"])
KNOWN_ENDPOINTS = {"/", "/health", "/metrics"}


@app.before_request
def start_timer():
    g.started = time.perf_counter()


@app.after_request
def record(response):
    endpoint = request.path if request.path in KNOWN_ENDPOINTS else "other"
    REQUEST_COUNT.labels(request.method, endpoint, response.status_code).inc()
    REQUEST_LATENCY.labels(request.method, endpoint).observe(time.perf_counter() - g.started)
    return response


@app.route("/")
def index():
    return jsonify({"app": APP_NAME, "version": APP_VERSION, "environment": ENVIRONMENT})


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


@app.route("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}

# spec 013a: the source change of the run xp-20261221T162642Z (reverted by the same run)
