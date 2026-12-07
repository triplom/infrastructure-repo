#!/usr/bin/env bash
set -euo pipefail
kubectl rollout status deployment/app || true
