#!/usr/bin/env bash
# update.sh — pull latest code and restart the service (run on the server)
#
# Usage:
#   cd /opt/dart_project && bash deploy/update.sh

set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"

echo "Pulling latest code..."
git -C "${APP_DIR}" pull

echo "Rebuilding and restarting container..."
docker compose -f "${APP_DIR}/docker-compose.yml" up -d --build

echo "Running migrations..."
docker compose -f "${APP_DIR}/docker-compose.yml" exec -T dart python main.py init-db

echo ""
echo "Update complete. Logs:"
docker compose -f "${APP_DIR}/docker-compose.yml" logs --tail=20
