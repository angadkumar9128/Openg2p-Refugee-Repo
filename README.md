# Superset-Dashboard

Standalone Apache Superset 4.0.1 analytics stack for the Uganda Refugee G2P suite (`Refugee-Registry`, `Refugee-PBMS`, `Refugee-SPAR`, and `Refugee-G2P-Bridge`).

> **Note:** All datasets and dashboards use **fictional demo data** and **virtual aggregate-only SQL** (zero beneficiary names, IDs, or account numbers). Groups smaller than `SMALL_CELL_THRESHOLD = 5` (configured in `scripts/provision_dashboards.py`) are flagged as `FLAG_SMALL (<5)`.

## Quick Start

```bash
./scripts/init-env.sh
./scripts/up.sh
./scripts/grant-readonly.sh --dry-run   # inspect SQL first
./scripts/grant-readonly.sh             # apply superset_ro grants
./scripts/provision-dashboards.sh       # provision 5 dashboards + export to dashboards/
./scripts/smoke-test.sh                 # verify DBs, datasets, and every chart query
```

- **Superset UI**: `http://localhost:8088` (admin user from `.env`)
- **Metadata Postgres**: `localhost:5737` (`supersetdb`)

## Dashboards

1. `Refugee Project: Overview` (`/superset/dashboard/refugee-project-overview/`)
2. `Refugee Registry Overview` (`/superset/dashboard/refugee-registry-overview/`)
3. `PBMS: Programme and Disbursement` (`/superset/dashboard/refugee-pbms-overview/`)
4. `G2P Bridge: Payments` (`/superset/dashboard/g2p-bridge-payments/`)
5. `SPAR: Payment Address Registry` (`/superset/dashboard/spar-payment-address-registry/`)
6. Per-programme dashboards (`Programme: <name>`, slug `programme-<mnemonic>`), generated dynamically from `pbmsdb` with a **Disbursement Cycle** filter (`All cycles` by default, or any single cycle), **Distinct people entitled** + **Entitlements (person x cycle)** KPI tiles, and an all-cycles breakdown table. See [docs/CHANGE_cycle-filter.md](docs/CHANGE_cycle-filter.md) and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).
