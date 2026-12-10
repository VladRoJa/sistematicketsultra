from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import bindparam, text

from app.extensions import db


EXCLUDED_BRANCHES = {"CORPORATIVO", "GIMNASIO PRUEBA", "LA_VIGA"}


def aggregate_venta_total_snapshot(snapshot_id: int, *, commit: bool = True) -> dict[str, Any]:
    """
    Rebuilds the daily branch aggregation for one canonical venta_total snapshot.
    """
    snapshot = db.session.execute(
        text(
            """
            SELECT
                id,
                business_date,
                date_trunc('month', business_date)::date AS business_month
            FROM venta_total_snapshots
            WHERE id = :snapshot_id
              AND report_type_key = 'venta_total'
              AND snapshot_kind = 'daily'
              AND is_canonical = true
            FOR UPDATE
            """
        ),
        {"snapshot_id": snapshot_id},
    ).mappings().first()

    if not snapshot:
        return {
            "status": "skipped",
            "snapshot_id": snapshot_id,
            "reason": "snapshot_not_found_or_not_canonical_venta_total_daily",
            "rows_deleted": 0,
            "rows_inserted": 0,
        }

    deleted = db.session.execute(
        text(
            """
            DELETE FROM track_venta_total_daily_branch_agg
            WHERE snapshot_id = :snapshot_id
            """
        ),
        {"snapshot_id": snapshot_id},
    ).rowcount or 0

    insert_result = db.session.execute(
        text(
            """
            INSERT INTO track_venta_total_daily_branch_agg (
                snapshot_id,
                business_month,
                sale_date,
                day_of_month,
                sucursal_canon,
                total,
                row_count,
                created_at,
                updated_at
            )
            SELECT
                s.id AS snapshot_id,
                date_trunc('month', s.business_date)::date AS business_month,
                to_date(r.fecha, 'DD-MM-YY')::date AS sale_date,
                EXTRACT(DAY FROM to_date(r.fecha, 'DD-MM-YY'))::int AS day_of_month,
                upper(trim(a.sucursal_canon)) AS sucursal_canon,
                round(sum(r.total)::numeric, 2) AS total,
                count(*)::int AS row_count,
                now() AS created_at,
                now() AS updated_at
            FROM venta_total_snapshots s
            JOIN venta_total_snapshot_rows r
              ON r.snapshot_id = s.id
            JOIN track_branch_aliases a
              ON a.source_family = 'gasca_family'
             AND a.is_active = true
             AND upper(trim(a.raw_branch_name)) = upper(trim(r.sucursal))
            WHERE s.id = :snapshot_id
              AND s.report_type_key = 'venta_total'
              AND s.snapshot_kind = 'daily'
              AND s.is_canonical = true
              AND r.fecha ~ '^[0-9]{2}-[0-9]{2}-[0-9]{2}$'
              AND to_date(r.fecha, 'DD-MM-YY') >= date_trunc('month', s.business_date)::date
              AND to_date(r.fecha, 'DD-MM-YY') < (date_trunc('month', s.business_date)::date + interval '1 month')
              AND upper(trim(r.estatus)) IN ('ACTIVO', 'FACTURADO')
              AND upper(trim(r.sucursal)) NOT IN :excluded_branches
              AND upper(trim(a.sucursal_canon)) NOT IN :excluded_branches
            GROUP BY
                s.id,
                date_trunc('month', s.business_date)::date,
                to_date(r.fecha, 'DD-MM-YY')::date,
                EXTRACT(DAY FROM to_date(r.fecha, 'DD-MM-YY'))::int,
                upper(trim(a.sucursal_canon))
            """
        ).bindparams(bindparam("excluded_branches", expanding=True)),
        {
            "snapshot_id": snapshot_id,
            "excluded_branches": tuple(EXCLUDED_BRANCHES),
        },
    )

    inserted = insert_result.rowcount or 0

    if commit:
        db.session.commit()

    return {
        "status": "ok",
        "snapshot_id": snapshot_id,
        "business_month": snapshot["business_month"].isoformat(),
        "business_date": snapshot["business_date"].isoformat(),
        "rows_deleted": deleted,
        "rows_inserted": inserted,
    }


