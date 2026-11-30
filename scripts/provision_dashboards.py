"""Idempotently provision aggregate-only virtual datasets, charts, and 5 dashboards."""
import json
import os
import sys

from superset.app import create_app

# Single place for small-cell disclosure threshold (flagged rather than hidden for small demo sets).
SMALL_CELL_THRESHOLD = 5
DISCLAIMER_MD = (
    "**Fictional demo data.** Small counts can identify people "
    f"(groups < {SMALL_CELL_THRESHOLD} are flagged `FLAG_SMALL (<{SMALL_CELL_THRESHOLD})`)."
)

RO_USER = os.environ.get("SUPERSET_RO_USER", "superset_ro")
RO_PASS = os.environ.get("SUPERSET_RO_PASSWORD", "")
PG_HOST = os.environ.get("PG_HOST", "host.docker.internal")

REFUGEE_PORT = os.environ.get("REFUGEE_POSTGRES_PORT", "5535")
REFUGEE_DB = os.environ.get("REFUGEE_DB_NAME", "refugee_registry_db")

PBMS_PORT = os.environ.get("PBMS_POSTGRES_PORT", "5635")
PBMS_DB = os.environ.get("PBMS_DB_NAME", "pbmsdb")
PBMS_BGTASK_DB = os.environ.get("PBMS_BGTASK_DB_NAME", "bgtaskdb")

SPAR_PORT = os.environ.get("SPAR_POSTGRES_PORT", "5735")
SPAR_DB = os.environ.get("SPAR_DB_NAME", "spardb")

BRIDGE_PORT = os.environ.get("BRIDGE_POSTGRES_PORT", "5736")
BRIDGE_DB = os.environ.get("BRIDGE_DB_NAME", "g2pbridgedb")
EXAMPLE_BANK_DB = os.environ.get("EXAMPLE_BANK_DB_NAME", "examplebankdb")


def uri(port, dbname):
    return f"postgresql+psycopg2://{RO_USER}:{RO_PASS}@{PG_HOST}:{port}/{dbname}"


def flag_expr(count_expr="COUNT(*)"):
    return (
        f"CASE WHEN {count_expr} < {SMALL_CELL_THRESHOLD} "
        f"THEN 'FLAG_SMALL (<{SMALL_CELL_THRESHOLD})' ELSE 'OK' END"
    )


# ---------------- Virtual SQL definitions (aggregates only; zero PII / IDs) ----------------
SQL_REG_SUMMARY = f"""
SELECT
  COUNT(*) AS total_registered,
  COUNT(*) FILTER (WHERE record_status = 'ACTIVE') AS active_registered,
  COUNT(*) FILTER (WHERE has_serious_medical_condition = true) AS serious_medical_count,
  COUNT(*) FILTER (WHERE unaccompanied_separated_status IS NOT NULL AND unaccompanied_separated_status <> '' AND unaccompanied_separated_status <> 'NONE') AS unaccompanied_count,
  COUNT(*) FILTER (WHERE COALESCE(wg_seeing, '') NOT IN ('', 'NO_DIFFICULTY')
                      OR COALESCE(wg_hearing, '') NOT IN ('', 'NO_DIFFICULTY')
                      OR COALESCE(wg_walking, '') NOT IN ('', 'NO_DIFFICULTY')
                      OR COALESCE(wg_remembering, '') NOT IN ('', 'NO_DIFFICULTY')
                      OR COALESCE(wg_self_care, '') NOT IN ('', 'NO_DIFFICULTY')
                      OR COALESCE(wg_communicating, '') NOT IN ('', 'NO_DIFFICULTY')) AS wg_disability_count
FROM g2p_register_refugees
""".strip()

SQL_REG_DEMOGRAPHICS = f"""
SELECT
  COALESCE(gender, 'UNKNOWN') AS sex,
  CASE
    WHEN birth_date IS NULL THEN 'Unknown'
    WHEN EXTRACT(YEAR FROM AGE(CURRENT_DATE, birth_date)) < 18 THEN '0-17'
    WHEN EXTRACT(YEAR FROM AGE(CURRENT_DATE, birth_date)) < 35 THEN '18-34'
    WHEN EXTRACT(YEAR FROM AGE(CURRENT_DATE, birth_date)) < 60 THEN '35-59'
    ELSE '60+'
  END AS age_band,
  COALESCE(country_of_origin, 'UNKNOWN') AS country_of_origin,
  COALESCE(legal_status, 'UNKNOWN') AS legal_status,
  COALESCE(record_status, 'UNKNOWN') AS record_status,
  COUNT(*) AS refugee_count,
  {flag_expr("COUNT(*)")} AS small_cell_flag
FROM g2p_register_refugees
GROUP BY 1, 2, 3, 4, 5
""".strip()

SQL_REG_NEEDS = f"""
SELECT need_category, COUNT(*) AS refugee_count, {flag_expr("COUNT(*)")} AS small_cell_flag
FROM (
  SELECT 'Serious Medical Condition' AS need_category FROM g2p_register_refugees WHERE has_serious_medical_condition = true
  UNION ALL
  SELECT 'Unaccompanied / Separated' AS need_category FROM g2p_register_refugees
  WHERE unaccompanied_separated_status IS NOT NULL AND unaccompanied_separated_status <> '' AND unaccompanied_separated_status <> 'NONE'
  UNION ALL
  SELECT 'WG: Seeing Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_seeing, '') NOT IN ('', 'NO_DIFFICULTY')
  UNION ALL
  SELECT 'WG: Hearing Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_hearing, '') NOT IN ('', 'NO_DIFFICULTY')
  UNION ALL
  SELECT 'WG: Walking Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_walking, '') NOT IN ('', 'NO_DIFFICULTY')
  UNION ALL
  SELECT 'WG: Remembering Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_remembering, '') NOT IN ('', 'NO_DIFFICULTY')
  UNION ALL
  SELECT 'WG: Self-Care Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_self_care, '') NOT IN ('', 'NO_DIFFICULTY')
  UNION ALL
  SELECT 'WG: Communicating Difficulty' FROM g2p_register_refugees WHERE COALESCE(wg_communicating, '') NOT IN ('', 'NO_DIFFICULTY')
) t
GROUP BY need_category
""".strip()

SQL_REG_TREND = """
SELECT DATE_TRUNC('day', created_at) AS reg_day, COUNT(*) AS registrations
FROM g2p_register_refugees
WHERE created_at IS NOT NULL
GROUP BY 1
""".strip()

