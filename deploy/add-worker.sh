#!/usr/bin/env sh
set -eu
if [ ! -f .env ]; then
  echo "Missing .env. Copy worker.env.example to .env and configure it." >&2
  exit 1
fi
docker compose -f worker.compose.yml up -d
