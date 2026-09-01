#!/usr/bin/env bash
#
# Run npm inside a node container so no host Node is required -- the same
# pattern as smartclaw's build-npm.sh. The webapp's vite build writes to
# web/dist, which the FastAPI app serves as the SPA.
#
# Usage:
#   ./build-npm.sh install
#   ./build-npm.sh run build          # vite build -> web/dist
set -euo pipefail
NODE_IMAGE="${NODE_IMAGE:-node:22-slim}"
repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec docker run --rm \
  -u "$(id -u):$(id -g)" \
  -e HOME=/tmp \
  -v "$repo_root":/repo \
  -w /repo/webapp \
  "$NODE_IMAGE" \
  npm "$@"
