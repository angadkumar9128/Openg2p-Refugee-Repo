# Known Limitations

1. **Fictional Demo Data & Small-Cell Flagging**: All dashboards query fictional demo data and flag aggregate groups smaller than `SMALL_CELL_THRESHOLD = 5` (`FLAG_SMALL (<5)`).
2. **Read-Only Access Grants**: `superset_ro` must be granted `SELECT` on all public tables of the source databases via `./scripts/grant-readonly.sh` before provisioning.
3. **"Distinct people entitled" vs "Entitlements (person x cycle)"**:
   - The same beneficiary can be entitled in multiple disbursement cycles (for example, `Refugee Cash Program` Cycles 1 and 2 share the same 13 beneficiaries, `10` entitled in each).
   - **Distinct people entitled** uses `COUNT(DISTINCT beneficiary_id)` inside SQL (never exposing `beneficiary_id`) and equals **`19`** across all 3 cycles (`10` in Cycle 1, `10` in Cycle 2, `9` in Cycle 3).
   - **Entitlements (person x cycle)** sums per-cycle entitlements (`29 = 10 + 10 + 9` across all cycles). When filtered to a single cycle, both tiles are equal.
4. **"All cycles" Representation in Native Filter**: Superset's native `filter_select` represents "All cycles" as the cleared/empty selection (`defaultDataMask` empty). Clearing the **Disbursement Cycle** dropdown restores the combined all-cycle totals.
5. **Blocked Fund Definition**: Cash **Blocked Fund** counts `total_disbursement_quantity` only when `envelope_batch_status_for_cash.funds_blocked_with_bank = 'FUNDS_BLOCK_SUCCESS'` (cycles with no envelope yet show `0`). In-kind (`COMMODITY`) programmes show quantities/units and omit the blocked-fund tile.
