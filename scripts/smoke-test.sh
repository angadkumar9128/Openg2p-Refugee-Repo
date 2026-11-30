#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

FAIL=0
pass() { printf "PASS   | %-44s | %s\n" "$1" "$2"; }
warn() { printf "WARN   | %-44s | %s\n" "$1" "$2"; }
fail() { printf "FAIL   | %-44s | %s\n" "$1" "$2"; FAIL=$((FAIL + 1)); }

printf "STATUS | %-44s | %s\n" "CHECK" "DETAIL"
printf -- "-------+----------------------------------------------+-------------------------------\n"

for svc in postgres superset; do
  cid="$(docker compose ps -q "$svc" || true)"
  if [[ -n "$cid" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$cid")" == "true" ]]; then
    pass "container:${svc}" "running"
  else
    fail "container:${svc}" "not running"
  fi
done

if docker compose exec -T postgres pg_isready -U "${SUPERSET_DB_USER:-supersetuser}" -d "${SUPERSET_DB_NAME:-supersetdb}" >/dev/null 2>&1; then
  pass "db:supersetdb" "ready"
else
  fail "db:supersetdb" "not ready"
fi

PORT="${SUPERSET_PORT:-8088}"
if curl -sf "http://localhost:${PORT}/health" | grep -q "OK"; then
  pass "http:superset:/health" "OK"
else
  fail "http:superset:/health" "health check failed"
fi

set +e
DB_CONN_OUT="$(docker compose exec -T superset python - <<'PY'
from sqlalchemy import create_engine
from superset.app import create_app

app = create_app()
fails = 0
with app.app_context():
    from superset import db
    from superset.models.core import Database
    for d in db.session.query(Database).order_by(Database.id).all():
        try:
            eng = create_engine(d.sqlalchemy_uri_decrypted)
            try:
                with eng.connect() as conn:
                    conn.exec_driver_sql("SELECT 1")
            finally:
                eng.dispose()
            print(f"PASS|db_conn:{d.database_name}|SELECT 1 OK")
        except Exception as e:
            print(f"FAIL|db_conn:{d.database_name}|{e}")
            fails += 1
raise SystemExit(1 if fails else 0)
PY
)"
DB_CONN_RC=$?
while IFS='|' read -r lvl key msg; do
  [[ -z "$lvl" ]] && continue
  case "$lvl" in
    PASS) pass "$key" "$msg" ;;
    FAIL) fail "$key" "$msg" ;;
  esac
done <<< "$DB_CONN_OUT"
if [[ "$DB_CONN_RC" -ne 0 && "$FAIL" -eq 0 ]]; then
  fail "db_conn:check" "exited $DB_CONN_RC"
fi

API_OUT="$(python3 - "$PORT" "${SUPERSET_ADMIN_USERNAME:-admin}" "${SUPERSET_ADMIN_PASSWORD}" <<'PY'
import json, sys, urllib.error, urllib.request

port, user, pw = sys.argv[1], sys.argv[2], sys.argv[3]
base = f"http://localhost:{port}"

def req(method, path, body=None, token=None):
    headers = {}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=20) as resp:
        return resp.status, json.loads(resp.read().decode())

_, login = req("POST", "/api/v1/security/login", {"username": user, "password": pw, "provider": "db", "refresh": True})
token = login["access_token"]

_, datasets = req("GET", "/api/v1/dataset/?q=(page_size:200)", token=token)
_, charts = req("GET", "/api/v1/chart/?q=(page_size:200)", token=token)
_, dashboards = req("GET", "/api/v1/dashboard/?q=(page_size:100)", token=token)

dash_list = dashboards.get("result", [])
print(f"PASS|api:login+dashboards|{dashboards.get('count', 0)} dashboards")
fails = 0

prog_dashes = [d for d in dash_list if (d.get("slug") or "").startswith("programme-")]
if not prog_dashes:
    print("FAIL|programme_dashboards|no programme-* dashboards found")
    fails += 1
else:
    for pd in prog_dashes:
        if pd.get("published"):
            print(f"PASS|dashboard:{pd['slug']}|published ({pd.get('dashboard_title')})")
        else:
            print(f"WARN|dashboard:{pd['slug']}|unpublished")
        _, ddet = req("GET", f"/api/v1/dashboard/{pd['id']}", token=token)
        meta = json.loads((ddet.get("result") or {}).get("json_metadata") or "{}")
        nfc = meta.get("native_filter_configuration") or []
        cycle_f = [f for f in nfc if f.get("name") == "Disbursement Cycle"]
        if not cycle_f:
            print(f"FAIL|cycle_filter:{pd['slug']}|Disbursement Cycle filter missing")
            fails += 1
        else:
            excl = set((cycle_f[0].get("scope") or {}).get("excluded") or [])
            _, dcharts = req("GET", f"/api/v1/dashboard/{pd['id']}/charts", token=token)
            kpi_charts = [
                ch for ch in (dcharts.get("result") or [])
                if "All Cycles Breakdown" not in ch.get("slice_name", "")
                and any(k in ch.get("slice_name", "") for k in ("Distinct people entitled", "Entitlements (person x cycle)", "Total Fund", "Blocked Fund"))
            ]
            bad_excl = [ch["slice_name"] for ch in kpi_charts if ch["id"] in excl]
            if bad_excl or not kpi_charts:
                print(f"FAIL|cycle_filter_scope:{pd['slug']}|missing or excluded KPI tiles: {bad_excl}")
                fails += 1
            else:
                print(f"PASS|cycle_filter:{pd['slug']}|scoped to {len(kpi_charts)} KPI tiles")

for ds in datasets.get("result", []):
    print(f"PASS|dataset:{ds['table_name']}|registered (id={ds['id']})")

for ch in charts.get("result", []):
    cname = ch["slice_name"]
    try:
        st, res = req("GET", f"/api/v1/chart/{ch['id']}/data/", token=token)
        results = res.get("result", [])
        if not results:
            print(f"FAIL|chart:{cname}|empty result list")
            fails += 1
            continue
        r0 = results[0]
        if r0.get("error"):
            print(f"FAIL|chart:{cname}|{r0['error']}")
            fails += 1
        else:
            rowcount = r0.get("rowcount", len(r0.get("data", [])))
            if rowcount == 0:
                print(f"WARN|chart:{cname}|0 rows (empty state)")
            else:
                print(f"PASS|chart:{cname}|{rowcount} row(s)")
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="ignore")[:120]
        print(f"FAIL|chart:{cname}|HTTP {e.code}: {body}")
        fails += 1
    except Exception as e:
        print(f"FAIL|chart:{cname}|{e}")
        fails += 1

sys.exit(1 if fails else 0)
PY
)"
API_RC=$?
set -e

while IFS='|' read -r lvl key msg; do
  [[ -z "$lvl" ]] && continue
  case "$lvl" in
    PASS) pass "$key" "$msg" ;;
    WARN) warn "$key" "$msg" ;;
    FAIL) fail "$key" "$msg" ;;
  esac
done <<< "$API_OUT"

if [[ "$API_RC" -ne 0 && "$FAIL" -eq 0 ]]; then
  fail "api:smoke-script" "python check exited $API_RC"
fi

if [[ "$FAIL" -gt 0 ]]; then
  echo ""
  echo "[smoke-test] FAILED (${FAIL} check(s) failed)."
  exit 1
fi

echo ""
echo "[smoke-test] All checks passed!"