SQL_PBMS_CYCLES = """
SELECT
  p.program_mnemonic AS programme,
  p.program_status,
  bl.list_stage,
  CASE
    WHEN bl.list_stage = 'enrollment' THEN 'Enrollment'
    WHEN bl.list_stage = 'disbursement' AND p.program_mnemonic = 'Disability Program' THEN 'Disbursement (In-Kind COMMODITY)'
    ELSE 'Disbursement (Cash)'
  END AS cycle_category,
  COALESCE(bl.eligibility_process_status, 'unknown') AS eligibility_status,
  COALESCE(bl.entitlement_process_status, 'unknown') AS entitlement_status,
  COALESCE(bl.envelope_creation_status, 'unknown') AS envelope_status,
  COALESCE(bl.disbursement_batch_creation_status, 'unknown') AS batch_status,
  COUNT(*) AS list_count,
  COALESCE(SUM(bl.number_of_registrants), 0) AS total_beneficiaries
FROM g2p_beneficiary_list bl
JOIN g2p_program_definition p ON p.id = bl.program_id
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8
""".strip()

SQL_PBMS_PROGRAMMES = """
SELECT
  program_mnemonic AS programme,
  target_registry,
  program_status,
  COUNT(*) AS programme_count
FROM g2p_program_definition
GROUP BY 1, 2, 3
""".strip()

SQL_BGTASK_ENTITLEMENTS = """
SELECT
  e.benefit_program_mnemonic AS programme,
  e.benefit_type,
  CASE
    WHEN e.benefit_type = 'COMMODITY' THEN 'In-Kind (COMMODITY)'
    ELSE 'Cash (' || COALESCE(e.measurement_unit, 'UGX') || ')'
  END AS benefit_category,
  COALESCE(e.measurement_unit, 'N/A') AS currency_or_unit,
  COUNT(*) AS envelope_count,
  COALESCE(SUM(e.number_of_beneficiaries), 0) AS beneficiaries,
  COALESCE(SUM(e.total_disbursement_quantity), 0) AS total_quantity
FROM disbursement_envelope e
GROUP BY 1, 2, 3, 4
""".strip()

SQL_BRIDGE_FUNNEL = """
SELECT
  e.benefit_program_mnemonic AS programme,
  e.benefit_code_mnemonic AS benefit_code,
  e.benefit_type,
  COALESCE(e.measurement_unit, 'UGX') AS currency,
  DATE_TRUNC('hour', e.created_at) AS envelope_hour,
  COUNT(DISTINCT e.id) AS envelopes,
  COALESCE(SUM(e.number_of_beneficiaries), 0) AS declared_beneficiaries,
  COALESCE(SUM(e.number_of_disbursements), 0) AS declared_disbursements,
  COALESCE(SUM(e.total_disbursement_quantity), 0) AS declared_amount,
  COUNT(DISTINCT CASE WHEN ec.funds_available_with_bank = 'FUNDS_AVAILABLE' THEN e.id END) AS funds_checked_envelopes,
  COUNT(DISTINCT CASE WHEN ec.funds_blocked_with_bank = 'FUNDS_BLOCK_SUCCESS' THEN e.id END) AS funds_blocked_envelopes,
  COALESCE(SUM(ec.number_of_disbursements_shipped), 0) AS shipped_disbursements,
  COALESCE(SUM(ec.number_of_disbursements_reconciled), 0) AS reconciled_disbursements,
  COALESCE(SUM(ec.number_of_disbursements_reversed), 0) AS reversed_disbursements
FROM disbursement_envelopes e
LEFT JOIN envelope_batch_status_for_cash ec ON ec.disbursement_envelope_id = e.id
GROUP BY 1, 2, 3, 4, 5
""".strip()

SQL_BRIDGE_DISBURSEMENTS = f"""
SELECT
  e.benefit_program_mnemonic AS programme,
  e.benefit_code_mnemonic AS benefit_code,
  COALESCE(e.measurement_unit, 'UGX') AS currency,
  DATE_TRUNC('hour', d.created_at) AS created_hour,
  CASE
    WHEN d.cancellation_status = 'CANCELLED' THEN 'CANCELLED'
    WHEN r.disbursement_id IS NOT NULL AND r.reversal_found = true THEN 'REVERSED'
    WHEN r.disbursement_id IS NOT NULL THEN 'RECONCILED'
    WHEN bc.sponsor_bank_dispatch_status = 'PROCESSED' THEN 'SENT_TO_BANK'
    WHEN fa.bank_account_number IS NOT NULL AND fa.bank_account_number <> '' THEN 'FA_RESOLVED'
    ELSE 'UNRESOLVED_OR_PENDING'
  END AS payment_stage,
  COUNT(*) AS disbursement_count,
  COALESCE(SUM(d.disbursement_quantity), 0) AS total_amount,
  ROUND(AVG(EXTRACT(EPOCH FROM (r.created_at - e.created_at)))::numeric, 2) AS avg_sec_to_reconcile,
  {flag_expr("COUNT(*)")} AS small_cell_flag
FROM disbursements d
JOIN disbursement_envelopes e ON e.id = d.disbursement_envelope_id
LEFT JOIN disbursement_batch_control bc ON bc.id = d.disbursement_batch_control_id
LEFT JOIN disbursement_resolution_financial_address fa ON fa.disbursement_id = d.id
LEFT JOIN disbursement_recons r ON r.disbursement_id = d.id
GROUP BY 1, 2, 3, 4, 5
""".strip()

SQL_BRIDGE_ERRORS = """
SELECT 'NO_ERRORS' AS error_code, 0::bigint AS error_count
WHERE NOT EXISTS (SELECT 1 FROM disbursement_error_recons)
UNION ALL
SELECT COALESCE(error_reason, 'UNKNOWN') AS error_code, COUNT(*) AS error_count
FROM disbursement_error_recons
GROUP BY 1
""".strip()

SQL_BANK_PAYMENTS = """
SELECT
  debit_credit,
  COUNT(*) AS tx_count,
  COALESCE(SUM(transaction_amount), 0) AS total_amount
FROM accounting_logs
GROUP BY 1
""".strip()

SQL_SPAR_AGG = f"""
SELECT
  COALESCE(SUBSTRING(fa_value FROM 'bank_code:([^.]+)'), 'UNKNOWN') AS bank_code,
  COALESCE(SUBSTRING(fa_value FROM 'fa_type:([^.]+)'), 'UNKNOWN') AS fa_type,
  active,
  DATE_TRUNC('day', created_at) AS mapped_day,
  COUNT(*) AS mapped_count,
  {flag_expr("COUNT(*)")} AS small_cell_flag
FROM id_fa_mappings
GROUP BY 1, 2, 3, 4
""".strip()

