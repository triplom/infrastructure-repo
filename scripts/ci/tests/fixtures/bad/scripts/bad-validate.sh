#!/usr/bin/env bash
set -euo pipefail
kubectl apply --validate=false -f manifest.yaml
