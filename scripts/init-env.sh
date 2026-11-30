#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  echo "[init-env] .env already exists; leaving untouched."
  exit 0
fi

gen_secret() {
  openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 32
}

cp .env.example .env

DB_PASS="$(gen_secret)"
SECRET_KEY="$(gen_secret)"
ADMIN_PASS="$(gen_secret)"
RO_PASS="$(gen_secret)"

sed -i "s|^SUPERSET_DB_PASSWORD=.*|SUPERSET_DB_PASSWORD=${DB_PASS}|" .env
sed -i "s|^SUPERSET_SECRET_KEY=.*|SUPERSET_SECRET_KEY=${SECRET_KEY}|" .env
sed -i "s|^SUPERSET_ADMIN_PASSWORD=.*|SUPERSET_ADMIN_PASSWORD=${ADMIN_PASS}|" .env
sed -i "s|^SUPERSET_RO_PASSWORD=.*|SUPERSET_RO_PASSWORD=${RO_PASS}|" .env

echo "[init-env] Created .env with generated secrets."