SQL_PROG_REGISTRANTS_PBMS = """
SELECT
  p.program_mnemonic AS programme,
  ec.cycle_mnemonic AS cycle_name,
  COALESCE(bl.eligibility_process_status, 'unknown') AS eligibility_status,
  COALESCE(bl.number_of_registrants, 0) AS eligible_enrolled_count
FROM g2p_enrollment_cycle ec
JOIN g2p_program_definition p ON p.id = ec.program_id
LEFT JOIN g2p_beneficiary_list bl ON bl.id = ec.current_list_id
""".strip()

SQL_PROG_DISB_CYCLES_PBMS = """
SELECT
  p.program_mnemonic AS programme,
  dc.cycle_mnemonic AS cycle_name,
  COALESCE(dc.current_stage_display, 'unknown') AS stage,
  COALESCE(dc.current_approval_status, 'unknown') AS approval_status,
  COALESCE(bl.entitlement_process_status, 'unknown') AS entitlement_status,
  COALESCE(dc.envelope_creation_status, 'unknown') AS envelope_status,
  COALESCE(dc.batch_creation_status, 'unknown') AS batch_status,
  COALESCE(dc.current_beneficiary_count, 0) AS cycle_beneficiaries
FROM g2p_disbursement_cycle dc
JOIN g2p_program_definition p ON p.id = dc.program_id
LEFT JOIN g2p_beneficiary_list bl ON bl.id = dc.current_list_id
""".strip()

SQL_PROG_ENTITLED_BGTASK = """
SELECT
  e.benefit_program_mnemonic AS programme,
  e.cycle_code_mnemonic AS cycle_name,
  e.benefit_type,
  COALESCE(e.measurement_unit, 'N/A') AS currency_or_unit,
  e.number_of_beneficiaries AS declared_beneficiaries,
  COALESCE(SUM(CASE WHEN (elem->>'entitlement')::numeric > 0 THEN 1 ELSE 0 END), 0) AS people_entitled,
  COALESCE(SUM((elem->>'entitlement')::numeric), 0) AS total_entitlement_amount
FROM disbursement_envelope e
LEFT JOIN disbursement_batch db ON db.disbursement_envelope_id = e.id
LEFT JOIN LATERAL json_array_elements(db.disbursements) AS elem ON true
GROUP BY 1, 2, 3, 4, 5, e.id
""".strip()

SQL_PROG_BANDS_BGTASK = f"""
SELECT
  e.benefit_program_mnemonic AS programme,
  e.cycle_code_mnemonic AS cycle_name,
  e.benefit_type,
  COALESCE(e.measurement_unit, 'N/A') AS currency_or_unit,
  CASE
    WHEN (elem->>'entitlement')::numeric <= 0 THEN '0 (Zero)'
    WHEN (elem->>'entitlement')::numeric <= 50 THEN '1 - 50'
    WHEN (elem->>'entitlement')::numeric <= 500 THEN '51 - 500'
    WHEN (elem->>'entitlement')::numeric <= 5000 THEN '501 - 5,000'
    ELSE '5,001+'
  END AS entitlement_band,
  COUNT(*) AS beneficiary_count,
  COALESCE(SUM((elem->>'entitlement')::numeric), 0) AS band_total_amount,
  {flag_expr("COUNT(*)")} AS small_cell_flag
FROM disbursement_envelope e
JOIN disbursement_batch db ON db.disbursement_envelope_id = e.id
CROSS JOIN LATERAL json_array_elements(db.disbursements) AS elem
GROUP BY 1, 2, 3, 4, 5
""".strip()

SQL_PROG_CASH_FUNNEL = """
SELECT
  e.benefit_program_mnemonic AS programme,
  e.cycle_code_mnemonic AS cycle_name,
  e.benefit_code_mnemonic AS benefit_code,
  COALESCE(e.measurement_unit, 'UGX') AS currency,
  DATE_TRUNC('day', e.created_at) AS envelope_day,
  COUNT(DISTINCT e.id) AS envelopes,
  COALESCE(SUM(e.number_of_beneficiaries), 0) AS declared_beneficiaries,
  COALESCE(SUM(e.number_of_disbursements), 0) AS declared_disbursements,
  COALESCE(SUM(e.total_disbursement_quantity), 0) AS total_fund,
  COALESCE(SUM(CASE WHEN ec.funds_available_with_bank = 'FUNDS_AVAILABLE' THEN e.total_disbursement_quantity ELSE 0 END), 0) AS funds_available_amount,
  COALESCE(SUM(CASE WHEN ec.funds_blocked_with_bank = 'FUNDS_BLOCK_SUCCESS' THEN e.total_disbursement_quantity ELSE 0 END), 0) AS blocked_fund,
  COALESCE(SUM(ec.number_of_disbursements_shipped), 0) AS sent_to_bank,
  COALESCE(SUM(ec.number_of_disbursements_reconciled), 0) AS paid_reconciled,
  COALESCE(SUM(ec.number_of_disbursements_reversed), 0) AS reversed_failed,
  ROUND(100.0 * COALESCE(SUM(ec.number_of_disbursements_reconciled), 0) / NULLIF(SUM(e.number_of_disbursements), 0), 2) AS success_rate_pct,
  ROUND(100.0 * COALESCE(SUM(ec.number_of_disbursements_reversed), 0) / NULLIF(SUM(e.number_of_disbursements), 0), 2) AS failure_rate_pct
FROM disbursement_envelopes e
LEFT JOIN envelope_batch_status_for_cash ec ON ec.disbursement_envelope_id = e.id
GROUP BY 1, 2, 3, 4, 5
""".strip()

SQL_PROG_CYCLE_OPTIONS_PBMS = """
SELECT
  p.program_mnemonic AS programme,
  dc.id AS cycle_id,
  dc.cycle_mnemonic AS cycle_name
FROM g2p_disbursement_cycle dc
JOIN g2p_program_definition p ON p.id = dc.program_id
""".strip()

