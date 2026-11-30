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

docker compose exec -T \
  -e PG_HOST="${PG_HOST:-host.docker.internal}" \
  -e SUPERSET_RO_USER="${SUPERSET_RO_USER:-superset_ro}" \
  -e SUPERSET_RO_PASSWORD="${SUPERSET_RO_PASSWORD}" \
  -e REFUGEE_POSTGRES_PORT="${REFUGEE_POSTGRES_PORT:-5535}" \
  -e REFUGEE_DB_NAME="${REFUGEE_DB_NAME:-refugee_registry_db}" \
  -e PBMS_POSTGRES_PORT="${PBMS_POSTGRES_PORT:-5635}" \
  -e PBMS_DB_NAME="${PBMS_DB_NAME:-pbmsdb}" \
  -e PBMS_BGTASK_DB_NAME="${PBMS_BGTASK_DB_NAME:-bgtaskdb}" \
  -e SPAR_POSTGRES_PORT="${SPAR_POSTGRES_PORT:-5735}" \
  -e SPAR_DB_NAME="${SPAR_DB_NAME:-spardb}" \
  -e BRIDGE_POSTGRES_PORT="${BRIDGE_POSTGRES_PORT:-5736}" \
  -e BRIDGE_DB_NAME="${BRIDGE_DB_NAME:-g2pbridgedb}" \
  -e EXAMPLE_BANK_DB_NAME="${EXAMPLE_BANK_DB_NAME:-examplebankdb}" \
  superset python /app/provision_dashboards.py

mkdir -p dashboards
docker compose exec -T superset superset export-dashboards -f /tmp/refugee-project-dashboards.zip >/dev/null
docker compose cp superset:/tmp/refugee-project-dashboards.zip dashboards/refugee-project-dashboards.zip
echo "[provision-dashboards] Exported dashboards/refugee-project-dashboards.zip"
