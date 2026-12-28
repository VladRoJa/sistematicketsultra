-- MR-01: read-only source inventory, not retention calculation.
-- psql -X -v ON_ERROR_STOP=1 -v cutoff=YYYY-MM-DD -f this_file.sql
-- Requires authorized database operator and explicit environment approval.
-- No names, PINs, member IDs or contact data are returned.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '90s';
SET LOCAL TIME ZONE 'America/Tijuana';

-- Exact canonical daily snapshots: presence is not proof of completeness.
WITH dates AS (
    SELECT generate_series(
        (SELECT min(cutoff_date) FROM socios_activos_snapshots
         WHERE report_type_key='socios_activos' AND snapshot_kind='daily'
           AND is_canonical AND cutoff_date <= :'cutoff'::date),
        :'cutoff'::date, interval '1 day'
    )::date AS business_day
), counts AS (
    SELECT cutoff_date, count(*) AS snapshots,
           sum(row_count_rejected) AS rejected
    FROM socios_activos_snapshots
    WHERE report_type_key='socios_activos' AND snapshot_kind='daily'
      AND is_canonical AND cutoff_date <= :'cutoff'::date
    GROUP BY cutoff_date
)
SELECT date_trunc('month',d.business_day)::date AS month,
       count(*) AS days_in_observed_range,
       count(*) FILTER (WHERE c.snapshots=1) AS days_one_canonical,
       count(*) FILTER (WHERE c.snapshots IS NULL) AS missing_days,
       count(*) FILTER (WHERE c.snapshots>1) AS ambiguous_days,
       sum(c.rejected) AS rejected_rows
FROM dates d LEFT JOIN counts c ON c.cutoff_date=d.business_day
GROUP BY 1 ORDER BY 1;

-- Exact requested cutoff: separate each snapshot; no fallback to newer date.
SELECT s.id AS snapshot_id, s.cutoff_date, s.captured_at,
       u.file_hash_sha256, s.row_count_valid, s.row_count_rejected,
       r.sucursal_raw, count(r.id) AS rows,
       count(DISTINCT r.id_socio) AS distinct_member_ids,
       count(r.id) FILTER (WHERE r.aplica_kpi) AS kpi_rows,
       count(r.id) FILTER (WHERE r.fecha_ingreso_local IS NULL) AS missing_entry,
       count(r.id) FILTER (WHERE r.fecha_ingreso_local::date > s.cutoff_date) AS entry_after_cutoff,
       count(r.id) FILTER (WHERE r.fecha_vencimiento_date < s.cutoff_date) AS expiration_before_cutoff
FROM socios_activos_snapshots s
JOIN warehouse_uploads u ON u.id=s.warehouse_upload_id
LEFT JOIN socios_activos_snapshot_rows r ON r.snapshot_id=s.id
WHERE s.report_type_key='socios_activos' AND s.snapshot_kind='daily'
  AND s.is_canonical AND s.cutoff_date=:'cutoff'::date
GROUP BY s.id,u.file_hash_sha256,r.sucursal_raw ORDER BY s.id,r.sucursal_raw;

-- Identity ambiguity across branches within each selected snapshot.
WITH grouped AS (
    SELECT r.snapshot_id,r.id_socio,count(*) AS rows,
           count(DISTINCT r.sucursal_raw) AS raw_branches
    FROM socios_activos_snapshot_rows r
    JOIN socios_activos_snapshots s ON s.id=r.snapshot_id
    WHERE s.report_type_key='socios_activos' AND s.snapshot_kind='daily'
      AND s.is_canonical AND s.cutoff_date=:'cutoff'::date
    GROUP BY r.snapshot_id,r.id_socio
)
SELECT snapshot_id,count(*) FILTER(WHERE rows>1) AS repeated_ids,
       count(*) FILTER(WHERE raw_branches>1) AS ids_multiple_raw_branches
FROM grouped GROUP BY snapshot_id ORDER BY snapshot_id;

-- Vencidos has no is_canonical on its snapshot model. List batches as
-- evidence candidates, never sum overlapping batches as unique events.
SELECT date_trunc('month',date_to)::date AS end_month, row_storage_mode,
       count(*) AS batches,min(date_from) AS earliest_range_start,
       max(date_to) AS latest_range_end,sum(row_count_valid) AS reported_rows,
       sum(row_count_rejected) AS rejected_rows
FROM socios_vencidos_snapshots
WHERE report_type_key='socios_vencidos' AND date_to <= :'cutoff'::date
GROUP BY 1,2 ORDER BY 1,2;

-- Current mutable cartera profile only: not a historical as-of identity source.
SELECT date_trunc('month',fecha_vencimiento_date)::date AS expiration_month,
       count(*) AS expiration_records,
       count(*) FILTER (WHERE id_socio IS NULL OR btrim(id_socio)='') AS missing_member_id,
       count(*) FILTER (WHERE (last_seen_at AT TIME ZONE 'America/Tijuana')::date > :'cutoff'::date)
           AS last_observed_after_cutoff
FROM socios_vencidos_cartera
WHERE fecha_vencimiento_date <= :'cutoff'::date
GROUP BY 1 ORDER BY 1;

-- Venta Total: inventory canonical snapshots and their uploaded ranges.
-- business_date is not proof of the transaction range or a payment episode.
SELECT date_trunc('month',s.business_date)::date AS business_month,
       s.snapshot_kind,u.period_type,count(*) AS snapshots,
       min(u.date_from) AS earliest_upload_start,max(u.date_to) AS latest_upload_end,
       sum(s.row_count_valid) AS reported_rows,
       sum(s.row_count_rejected) AS rejected_rows
FROM venta_total_snapshots s
JOIN warehouse_uploads u ON u.id=s.warehouse_upload_id
WHERE s.report_type_key='venta_total' AND s.is_canonical
  AND s.business_date <= :'cutoff'::date
GROUP BY 1,2,3 ORDER BY 1,2,3;

ROLLBACK;
