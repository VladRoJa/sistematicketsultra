-- MR-01: assess whether new-member detail can anchor cohorts.
-- psql -X -v ON_ERROR_STOP=1 -v cutoff=YYYY-MM-DD -f this_file.sql
-- Aggregate only. No member identifiers or personal data in output.
BEGIN TRANSACTION READ ONLY;
SET LOCAL statement_timeout = '90s';
SET LOCAL TIME ZONE 'America/Tijuana';

-- Coverage includes incomplete months and ambiguous canonical dates.
SELECT date_trunc('month',business_date)::date AS month,
       count(*) AS canonical_snapshots,
       count(*) FILTER (WHERE date_from=date_trunc('month',business_date)::date
         AND date_to=business_date
         AND business_date=(date_trunc('month',business_date)+interval '1 month - 1 day')::date)
         AS exact_month_end_snapshots,
       max(business_date) AS latest_business_date,
       sum(row_count_rejected) AS rejected_across_snapshots
FROM ventas_nuevos_socios_detalle_snapshots
WHERE report_type_key='ventas_nuevos_socios_detalle'
  AND snapshot_kind='month_to_date' AND is_canonical
  AND business_date <= :'cutoff'::date
GROUP BY 1 ORDER BY 1;

-- Only one unambiguous, complete month-end canonical snapshot per month.
-- Overlap with current active/expired IDs is diagnostic, not retention.
WITH month_end AS (
    SELECT s.*,count(*) OVER (PARTITION BY business_date) AS candidate_count
    FROM ventas_nuevos_socios_detalle_snapshots s
    WHERE report_type_key='ventas_nuevos_socios_detalle'
      AND snapshot_kind='month_to_date' AND is_canonical
      AND business_date <= :'cutoff'::date
      AND business_date=(date_trunc('month',business_date)+interval '1 month - 1 day')::date
), selected AS (
    SELECT * FROM month_end WHERE candidate_count=1
      AND date_from=date_trunc('month',business_date)::date AND date_to=business_date
), active_cut AS (
    SELECT id FROM socios_activos_snapshots
    WHERE report_type_key='socios_activos' AND snapshot_kind='daily'
      AND is_canonical AND cutoff_date=:'cutoff'::date
), active_ids AS (
    SELECT r.id_socio,min(r.fecha_ingreso_local::date) AS entry_date
    FROM socios_activos_snapshot_rows r
    JOIN active_cut s ON s.id=r.snapshot_id
    WHERE (SELECT count(*) FROM active_cut)=1
    GROUP BY r.id_socio HAVING count(*)=1
), expired_ids AS (
    -- Current mutable cartera: diagnostic only, not historical as-of truth.
    SELECT DISTINCT id_socio FROM socios_vencidos_cartera
    WHERE id_socio IS NOT NULL AND btrim(id_socio)<>''
      AND fecha_vencimiento_date<=:'cutoff'::date
      AND (last_seen_at AT TIME ZONE 'America/Tijuana')::date<=:'cutoff'::date
)
SELECT s.business_date,s.id AS snapshot_id,s.captured_at,u.file_hash_sha256,
       s.row_count_valid,s.row_count_rejected,count(r.id) AS stored_rows,
       count(DISTINCT r.id_socio) AS unique_ids,
       count(r.id) FILTER (WHERE r.sucursal_id IS NULL) AS unresolved_branch,
       count(r.id) FILTER (WHERE r.fecha_creacion_at::date BETWEEN s.date_from AND s.date_to) AS creation_in_month,
       count(r.id) FILTER (WHERE r.fecha_pago_at::date BETWEEN s.date_from AND s.date_to) AS payment_in_month,
       count(r.id) FILTER (WHERE r.fecha_renovacion_at::date > r.fecha_pago_at::date) AS renewal_after_payment,
       count(r.id) FILTER (WHERE r.fecha_renovacion_at::date < r.fecha_pago_at::date) AS renewal_before_payment,
       count(r.id) FILTER (WHERE r.fecha_firma_contrato_at IS NULL) AS missing_signature,
       count(DISTINCT r.id_socio) FILTER (WHERE a.id_socio IS NOT NULL) AS matches_active_exact_id,
       count(DISTINCT r.id_socio) FILTER (WHERE a.entry_date=r.fecha_creacion_at::date) AS active_entry_equals_creation,
       count(DISTINCT r.id_socio) FILTER (WHERE a.entry_date=r.fecha_pago_at::date) AS active_entry_equals_payment,
       count(DISTINCT r.id_socio) FILTER (WHERE e.id_socio IS NOT NULL) AS matches_expired_exact_id
FROM selected s
JOIN warehouse_uploads u ON u.id=s.warehouse_upload_id
LEFT JOIN ventas_nuevos_socios_detalle_snapshot_rows r ON r.snapshot_id=s.id
LEFT JOIN active_ids a ON a.id_socio=r.id_socio
LEFT JOIN expired_ids e ON e.id_socio=r.id_socio
GROUP BY s.business_date,s.id,s.captured_at,u.file_hash_sha256,s.row_count_valid,s.row_count_rejected
ORDER BY s.business_date;

-- Repeated exact IDs in different signup months: do not assume reactivation.
WITH candidates AS (
    SELECT id,business_date,date_from,date_to,
           count(*) OVER (PARTITION BY business_date) AS candidate_count
    FROM ventas_nuevos_socios_detalle_snapshots
    WHERE report_type_key='ventas_nuevos_socios_detalle'
      AND snapshot_kind='month_to_date' AND is_canonical
      AND business_date<=:'cutoff'::date
      AND business_date=(date_trunc('month',business_date)+interval '1 month - 1 day')::date
), members AS (
    SELECT r.id_socio,count(DISTINCT s.business_date) AS signup_months
    FROM candidates s
    JOIN ventas_nuevos_socios_detalle_snapshot_rows r ON r.snapshot_id=s.id
    WHERE s.candidate_count=1
      AND s.date_from=date_trunc('month',s.business_date)::date AND s.date_to=s.business_date
    GROUP BY r.id_socio
)
SELECT count(*) AS unique_ids_across_months,
       count(*) FILTER (WHERE signup_months>1) AS ids_in_multiple_months
FROM members;
ROLLBACK;
