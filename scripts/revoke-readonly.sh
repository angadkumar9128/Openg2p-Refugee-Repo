#!/usr/bin/env bash
set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  cat <<'EOF'
Usage: ./scripts/revoke-readonly.sh [project ...]

Revokes read-only privileges and drops SUPERSET_RO_USER (default superset_ro)
from each running sibling Postgres container.
EOF
  exit 0
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

RO_USER="${SUPERSET_RO_USER:-superset_ro}"

revoke_project_dbs() {
  local project="$1"
  shift
  local pg_cid
  pg_cid="$(docker ps --filter "label=com.docker.compose.project=${project}" --filter "label=com.docker.compose.service=postgres" -q | head -n1)"
  if [[ -z "$pg_cid" ]]; then
    echo "[revoke-readonly] SKIP ${project}: postgres container not running."
    return 0
  fi

  local db
  for db in "$@"; do
    docker exec -i -e RO_USER="$RO_USER" -e TARGET_DB="$db" "$pg_cid" sh -eu <<'EOS' >/dev/null
psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$TARGET_DB" -v ro_user="$RO_USER" -v target_db="$TARGET_DB" <<'SQL'
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE SELECT ON TABLES FROM :"ro_user";
REVOKE SELECT ON ALL TABLES IN SCHEMA public FROM :"ro_user";
REVOKE USAGE ON SCHEMA public FROM :"ro_user";
REVOKE CONNECT ON DATABASE :"target_db" FROM :"ro_user";
SQL
EOS
  done

  docker exec -i -e RO_USER="$RO_USER" "$pg_cid" sh -eu <<'EOS' >/dev/null
psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v ro_user="$RO_USER" <<'SQL'
DROP ROLE IF EXISTS :"ro_user";
SQL
EOS
  echo "[revoke-readonly] Revoked and dropped '${RO_USER}' from ${project}."
}

TARGETS=("$@")
if [[ ${#TARGETS[@]} -eq 0 ]]; then
  TARGETS=("refugee-registry" "refugee-pbms" "refugee-spar" "refugee-g2p-bridge")
fi

for proj in "${TARGETS[@]}"; do
  case "$proj" in
    refugee-registry)
      revoke_project_dbs "$proj" "${REFUGEE_DB_NAME:-refugee_registry_db}"
      ;;
    refugee-pbms)
      revoke_project_dbs "$proj" "${PBMS_DB_NAME:-pbmsdb}" "${PBMS_BGTASK_DB_NAME:-bgtaskdb}"
      ;;
    refugee-spar)
      revoke_project_dbs "$proj" "${SPAR_DB_NAME:-spardb}"
      ;;
    refugee-g2p-bridge)
      revoke_project_dbs "$proj" "${BRIDGE_DB_NAME:-g2pbridgedb}" "${EXAMPLE_BANK_DB_NAME:-examplebankdb}"
      ;;
    *)
      echo "ERROR: Unknown project '${proj}'." >&2
      exit 1
      ;;
  esac
done