def backfill_venta_total_daily_branch_agg(
    *,
    start_month: date | None = None,
    end_month_exclusive: date | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Backfills aggregation for canonical venta_total daily snapshots.

    start_month and end_month_exclusive compare against date_trunc('month', business_date).
    Commits per snapshot to avoid one huge transaction.
    """
    params: dict[str, Any] = {}

    filters = [
        "report_type_key = 'venta_total'",
        "snapshot_kind = 'daily'",
        "is_canonical = true",
    ]

    if start_month:
        filters.append("date_trunc('month', business_date)::date >= :start_month")
        params["start_month"] = start_month

    if end_month_exclusive:
        filters.append("date_trunc('month', business_date)::date < :end_month_exclusive")
        params["end_month_exclusive"] = end_month_exclusive

    limit_sql = ""

    if limit is not None:
        limit_sql = "LIMIT :limit"
        params["limit"] = int(limit)

    snapshots = db.session.execute(
        text(
            f"""
            SELECT
                id,
                business_date,
                date_trunc('month', business_date)::date AS business_month
            FROM venta_total_snapshots
            WHERE {' AND '.join(filters)}
            ORDER BY business_date, id
            {limit_sql}
            """
        ),
        params,
    ).mappings().all()

    results: list[dict[str, Any]] = []
    total_inserted = 0
    total_deleted = 0

    for snapshot in snapshots:
        result = aggregate_venta_total_snapshot(int(snapshot["id"]), commit=True)
        results.append(result)
        total_inserted += int(result.get("rows_inserted") or 0)
        total_deleted += int(result.get("rows_deleted") or 0)

    return {
        "status": "ok",
        "snapshots_processed": len(results),
        "rows_deleted": total_deleted,
        "rows_inserted": total_inserted,
        "results": results,
    }



def aggregate_missing_venta_total_snapshots(
    *,
    start_month: date | None = None,
    end_month_exclusive: date | None = None,
    max_business_date: date | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """
    Aggregates canonical venta_total daily snapshots that do not have derived rows yet.

    max_business_date is useful for official forecast flows where the current
    in-progress day should not be included until it becomes a closed day.
    """
    params: dict[str, Any] = {}

    filters = [
        "s.report_type_key = 'venta_total'",
        "s.snapshot_kind = 'daily'",
        "s.is_canonical = true",
        "a.snapshot_id IS NULL",
    ]

    if start_month:
        filters.append("date_trunc('month', s.business_date)::date >= :start_month")
        params["start_month"] = start_month

    if end_month_exclusive:
        filters.append("date_trunc('month', s.business_date)::date < :end_month_exclusive")
        params["end_month_exclusive"] = end_month_exclusive

    if max_business_date:
        filters.append("s.business_date <= :max_business_date")
        params["max_business_date"] = max_business_date

    limit_sql = ""

    if limit is not None:
        limit_sql = "LIMIT :limit"
        params["limit"] = int(limit)

    snapshots = db.session.execute(
        text(
            f"""
            SELECT
                s.id,
                s.business_date,
                date_trunc('month', s.business_date)::date AS business_month
            FROM venta_total_snapshots s
            LEFT JOIN (
                SELECT DISTINCT snapshot_id
                FROM track_venta_total_daily_branch_agg
            ) a
              ON a.snapshot_id = s.id
            WHERE {' AND '.join(filters)}
            ORDER BY s.business_date, s.id
            {limit_sql}
            """
        ),
        params,
    ).mappings().all()

    results: list[dict[str, Any]] = []
    total_inserted = 0
    total_deleted = 0

    for snapshot in snapshots:
        result = aggregate_venta_total_snapshot(int(snapshot["id"]), commit=True)
        results.append(result)
        total_inserted += int(result.get("rows_inserted") or 0)
        total_deleted += int(result.get("rows_deleted") or 0)

    return {
        "status": "ok",
        "snapshots_processed": len(results),
        "rows_deleted": total_deleted,
        "rows_inserted": total_inserted,
        "max_business_date": max_business_date.isoformat() if max_business_date else None,
        "results": results,
    }

def _aggregate_validated_missing_month_close(snapshot_id: int) -> dict[str, Any]:
    """Prepare derived rows without committing; caller owns the transaction.

    Caller must lock and validate canonical month-end identity and absence of
    aggregates before calling. A failed result requires caller rollback.
    """
    # Fail closed if a sale-bearing raw branch has no unique active
    # alias. Do not silently publish a partially mapped closure.
    coverage = db.session.execute(text("""
        WITH raw_branches AS (
            SELECT upper(trim(r.sucursal)) AS raw_name, count(*) AS row_count
            FROM venta_total_snapshot_rows r
            JOIN venta_total_snapshots s ON s.id = r.snapshot_id
            WHERE r.snapshot_id = :id
              AND r.fecha ~ '^[0-9]{2}-[0-9]{2}-[0-9]{2}$'
              AND to_date(r.fecha, 'DD-MM-YY') >= date_trunc('month', s.business_date)::date
              AND to_date(r.fecha, 'DD-MM-YY') <= s.business_date
              AND upper(trim(r.estatus)) IN ('ACTIVO', 'FACTURADO')
              AND upper(trim(r.sucursal)) NOT IN :excluded
            GROUP BY 1
        ), mapped AS (
            SELECT raw.raw_name, raw.row_count,
                   count(a.raw_branch_name) AS alias_count,
                   count(a.raw_branch_name) FILTER (
                       WHERE upper(trim(a.sucursal_canon)) NOT IN :excluded
                   ) AS included_count
            FROM raw_branches raw
            LEFT JOIN track_branch_aliases a
              ON a.source_family = 'gasca_family'
             AND a.is_active = true
             AND upper(trim(a.raw_branch_name)) = raw.raw_name
            GROUP BY raw.raw_name, raw.row_count
        )
        SELECT count(*) FILTER (WHERE alias_count <> 1) AS invalid_aliases,
               coalesce(sum(row_count) FILTER (WHERE included_count = 1), 0) AS expected_rows
        FROM mapped
    """).bindparams(bindparam("excluded", expanding=True)), {
        "id": snapshot_id, "excluded": tuple(EXCLUDED_BRANCHES),
    }).mappings().one()
    if coverage["invalid_aliases"] or not coverage["expected_rows"]:
        return {"snapshot_id": snapshot_id, "status": "failed_validation",
                "reason": "invalid_source_alias_coverage"}

    result = aggregate_venta_total_snapshot(snapshot_id, commit=False)
    aggregated_rows = db.session.execute(text("""
        SELECT coalesce(sum(row_count), 0)
        FROM track_venta_total_daily_branch_agg WHERE snapshot_id = :id
    """), {"id": snapshot_id}).scalar()
    if (result["status"] != "ok" or result["rows_deleted"] != 0
            or result["rows_inserted"] <= 0
            or aggregated_rows != coverage["expected_rows"]):
        return {"snapshot_id": snapshot_id, "status": "failed_validation",
                "reason": "aggregate_row_reconciliation_failed"}
    return result


def ensure_venta_total_month_close_aggregate(snapshot_id: int) -> dict[str, Any]:
    """Materialize a canonical monthly closure in its publication transaction.

    Existing aggregates are immutable here. The source repository has already
    flushed the new canonical state and source rows; no internal commit.
    """
    snapshot = db.session.execute(text("""
        SELECT id FROM venta_total_snapshots
        WHERE id = :id
          AND report_type_key = 'venta_total'
          AND snapshot_kind = 'daily'
          AND is_canonical = true
          AND business_date = (
              date_trunc('month', business_date) + interval '1 month - 1 day'
          )::date
        FOR UPDATE
    """), {"id": snapshot_id}).scalar()
    if not snapshot:
        return {"snapshot_id": snapshot_id, "status": "skipped",
                "reason": "not_canonical_month_close"}

    present = db.session.execute(text("""
        SELECT 1 FROM track_venta_total_daily_branch_agg
        WHERE snapshot_id = :id LIMIT 1
    """), {"id": snapshot_id}).scalar()
    if present:
        return {"snapshot_id": snapshot_id, "status": "already_aggregated"}

    return _aggregate_validated_missing_month_close(snapshot_id)


def aggregate_missing_venta_total_month_closes(
    *, before_date: date, limit: int = 1, dry_run: bool = True,
) -> dict[str, Any]:
    """Recover only the latest canonical month-end reports, never open days.

    Each closure commits independently. Existing derived rows are preserved.
    Dry-run is the default; the scheduler explicitly opts into writes.
    """
    if not 1 <= limit <= 12:
        raise ValueError("limit must be between 1 and 12")

    candidates = db.session.execute(
        text("""
            WITH ranked AS (
                SELECT id, business_date,
                       row_number() OVER (
                           PARTITION BY business_date
                           ORDER BY captured_at DESC, id DESC
                       ) AS rank
                FROM venta_total_snapshots
                WHERE report_type_key = 'venta_total'
                  AND snapshot_kind = 'daily'
                  AND is_canonical = true
                  AND business_date < :before_date
                  AND business_date = (
                      date_trunc('month', business_date)
                      + interval '1 month - 1 day'
                  )::date
            )
            SELECT id, business_date
            FROM ranked
            WHERE rank = 1
              AND NOT EXISTS (
                  SELECT 1 FROM track_venta_total_daily_branch_agg a
                  WHERE a.snapshot_id = ranked.id
              )
            ORDER BY business_date, id
            LIMIT :limit
        """),
        {"before_date": before_date, "limit": limit},
    ).mappings().all()
    planned = [
        {"snapshot_id": int(row["id"]), "business_date": row["business_date"].isoformat()}
        for row in candidates
    ]
    if dry_run:
        return {"status": "dry_run", "candidates": planned, "results": []}

    results = []
    for item in planned:
        snapshot_id = item["snapshot_id"]
        try:
            # Serialize with the existing per-snapshot rebuild and recheck
            # eligibility after taking the row lock.
            locked = db.session.execute(text("""
                SELECT id FROM venta_total_snapshots
                WHERE id = :id FOR UPDATE
            """), {"id": snapshot_id}).scalar()
            eligible = locked and db.session.execute(text("""
                SELECT s.id FROM venta_total_snapshots s
                WHERE s.id = :id
                  AND s.report_type_key = 'venta_total'
                  AND s.snapshot_kind = 'daily'
                  AND s.is_canonical = true
                  AND NOT EXISTS (
                      SELECT 1 FROM venta_total_snapshots newer
                      WHERE newer.report_type_key = s.report_type_key
                        AND newer.snapshot_kind = s.snapshot_kind
                        AND newer.business_date = s.business_date
                        AND newer.is_canonical = true
                        AND (newer.captured_at, newer.id) > (s.captured_at, s.id)
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM track_venta_total_daily_branch_agg a
                      WHERE a.snapshot_id = s.id
                  )
            """), {"id": snapshot_id}).scalar()
            if not eligible:
                db.session.rollback()
                results.append({**item, "status": "skipped"})
                continue
            result = _aggregate_validated_missing_month_close(snapshot_id)
            if result["status"] != "ok":
                db.session.rollback()
                results.append({**item, **result})
                continue
            db.session.commit()
            results.append(result)
        except Exception:
            db.session.rollback()
            raise
    return {
        "status": "partial" if any(r["status"] == "failed_validation" for r in results) else "ok",
        "candidates": planned,
        "results": results,
    }


def get_venta_total_daily_branch_agg_health() -> dict[str, Any]:
    row = db.session.execute(
        text(
            """
            SELECT
                COUNT(*) AS total_rows,
                COUNT(DISTINCT snapshot_id) AS snapshots,
                COUNT(DISTINCT business_month) AS months,
                MIN(business_month) AS first_month,
                MAX(business_month) AS last_month,
                MIN(sale_date) AS first_sale_date,
                MAX(sale_date) AS last_sale_date,
                COUNT(DISTINCT sucursal_canon) AS branches
            FROM track_venta_total_daily_branch_agg
            """
        )
    ).mappings().first()

    return {
        "total_rows": int(row["total_rows"] or 0),
        "snapshots": int(row["snapshots"] or 0),
        "months": int(row["months"] or 0),
        "first_month": row["first_month"].isoformat() if row and row["first_month"] else None,
        "last_month": row["last_month"].isoformat() if row and row["last_month"] else None,
        "first_sale_date": row["first_sale_date"].isoformat() if row and row["first_sale_date"] else None,
        "last_sale_date": row["last_sale_date"].isoformat() if row and row["last_sale_date"] else None,
        "branches": int(row["branches"] or 0),
    }