SQL_PROG_DISTINCT_ENTITLED_BGTASK = """
SELECT
  e.benefit_program_mnemonic AS programme,
  COALESCE(
    NULLIF('{{ (filter_values("cycle_name") or [""])[0] }}', ''),
    'All cycles'
  ) AS cycle_name,
  COUNT(DISTINCT CASE
    WHEN (elem->>'entitlement')::numeric > 0 THEN elem->>'beneficiary_id'
  END) AS distinct_people_entitled
FROM disbursement_envelope e
LEFT JOIN disbursement_batch db ON db.disbursement_envelope_id = e.id
LEFT JOIN LATERAL json_array_elements(db.disbursements) AS elem ON true
WHERE 1=1
  {% if filter_values('cycle_name') %}
    AND e.cycle_code_mnemonic IN {{ filter_values('cycle_name') | where_in }}
  {% endif %}
GROUP BY 1, 2
""".strip()

SQL_PROG_CYCLE_BREAKDOWN_BRIDGE = """
SELECT
  e.benefit_program_mnemonic AS programme,
  e.cycle_code_mnemonic AS cycle_name,
  COALESCE(e.measurement_unit, 'UGX') AS currency,
  e.number_of_beneficiaries AS declared_beneficiaries,
  COUNT(DISTINCT CASE WHEN d.disbursement_quantity > 0 THEN d.id END) AS people_entitled,
  e.total_disbursement_quantity AS total_fund,
  CASE
    WHEN ec.funds_blocked_with_bank = 'FUNDS_BLOCK_SUCCESS' THEN e.total_disbursement_quantity
    ELSE 0
  END AS blocked_fund
FROM disbursement_envelopes e
LEFT JOIN envelope_batch_status_for_cash ec ON ec.disbursement_envelope_id = e.id
LEFT JOIN disbursements d ON d.disbursement_envelope_id = e.id
GROUP BY e.id, 1, 2, 3, 4, 6, 7
""".strip()


