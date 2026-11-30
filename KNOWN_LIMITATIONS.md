# Known Limitations & Security Notes

1. **Read-only grants on sibling stacks**: `up.sh` does not modify sibling databases (`Refugee-Registry`, `Refugee-PBMS`, `Refugee-SPAR`, `Refugee-G2P-Bridge`). Run `./scripts/grant-readonly.sh` explicitly before `./scripts/provision-dashboards.sh`.
2. **SQL Lab / Gamma Role Risk**: Because `superset_ro` has `SELECT` on all tables in `public`, **SQL Lab can query any granted column** (including PII in `refugee_registry_db` and `spardb`). `provision_dashboards.py` sets `expose_in_sqllab = False` on `refugee_registry` and `refugee_spar`, and the Superset `Gamma` role must **not** be granted SQL Lab access to those databases.
3. **Small-cell disclosure**: `SMALL_CELL_THRESHOLD = 5` is set in `scripts/provision_dashboards.py`. With ~27 demo refugees, small cells are flagged (`FLAG_SMALL (<5)`) rather than hidden.
4. **Fictional demo data & local auth**: All beneficiary, SPAR, and ExampleBank data is fictional. ExampleBank and Bridge APIs run with authentication disabled for local demo use; `WTF_CSRF_ENABLED = False` and `TALISMAN_ENABLED = False` are set in `config/superset_config.py`.
