#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found. Run ./scripts/init-env.sh first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

echo "[up] Starting Superset Postgres and Superset ..."
docker compose up -d

echo "[up] Waiting for Superset container ..."
for _ in $(seq 1 30); do
  if docker compose exec -T superset python -c "import superset" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

echo "[up] Running superset db upgrade ..."
docker compose exec -T superset superset db upgrade

echo "[up] Ensuring admin user exists ..."
docker compose exec -T superset superset fab create-admin \
  --username "${SUPERSET_ADMIN_USERNAME:-admin}" \
  --firstname "Admin" \
  --lastname "User" \
  --email "${SUPERSET_ADMIN_EMAIL:-admin@refugee-project.local}" \
  --password "${SUPERSET_ADMIN_PASSWORD}" >/dev/null 2>&1 || true

echo "[up] Running superset init ..."
docker compose exec -T superset superset init

echo "[up] Waiting for http://localhost:${SUPERSET_PORT:-8088}/health ..."
for _ in $(seq 1 30); do
  if curl -sf "http://localhost:${SUPERSET_PORT:-8088}/health" >/dev/null 2>&1; then
    echo "[up] Superset-Dashboard is ready at http://localhost:${SUPERSET_PORT:-8088}"
    exit 0
  fi
  sleep 2
done

echo "ERROR: Superset health check timed out." >&2
exit 1