app = create_app()
with app.app_context():
    from superset import db
    from superset.connectors.sqla.models import SqlaTable
    from superset.models.core import Database
    from superset.models.dashboard import Dashboard
    from superset.models.slice import Slice

    def get_db(name, port, dbname):
        d = db.session.query(Database).filter_by(database_name=name).first()
        if not d:
            d = Database(database_name=name)
            db.session.add(d)
        d.set_sqlalchemy_uri(uri(port, dbname))
        # Restrict SQL Lab exposure on PII-containing DBs; enable only for analytics convenience on non-PII if desired.
        d.expose_in_sqllab = name not in ("refugee_registry", "refugee_spar")
        db.session.commit()
        return d

    def db_reachable(database):
        from sqlalchemy import create_engine
        try:
            engine = create_engine(database.sqlalchemy_uri_decrypted)
            try:
                with engine.connect() as conn:
                    conn.exec_driver_sql("SELECT 1")
            finally:
                engine.dispose()
            return True
        except Exception as exc:
            print(f"[provision] SKIP {database.database_name}: {exc}", file=sys.stderr)
            return False

    def get_ds(database, name, sql, dttm=None):
        t = db.session.query(SqlaTable).filter_by(
            table_name=name, database_id=database.id
        ).first()
        if not t:
            t = SqlaTable(table_name=name, database=database)
            db.session.add(t)
        t.sql = sql
        t.schema = None
        if dttm:
            t.main_dttm_col = dttm
        db.session.commit()
        t.fetch_metadata()
        db.session.commit()
        return t

    def chart(name, ds, viz, extra):
        params = {"datasource": f"{ds.id}__table", "viz_type": viz}
        params.update(extra)
        pjson = json.dumps(params)
        q_metrics = [extra["metric"]] if "metric" in extra else list(extra.get("metrics", []))
        q_cols = list(extra.get("groupby", []))
        if "x_axis" in extra and extra["x_axis"] not in q_cols:
            q_cols = [extra["x_axis"]] + q_cols
        q_obj = {
            "columns": q_cols,
            "metrics": q_metrics,
            "adhoc_filters": extra.get("adhoc_filters", []),
            "row_limit": extra.get("row_limit", 100),
            "time_range": "No filter",
        }
        if "time_grain_sqla" in extra:
            q_obj["extras"] = {"time_grain_sqla": extra["time_grain_sqla"]}
        qc_json = json.dumps({
            "datasource": {"id": ds.id, "type": "table"},
            "force": False,
            "queries": [q_obj],
            "result_format": "json",
            "result_type": "full",
        })
        s = db.session.query(Slice).filter_by(slice_name=name).first()
        if not s:
            s = Slice(
                slice_name=name,
                datasource_type="table",
                datasource_id=ds.id,
                viz_type=viz,
                params=pjson,
                query_context=qc_json,
            )
            db.session.add(s)
        else:
            s.datasource_type = "table"
            s.datasource_id = ds.id
            s.viz_type = viz
            s.params = pjson
            s.query_context = qc_json
        db.session.commit()
        return s

    def SUM(col, label):
        return {"expressionType": "SQL", "sqlExpression": f"SUM({col})", "label": label}

    def AVG(col, label):
        return {"expressionType": "SQL", "sqlExpression": f"AVG({col})", "label": label}

    def bignum(metric, sub=""):
        return {
            "metric": metric,
            "adhoc_filters": [],
            "subheader": sub,
            "y_axis_format": "SMART_NUMBER",
        }

    def pie(groupby, metric):
        return {
            "groupby": [groupby],
            "metric": metric,
            "adhoc_filters": [],
            "row_limit": 100,
            "show_legend": True,
        }

    def table_agg(groupby, metrics):
        return {
            "query_mode": "aggregate",
            "groupby": groupby,
            "metrics": metrics,
            "row_limit": 100,
            "adhoc_filters": [],
            "order_desc": True,
        }

    def tsline(x, metric, groupby=None):
        return {
            "x_axis": x,
            "time_grain_sqla": "PT1H",
            "metrics": [metric],
            "groupby": groupby or [],
            "adhoc_filters": [],
            "row_limit": 1000,
            "x_axis_sort_asc": True,
        }

    def upsert_dashboard(title, slug, rows, native_filters=None):
        pos = {
            "DASHBOARD_VERSION_KEY": "v2",
            "ROOT_ID": {"type": "ROOT", "id": "ROOT_ID", "children": ["GRID_ID"]},
            "GRID_ID": {"type": "GRID", "id": "GRID_ID", "children": [], "parents": ["ROOT_ID"]},
            "HEADER_ID": {"type": "HEADER", "id": "HEADER_ID", "meta": {"text": title}},
        }
        all_slices = []
        for ri, row in enumerate(rows):
            rid = f"ROW-{ri}"
            pos["GRID_ID"]["children"].append(rid)
            pos[rid] = {
                "type": "ROW",
                "id": rid,
                "children": [],
                "parents": ["ROOT_ID", "GRID_ID"],
                "meta": {"background": "BACKGROUND_TRANSPARENT"},
            }
            for ci, item in enumerate(row):
                kind = item[0]
                if kind == "md":
                    _, md_text, w, h = item
                    mid = f"MARKDOWN-{ri}-{ci}"
                    pos[rid]["children"].append(mid)
                    pos[mid] = {
                        "type": "MARKDOWN",
                        "id": mid,
                        "children": [],
                        "parents": ["ROOT_ID", "GRID_ID", rid],
                        "meta": {"width": w, "height": h, "code": md_text},
                    }
                else:
                    slc, w, h = item
                    cid = f"CHART-{ri}-{ci}"
                    pos[rid]["children"].append(cid)
                    pos[cid] = {
                        "type": "CHART",
                        "id": cid,
                        "children": [],
                        "parents": ["ROOT_ID", "GRID_ID", rid],
                        "meta": {
                            "width": w,
                            "height": h,
                            "chartId": slc.id,
                            "uuid": str(slc.uuid),
                            "sliceName": slc.slice_name,
                        },
                    }
                    all_slices.append(slc)
        d = db.session.query(Dashboard).filter_by(slug=slug).first()
        if not d:
            d = Dashboard(dashboard_title=title, slug=slug)
            db.session.add(d)
        d.dashboard_title = title
        d.position_json = json.dumps(pos)
        d.slices = all_slices
        d.published = True
        meta = {"native_filter_configuration": native_filters or []}
        d.json_metadata = json.dumps(meta)
        db.session.commit()
        print("dashboard:", d.id, slug, "charts:", len(all_slices))
        return d

    def select_filter(fid, name, ds, col):
        return {
            "id": fid,
            "name": name,
            "filterType": "filter_select",
            "targets": [{"datasetId": ds.id, "column": {"name": col}}],
            "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
            "controlValues": {"enableEmptyFilter": False, "multiSelect": True, "sortAscending": True},
            "cascadeParentIds": [],
            "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
            "type": "NATIVE_FILTER",
        }

    def time_filter(fid, name, ds):
        return {
            "id": fid,
            "name": name,
            "filterType": "filter_time",
            "targets": [{"datasetId": ds.id}],
            "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
            "controlValues": {},
            "cascadeParentIds": [],
            "scope": {"rootPath": ["ROOT_ID"], "excluded": []},
            "type": "NATIVE_FILTER",
        }

    c = chart
    provisioned = 0
    headline_tiles = []

    # 1. Refugee Registry Overview
    reg_db = get_db("refugee_registry", REFUGEE_PORT, REFUGEE_DB)
    if db_reachable(reg_db):
        reg_sum = get_ds(reg_db, "v_registry_summary", SQL_REG_SUMMARY)
        reg_demo = get_ds(reg_db, "v_registry_demographics", SQL_REG_DEMOGRAPHICS)
        reg_needs = get_ds(reg_db, "v_registry_specific_needs", SQL_REG_NEEDS)
        reg_trend = get_ds(reg_db, "v_registry_trend", SQL_REG_TREND, dttm="reg_day")
        t_reg = c("Total Registered Refugees", reg_sum, "big_number_total", bignum(SUM("total_registered", "Registered")))
        headline_tiles.append(t_reg)
        upsert_dashboard(
            "Refugee Registry Overview",
            "refugee-registry-overview",
            [
                [("md", DISCLAIMER_MD, 12, 10)],
                [
                    (t_reg, 3, 45),
                    (c("Active Refugees", reg_sum, "big_number_total", bignum(SUM("active_registered", "Active"))), 3, 45),
                    (c("Serious Medical Needs", reg_sum, "big_number_total", bignum(SUM("serious_medical_count", "Serious Medical"))), 3, 45),
                    (c("WG Disability / Unaccompanied", reg_sum, "big_number_total", bignum(SUM("wg_disability_count", "WG Needs"))), 3, 45),
                ],
                [
                    (c("Refugees by Sex", reg_demo, "pie", pie("sex", SUM("refugee_count", "Refugees"))), 4, 50),
                    (c("Refugees by Age Band", reg_demo, "pie", pie("age_band", SUM("refugee_count", "Refugees"))), 4, 50),
                    (c("Refugees by Legal Status", reg_demo, "pie", pie("legal_status", SUM("refugee_count", "Refugees"))), 4, 50),
                ],
                [
                    (c("Country of Origin & Record Status (Flagged <5)", reg_demo, "table",
                       table_agg(["country_of_origin", "record_status", "small_cell_flag"], [SUM("refugee_count", "Refugees")])), 6, 55),
                    (c("Specific Needs & Washington Group", reg_needs, "table",
                       table_agg(["need_category", "small_cell_flag"], [SUM("refugee_count", "Refugees")])), 6, 55),
                ],
                [
                    (c("Registrations Over Time", reg_trend, "echarts_timeseries_line", tsline("reg_day", SUM("registrations", "Registrations"))), 12, 50),
                ],
            ],
            native_filters=[time_filter("NATIVE_FILTER-reg-time", "Registration Date", reg_trend)],
        )
        provisioned += 1

    # 2. PBMS: Programme and Disbursement
    pbms_db = get_db("refugee_pbms", PBMS_PORT, PBMS_DB)
    bgtask_db = get_db("refugee_pbms_bgtask", PBMS_PORT, PBMS_BGTASK_DB)
    if db_reachable(pbms_db) and db_reachable(bgtask_db):
        pbms_cyc = get_ds(pbms_db, "v_pbms_cycles_agg", SQL_PBMS_CYCLES)
        pbms_prog = get_ds(pbms_db, "v_pbms_programmes_agg", SQL_PBMS_PROGRAMMES)
        bg_ent = get_ds(bgtask_db, "v_bgtask_entitlements_agg", SQL_BGTASK_ENTITLEMENTS)
        t_enr = c("Enrolled Beneficiaries (Completed Lists)", pbms_cyc, "big_number_total", {
            **bignum(SUM("total_beneficiaries", "Enrolled")),
            "adhoc_filters": [{"expressionType": "SQL", "clause": "WHERE", "sqlExpression": "list_stage = 'enrollment' AND eligibility_status = 'complete'"}],
        })
        headline_tiles.append(t_enr)
        upsert_dashboard(
            "PBMS: Programme and Disbursement",
            "refugee-pbms-overview",
            [
                [("md", DISCLAIMER_MD, 12, 10)],
                [
                    (c("Active Programmes", pbms_prog, "big_number_total", bignum(SUM("programme_count", "Programmes"))), 4, 45),
                    (t_enr, 4, 45),
                    (c("In-Kind (COMMODITY) Cycle Beneficiaries", pbms_cyc, "big_number_total", {
                        **bignum(SUM("total_beneficiaries", "In-Kind Beneficiaries")),
                        "adhoc_filters": [{"expressionType": "SQL", "clause": "WHERE", "sqlExpression": "cycle_category = 'Disbursement (In-Kind COMMODITY)'"}],
                    }), 4, 45),
                ],
                [
                    (c("Cycles by Category & Status", pbms_cyc, "table",
                       table_agg(["programme", "cycle_category", "eligibility_status", "entitlement_status", "envelope_status", "batch_status"],
                                 [SUM("list_count", "Lists"), SUM("total_beneficiaries", "Beneficiaries")])), 12, 55),
                ],
                [
                    (c("Envelopes & Entitlements by Benefit Type (Cash vs In-Kind)", bg_ent, "table",
                       table_agg(["programme", "benefit_category", "currency_or_unit"],
                                 [SUM("envelope_count", "Envelopes"), SUM("beneficiaries", "Beneficiaries"), SUM("total_quantity", "Total Quantity")])), 12, 50),
                ],
            ],
            native_filters=[select_filter("NATIVE_FILTER-pbms-prog", "Programme", pbms_cyc, "programme")],
        )
        provisioned += 1

    # 3. G2P Bridge: Payments (Source of truth)
    bridge_db = get_db("g2p_bridge", BRIDGE_PORT, BRIDGE_DB)
    eb_db = get_db("example_bank", BRIDGE_PORT, EXAMPLE_BANK_DB)
    if db_reachable(bridge_db):
        br_funnel = get_ds(bridge_db, "v_bridge_envelope_funnel", SQL_BRIDGE_FUNNEL, dttm="envelope_hour")
        br_disb = get_ds(bridge_db, "v_bridge_disbursements_agg", SQL_BRIDGE_DISBURSEMENTS, dttm="created_hour")
        br_err = get_ds(bridge_db, "v_bridge_recon_errors_agg", SQL_BRIDGE_ERRORS)
        t_amt = c("Total Disbursed Amount (UGX)", br_disb, "big_number_total", {
            **bignum(SUM("total_amount", "Total UGX")),
            "adhoc_filters": [{"expressionType": "SQL", "clause": "WHERE", "sqlExpression": "currency = 'UGX'"}],
        })
        t_rec = c("Reconciled Disbursements", br_funnel, "big_number_total", bignum(SUM("reconciled_disbursements", "Reconciled")))
        headline_tiles.extend([t_amt, t_rec])
        bank_rows = []
        if db_reachable(eb_db):
            eb_agg = get_ds(eb_db, "v_example_bank_logs_agg", SQL_BANK_PAYMENTS)
            bank_rows = [
                (c("Example Bank Ledger Totals", eb_agg, "table",
                   table_agg(["debit_credit"], [SUM("tx_count", "Transactions"), SUM("total_amount", "Amount (UGX)")])), 6, 50),
                (c("MT940 Reconciliation Error Distribution", br_err, "table",
                   table_agg(["error_code"], [SUM("error_count", "Errors")])), 6, 50),
            ]
        else:
            bank_rows = [
                (c("MT940 Reconciliation Error Distribution", br_err, "table",
                   table_agg(["error_code"], [SUM("error_count", "Errors")])), 12, 50),
            ]
        upsert_dashboard(
            "G2P Bridge: Payments",
            "g2p-bridge-payments",
            [
                [("md", DISCLAIMER_MD, 12, 10)],
                [
                    (c("Declared Disbursements", br_funnel, "big_number_total", bignum(SUM("declared_disbursements", "Declared"))), 3, 45),
                    (c("Shipped to Bank", br_funnel, "big_number_total", bignum(SUM("shipped_disbursements", "Shipped"))), 3, 45),
                    (t_rec, 3, 45),
                    (t_amt, 3, 45),
                ],
                [
                    (c("Avg Seconds Envelope to Reconciliation", br_disb, "big_number_total", bignum(AVG("avg_sec_to_reconcile", "Avg Seconds"))), 4, 45),
                    (c("Disbursements by Payment Stage", br_disb, "pie", pie("payment_stage", SUM("disbursement_count", "Disbursements"))), 8, 45),
                ],
                [
                    (c("Envelope Funnel by Programme & Benefit Code", br_funnel, "table",
                       table_agg(["programme", "benefit_code", "currency"],
                                 [SUM("envelopes", "Envelopes"), SUM("declared_disbursements", "Declared"),
                                  SUM("funds_checked_envelopes", "Funds Checked"), SUM("funds_blocked_envelopes", "Funds Blocked"),
                                  SUM("shipped_disbursements", "Shipped"), SUM("reconciled_disbursements", "Reconciled"),
                                  SUM("reversed_disbursements", "Reversed"), SUM("declared_amount", "Declared Amount")])), 12, 55),
                ],
                [
                    (c("Disbursement Trend by Hour", br_disb, "echarts_timeseries_line",
                       tsline("created_hour", SUM("disbursement_count", "Disbursements"), ["payment_stage"])), 12, 50),
                ],
                bank_rows,
            ],
            native_filters=[
                time_filter("NATIVE_FILTER-br-time", "Envelope Time", br_funnel),
                select_filter("NATIVE_FILTER-br-prog", "Programme", br_funnel, "programme"),
                select_filter("NATIVE_FILTER-br-code", "Benefit Code", br_funnel, "benefit_code"),
            ],
        )
        provisioned += 1

    # 4. SPAR: Payment Address Registry
    spar_db = get_db("refugee_spar", SPAR_PORT, SPAR_DB)
    if db_reachable(spar_db):
        sp_agg = get_ds(spar_db, "v_spar_mappings_agg", SQL_SPAR_AGG, dttm="mapped_day")
        upsert_dashboard(
            "SPAR: Payment Address Registry",
            "spar-payment-address-registry",
            [
                [("md", DISCLAIMER_MD, 12, 10)],
                [
                    (c("Total Mapped Beneficiaries", sp_agg, "big_number_total", bignum(SUM("mapped_count", "Mapped"))), 6, 45),
                    (c("Active Mapped Beneficiaries", sp_agg, "big_number_total", {
                        **bignum(SUM("mapped_count", "Active")),
                        "adhoc_filters": [{"expressionType": "SQL", "clause": "WHERE", "sqlExpression": "active = true"}],
                    }), 6, 45),
                ],
                [
                    (c("Mappings by Bank & FA Type", sp_agg, "table",
                       table_agg(["bank_code", "fa_type", "active", "small_cell_flag"], [SUM("mapped_count", "Mapped")])), 6, 50),
                    (c("Mappings Over Time", sp_agg, "echarts_timeseries_line", tsline("mapped_day", SUM("mapped_count", "Mapped"))), 6, 50),
                ],
            ],
            native_filters=[time_filter("NATIVE_FILTER-spar-time", "Mapping Date", sp_agg)],
        )
        provisioned += 1

    # 5. Per-Programme Dashboards (generated dynamically from pbmsdb)
    programme_links = []
    if db_reachable(pbms_db) and db_reachable(bgtask_db):
        import re
        from sqlalchemy import create_engine

        prog_reg_ds = get_ds(pbms_db, "v_prog_registrants_pbms", SQL_PROG_REGISTRANTS_PBMS)
        prog_cyc_ds = get_ds(pbms_db, "v_prog_disb_cycles_pbms", SQL_PROG_DISB_CYCLES_PBMS)
        prog_cycle_opts_ds = get_ds(pbms_db, "v_prog_cycle_options_pbms", SQL_PROG_CYCLE_OPTIONS_PBMS)
        prog_ent_ds = get_ds(bgtask_db, "v_prog_entitled_bgtask", SQL_PROG_ENTITLED_BGTASK)
        prog_dist_ds = get_ds(bgtask_db, "v_prog_distinct_entitled_bgtask", SQL_PROG_DISTINCT_ENTITLED_BGTASK)
        prog_bands_ds = get_ds(bgtask_db, "v_prog_bands_bgtask", SQL_PROG_BANDS_BGTASK)
        if db_reachable(bridge_db):
            prog_funnel_ds = get_ds(bridge_db, "v_prog_cash_funnel_bridge", SQL_PROG_CASH_FUNNEL, dttm="envelope_day")
            prog_breakdown_ds = get_ds(bridge_db, "v_prog_cycle_breakdown_bridge", SQL_PROG_CYCLE_BREAKDOWN_BRIDGE)
        else:
            prog_funnel_ds = None
            prog_breakdown_ds = None

        eng = create_engine(pbms_db.sqlalchemy_uri_decrypted)
        try:
            with eng.connect() as conn:
                prog_rows = conn.exec_driver_sql(
                    """
                    SELECT p.id, p.program_mnemonic, COALESCE(p.description, ''), p.program_status,
                           COALESCE(MAX(pbc.benefit_type), 'CASH_DIGITAL') AS benefit_type,
                           COALESCE(MAX(pbc.measurement_unit), 'UGX') AS measurement_unit
                    FROM g2p_program_definition p
                    LEFT JOIN g2p_program_benefit_codes pbc ON pbc.program_id = p.id
                    GROUP BY p.id, p.program_mnemonic, p.description, p.program_status
                    ORDER BY p.id
                    """
                ).fetchall()
        finally:
            eng.dispose()

        active_prog_slugs = set()
        for _pid, prog_name, _desc, prog_status, benefit_type, unit in prog_rows:
            slug = "programme-" + re.sub(r"[^a-z0-9]+", "-", prog_name.lower()).strip("-")
            active_prog_slugs.add(slug)
            is_inkind = (benefit_type or "").upper() == "COMMODITY"
            safe_prog = prog_name.replace("'", "''")
            prog_filter = [{"expressionType": "SQL", "clause": "WHERE", "sqlExpression": f"programme = '{safe_prog}'"}]

            def pc(title, ds, viz, extra):
                ex = dict(extra)
                ex["adhoc_filters"] = list(ex.get("adhoc_filters", [])) + prog_filter
                return c(f"{prog_name}: {title}", ds, viz, ex)

            header_note = (
                f"**Programme:** {prog_name} (`{prog_status}`) | "
                f"**Type:** {'In-kind programme (COMMODITY)' if is_inkind else f'Cash ({unit})'} | "
                "**Filter:** Use *Disbursement Cycle* (default = All cycles)\n\n"
                + DISCLAIMER_MD
            )

            # Headline tiles: Distinct people entitled, Entitlements (person x cycle), Total fund, Blocked fund
            tile_distinct = pc(
                "Distinct people entitled",
                prog_dist_ds,
                "big_number_total",
                bignum(SUM("distinct_people_entitled", "Distinct People"), "Distinct beneficiaries (>0)"),
            )
            tile_entitled = pc(
                "Entitlements (person x cycle)",
                prog_ent_ds,
                "big_number_total",
                bignum(SUM("people_entitled", "Entitlements (person x cycle)"), "Sum across selected cycles"),
            )
            tile_total_fund = pc(
                f"Total Fund ({unit})",
                prog_ent_ds,
                "big_number_total",
                bignum(SUM("total_entitlement_amount", f"Total ({unit})")),
            )

            if is_inkind or prog_funnel_ds is None:
                headline_row = [(tile_distinct, 4, 40), (tile_entitled, 4, 40), (tile_total_fund, 4, 40)]
            else:
                tile_blocked = pc(
                    f"Blocked Fund ({unit})",
                    prog_funnel_ds,
                    "big_number_total",
                    bignum(SUM("blocked_fund", f"Blocked ({unit})"), "Equals declared total when FUNDS_BLOCK_SUCCESS"),
                )
                headline_row = [(tile_distinct, 3, 40), (tile_entitled, 3, 40), (tile_total_fund, 3, 40), (tile_blocked, 3, 40)]

            ch_enrol = pc(
                "Eligible / Enrolled per Enrolment Cycle",
                prog_reg_ds,
                "table",
                table_agg(["cycle_name", "eligibility_status"], [SUM("eligible_enrolled_count", "Enrolled")]),
            )
            ch_ent_cycle = pc(
                "People Entitled per Disbursement Cycle",
                prog_ent_ds,
                "table",
                table_agg(
                    ["cycle_name", "currency_or_unit"],
                    [SUM("declared_beneficiaries", "Declared"), SUM("people_entitled", "Entitled (>0)"), SUM("total_entitlement_amount", "Total Entitlement")],
                ),
            )

            if not is_inkind and prog_breakdown_ds is not None:
                ch_all_cycles = pc(
                    "All Cycles Breakdown (Entitled, Total & Blocked Fund)",
                    prog_breakdown_ds,
                    "table",
                    table_agg(
                        ["cycle_name", "currency"],
                        [
                            SUM("declared_beneficiaries", "Declared"),
                            SUM("people_entitled", "People Entitled"),
                            SUM("total_fund", "Total Fund"),
                            SUM("blocked_fund", "Blocked Fund"),
                        ],
                    ),
                )
            else:
                ch_all_cycles = ch_ent_cycle

            dash_rows = [
                [("md", header_note, 12, 14)],
                headline_row,
                [(ch_enrol, 6, 48), (ch_all_cycles, 6, 48)],
                [
                    (
                        pc(
                            "Entitlement by Benefit Type & Unit",
                            prog_ent_ds,
                            "table",
                            table_agg(["benefit_type", "currency_or_unit"], [SUM("declared_beneficiaries", "Declared"), SUM("people_entitled", "Entitled (>0)"), SUM("total_entitlement_amount", "Total Quantity")]),
                        ),
                        6,
                        48,
                    ),
                    (
                        pc(
                            "Per-Person Entitlement Distribution Bands",
                            prog_bands_ds,
                            "table",
                            table_agg(["entitlement_band", "currency_or_unit", "small_cell_flag"], [SUM("beneficiary_count", "Beneficiaries"), SUM("band_total_amount", "Total")]),
                        ),
                        6,
                        48,
                    ),
                ],
                [
                    (
                        pc(
                            "Disbursement Cycle Statuses",
                            prog_cyc_ds,
                            "table",
                            table_agg(
                                ["cycle_name", "stage", "approval_status", "entitlement_status", "envelope_status", "batch_status"],
                                [SUM("cycle_beneficiaries", "Beneficiaries")],
                            ),
                        ),
                        12,
                        48,
                    ),
                ],
            ]

            if not is_inkind and prog_funnel_ds is not None:
                dash_rows.append([
                    (
                        pc(
                            "Cash Envelope & Payment Funnel",
                            prog_funnel_ds,
                            "table",
                            table_agg(
                                ["benefit_code", "currency"],
                                [
                                    SUM("declared_beneficiaries", "Declared"),
                                    SUM("total_fund", "Total Fund"),
                                    SUM("funds_available_amount", "Funds Available"),
                                    SUM("blocked_fund", "Blocked Fund"),
                                    SUM("sent_to_bank", "Sent to Bank"),
                                    SUM("paid_reconciled", "Paid / Reconciled"),
                                    SUM("reversed_failed", "Reversed / Failed"),
                                    AVG("success_rate_pct", "Success %"),
                                    AVG("failure_rate_pct", "Failure %"),
                                ],
                            ),
                        ),
                        12,
                        50,
                    ),
                ])
                dash_rows.append([
                    (
                        pc(
                            "Daily Envelope & Payment Trend",
                            prog_funnel_ds,
                            "echarts_timeseries_line",
                            {**tsline("envelope_day", SUM("total_fund", f"Total Fund ({unit})")), "time_grain_sqla": "P1D"},
                        ),
                        12,
                        48,
                    ),
                ])

            prog_nf_id = f"NATIVE_FILTER-{slug}-prog"
            prog_nf = select_filter(prog_nf_id, "Programme", prog_cycle_opts_ds, "programme")
            prog_nf["defaultDataMask"] = {
                "extraFormData": {"filters": [{"col": "programme", "op": "IN", "val": [prog_name]}]},
                "filterState": {"value": [prog_name]},
                "ownState": {},
            }

            cycle_targets = [
                {"datasetId": prog_dist_ds.id, "column": {"name": "cycle_name"}},
                {"datasetId": prog_ent_ds.id, "column": {"name": "cycle_name"}},
                {"datasetId": prog_bands_ds.id, "column": {"name": "cycle_name"}},
                {"datasetId": prog_cyc_ds.id, "column": {"name": "cycle_name"}},
            ]
            if prog_funnel_ds is not None:
                cycle_targets.append({"datasetId": prog_funnel_ds.id, "column": {"name": "cycle_name"}})

            cycle_nf_id = f"NATIVE_FILTER-{slug}-cycle"
            cycle_nf = {
                "id": cycle_nf_id,
                "name": "Disbursement Cycle",
                "filterType": "filter_select",
                "targets": cycle_targets,
                "defaultDataMask": {"extraFormData": {}, "filterState": {}, "ownState": {}},
                "controlValues": {
                    "enableEmptyFilter": False,
                    "multiSelect": False,
                    "defaultToFirstItem": False,
                    "searchAllOptions": True,
                    "sortAscending": True,
                },
                "cascadeParentIds": [prog_nf_id],
                "scope": {
                    "rootPath": ["ROOT_ID"],
                    "excluded": [ch_enrol.id, ch_all_cycles.id],
                },
                "type": "NATIVE_FILTER",
            }

            upsert_dashboard(f"Programme: {prog_name}", slug, dash_rows, native_filters=[prog_nf, cycle_nf])
            programme_links.append((prog_name, slug))
            provisioned += 1

        # Mark dashboards for deleted programmes unpublished (never delete silently)
        for existing in db.session.query(Dashboard).filter(Dashboard.slug.like("programme-%")).all():
            if existing.slug not in active_prog_slugs and existing.published:
                existing.published = False
                db.session.commit()
                print("unpublished deleted programme dashboard:", existing.slug)

    # 6. Landing Dashboard: Refugee Project: Overview
    prog_nav = "".join(
        f"- [Programme: {pname}](/superset/dashboard/{pslug}/)\n"
        for pname, pslug in programme_links
    )
    nav_md = (
        "### Refugee Project Dashboards\n\n"
        "- [Refugee Registry Overview](/superset/dashboard/refugee-registry-overview/)\n"
        "- [PBMS: Programme and Disbursement](/superset/dashboard/refugee-pbms-overview/)\n"
        "- [G2P Bridge: Payments](/superset/dashboard/g2p-bridge-payments/)\n"
        "- [SPAR: Payment Address Registry](/superset/dashboard/spar-payment-address-registry/)\n"
        + ("\n#### Programme Dashboards\n\n" + prog_nav if prog_nav else "")
    )
    landing_row = [(slc, 3, 45) for slc in headline_tiles[:4]]
    upsert_dashboard(
        "Refugee Project: Overview",
        "refugee-project-overview",
        [
            [("md", DISCLAIMER_MD, 12, 10)],
            landing_row if landing_row else [("md", "Run `provision-dashboards.sh` after granting `superset_ro`.", 12, 20)],
            [("md", nav_md, 12, 35)],
        ],
    )

    print(f"OK PROVISIONED_STACKS={provisioned}")
