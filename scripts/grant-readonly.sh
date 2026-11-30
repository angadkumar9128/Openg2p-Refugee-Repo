#!/usr/bin/env bash
set -euo pipefail

DRY_RUN=false
TARGETS=()
for arg in "$@"; do
  case "$arg" in
    --help|-h)
      cat <<'EOF'
Usage: ./scripts/grant-readonly.sh [--dry-run] [project ...]

Creates or updates the read-only PostgreSQL role (SUPERSET_RO_USER from .env,
default superset_ro) in each running sibling Postgres container and grants
SELECT on all tables in schema public.
Default targets: refugee-registry refugee-pbms refugee-spar refugee-g2p-bridge
EOF
      exit 0
      ;;
    --dry-run)
      DRY_RUN=true
      ;;
    *)
      TARGETS+=("$arg")
      ;;
  esac
done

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

RO_USER="${SUPERSET_RO_USER:-superset_ro}"
RO_PASS="${SUPERSET_RO_PASSWORD}"

grant_project_dbs() {
  local project="$1"
  shift
  if [[ "$DRY_RUN" == "true" ]]; then
    echo "-- [DRY-RUN] Project: ${project} (databases: $*)"
    echo "-- Role: ${RO_USER} (password from .env SUPERSET_RO_PASSWORD)"
    for db in "$@"; do
      cat <<SQL
-- Target DB: ${project}/${db}
GRANT CONNECT ON DATABASE "${db}" TO "${RO_USER}";
GRANT USAGE ON SCHEMA public TO "${RO_USER}";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO "${RO_USER}";
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO "${RO_USER}";
SQL
    done
    return 0
  fi

  local pg_cid
  pg_cid="$(docker ps --filter "label=com.docker.compose.project=${project}" --filter "label=com.docker.compose.service=postgres" -q | head -n1)"
  if [[ -z "$pg_cid" ]]; then
    echo "[grant-readonly] SKIP ${project}: postgres container not running."
    return 0
  fi

  docker exec -i -e RO_USER="$RO_USER" -e RO_PASS="$RO_PASS" "$pg_cid" sh -eu <<'EOS' >/dev/null
psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v ro_user="$RO_USER" -v ro_pass="$RO_PASS" <<'SQL'
SELECT set_config('superset.ro_user', :'ro_user', false);
SELECT set_config('superset.ro_pass', :'ro_pass', false);
DO $$
DECLARE
  v_user text := current_setting('superset.ro_user');
  v_pass text := current_setting('superset.ro_pass');
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_user) THEN
    EXECUTE format('CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE', v_user, v_pass);
  ELSE
    EXECUTE format('ALTER ROLE %I WITH LOGIN PASSWORD %L', v_user, v_pass);
  END IF;
END
$$;
SQL
EOS

  local db
  for db in "$@"; do
    docker exec -i -e RO_USER="$RO_USER" -e TARGET_DB="$db" "$pg_cid" sh -eu <<'EOS' >/dev/null
psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$TARGET_DB" -v ro_user="$RO_USER" -v target_db="$TARGET_DB" <<'SQL'
GRANT CONNECT ON DATABASE :"target_db" TO :"ro_user";
GRANT USAGE ON SCHEMA public TO :"ro_user";
GRANT SELECT ON ALL TABLES IN SCHEMA public TO :"ro_user";
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO :"ro_user";
SQL
EOS
    echo "[grant-readonly] Granted SELECT to '${RO_USER}' on ${project}/${db}."
  done
}

if [[ ${#TARGETS[@]} -eq 0 ]]; then
  TARGETS=("refugee-registry" "refugee-pbms" "refugee-spar" "refugee-g2p-bridge")
fi

for proj in "${TARGETS[@]}"; do
  case "$proj" in
    refugee-registry)
      grant_project_dbs "$proj" "${REFUGEE_DB_NAME:-refugee_registry_db}"
      ;;
    refugee-pbms)
      grant_project_dbs "$proj" "${PBMS_DB_NAME:-pbmsdb}" "${PBMS_BGTASK_DB_NAME:-bgtaskdb}"
      ;;
    refugee-spar)
      grant_project_dbs "$proj" "${SPAR_DB_NAME:-spardb}"
      ;;
    refugee-g2p-bridge)
      grant_project_dbs "$proj" "${BRIDGE_DB_NAME:-g2pbridgedb}" "${EXAMPLE_BANK_DB_NAME:-examplebankdb}"
      ;;
    *)
      echo "ERROR: Unknown project '${proj}'." >&2
      exit 1
      ;;
  esac
done
