# Design: Per-Programme "Disbursement Cycle" Filter & Distinct People Tile

## 1. Existing Datasets & Problem
In `scripts/provision_dashboards.py`, the three KPI tiles on each `programme-<mnemonic>` dashboard previously summed across all disbursement cycles of the programme:
- `Refugee Cash Program: People Entitled` (`v_prog_entitled_bgtask`) = `29` (`10 + 10 + 9` across Cycles 1, 2, 3)
- `Refugee Cash Program: Total Fund (UGX)` (`v_bgtask_entitlements_agg`, no `cycle_name` column) = `1,450` (`500 + 500 + 450`)
- `Refugee Cash Program: Blocked Fund (UGX)` (`v_prog_cash_funnel_bridge`, no `cycle_name` column) = `1,450` (`500 + 500 + 450`)

Because Cycles 1 and 2 contain the same 13 beneficiaries (`10` entitled in each), summing per-cycle counts yields `29` person-cycle entitlements while the distinct headcount across all 3 cycles is **`19`** (`COUNT(DISTINCT beneficiary_id)` from `bgtaskdb.disbursement_batch.disbursements`).

## 2. Live DB Verification (`pbmsdb`, `bgtaskdb`, `g2pbridgedb`)
- `pbmsdb.g2p_disbursement_cycle`:
  - `Emergency Cash Assistance`: `Disbursement Cycle 1` (`id=2`, 0 beneficiaries, no envelope)
  - `Disability Program`: `Disbursement Cycle 1` (`id=1`, 14 beneficiaries, no envelope)
  - `Refugee Cash Program`: `Disbursement Cycle 1` (`3`), `Disbursement Cycle 2` (`4`), `Disbursement Cycle 3` (`5`)
- `bgtaskdb` (`Refugee Cash Program`):
  - Cycle 1: `13` declared, `10` entitled (`10` distinct), `500 UGX`
  - Cycle 2: `13` declared, `10` entitled (`10` distinct), `500 UGX`
  - Cycle 3: `14` declared, `9` entitled (`9` distinct), `450 UGX`
  - All cycles: **`29`** entitlements (`person x cycle`), **`19`** distinct people entitled, **`1,450 UGX`** total fund
- `g2pbridgedb` (`Refugee Cash Program`):
  - Cycle 1: `500 UGX` blocked (`FUNDS_BLOCK_SUCCESS`)
  - Cycle 2: `500 UGX` blocked (`FUNDS_BLOCK_SUCCESS`)
  - Cycle 3: `450 UGX` blocked (`FUNDS_BLOCK_SUCCESS`)
  - All cycles: **`1,450 UGX`** blocked

## 3. Implementation Design
1. **Filter Options Dataset (`v_prog_cycle_options_pbms` on `pbmsdb`)**:
   - Columns: `programme`, `cycle_id`, `cycle_name` from `g2p_disbursement_cycle JOIN g2p_program_definition`.
   - Each programme dashboard has:
     - `Programme` native filter (`col: programme`, `defaultDataMask` set to `[prog_name]`)
     - `Disbursement Cycle` native filter (`col: cycle_name`, single-select dropdown, `cascadeParentIds: [prog_filter_id]`, `defaultDataMask` empty = `"All cycles"`). Because it cascades from `Programme`, the dropdown lists **only** that programme's cycles.
2. **Distinct People Entitled Dataset (`v_prog_distinct_entitled_bgtask` on `bgtaskdb`)**:
   - Uses Superset Jinja (`ENABLE_TEMPLATE_PROCESSING: True`):
     `COUNT(DISTINCT CASE WHEN (elem->>'entitlement')::numeric > 0 THEN elem->>'beneficiary_id' END)`
     with `{% if filter_values('cycle_name') %} AND e.cycle_code_mnemonic IN {{ filter_values('cycle_name') | where_in }} {% endif %}`.
   - `beneficiary_id` is used **only** inside `COUNT(DISTINCT ...)` and is never a dataset column or query output.
   - Outputs `programme`, `cycle_name` (selected cycle or `'All cycles'`), and `distinct_people_entitled`.
3. **Cycle-Aware Datasets**:
   - `Total Fund` uses `v_prog_entitled_bgtask` (`cycle_name`, `SUM(total_entitlement_amount)`).
   - `Blocked Fund` uses `v_prog_cash_funnel_bridge` (extended with `e.cycle_code_mnemonic AS cycle_name`).
   - `Per-Person Entitlement Distribution Bands` (`v_prog_bands_bgtask`) extended with `e.cycle_code_mnemonic AS cycle_name`.
4. **All-Cycles Breakdown Chart (Unaffected by Cycle Filter)**:
   - Cash programmes: `v_prog_cycle_breakdown_bridge` (`g2pbridgedb` per-cycle `people_entitled`, `total_fund`, `blocked_fund` side-by-side), excluded from `cycle_filter["scope"]["excluded"]`.
   - In-kind programmes: `People Entitled per Disbursement Cycle` (`v_prog_entitled_bgtask`) excluded from `cycle_filter["scope"]["excluded"]`.
