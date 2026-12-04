"""Republicación versionada de metas mensuales, sin consultar Gasca.

La publicación de metas encola trabajo transaccionalmente. El track-scheduler
procesa las fechas ya generadas, conserva sus cifras reales y crea nuevas
versiones del mismo tipo (base/cierre/preview) solo si cambian las metas.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_
from sqlalchemy.dialects.postgresql import insert

from app.extensions import db
from app.models.warehouse import (
    TrackBranchCatalogORM,
    TrackDailyMartORM,
    TrackDailyVersionORM,
    TrackMonthlyTargetORM,
    TrackMonthlyTargetsRefreshJobORM,
)
from app.warehouse.services.track_daily_version_service import (
    get_current_track_daily_version,
    mark_track_daily_version_success,
    replace_current_track_daily_version,
)
from app.warehouse.services.track_version_roster_capture_service import (
    capture_roster_for_version,
)

TARGET_COLUMNS = (
    "m2_sin_circulaciones",
    "usuarios_inicio_mes",
    "proyeccion_usuarios_cierre_mes",
    "meta_faycgo_mes",
    "meta_clientes_nuevos_mes",
    "meta_reactivaciones_mes",
    "meta_bajas_mes",
    "meta_nuevos_domiciliados_mes",
    "meta_arpu_mes",
    "meta_venta_tienda_mes",
)
# Renovar la base primero permite que el nuevo cierre apunte a esa base.
VERSION_TYPES = (
    "base_nocturna_canonica",
    "preview_operativo",
    "cierre_canonico",
)
OMITTED_COPY_COLUMNS = frozenset(
    {"id", "track_daily_version_id", "created_at", "updated_at"}
)
STALE_AFTER = timedelta(minutes=30)
MAX_ATTEMPTS = 3


class TrackTargetsRefreshError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _month(value: date) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError("target_month debe ser una fecha.")
    return value.replace(day=1)


def enqueue_monthly_targets_refresh(*, target_month: date) -> dict:
    """Añadir una generación en la misma transacción que publica las metas.

    El llamador es dueño del commit/rollback. Si el trabajo ya corre, no lo
    desmarca: la nueva generación será reclamada tras concluir la actual.
    """
    month = _month(target_month)
    now = _now()
    table = TrackMonthlyTargetsRefreshJobORM
    stmt = insert(table).values(
        target_month=month,
        desired_generation=1,
        status="pending",
        attempts=0,
        requested_at=now,
        updated_at=now,
    ).on_conflict_do_update(
        index_elements=[table.target_month],
        set_={
            "desired_generation": table.desired_generation + 1,
            "status": db.case(
                (table.status == "running", "running"),
                else_="pending",
            ),
            "attempts": db.case(
                (table.status == "running", table.attempts),
                else_=0,
            ),
            "requested_at": now,
            "updated_at": now,
            "next_retry_at": None,
            "error_message": None,
        },
    )
    db.session.execute(stmt)
    return {"status": "queued", "target_month": month.isoformat()}


def _target_values(row: TrackDailyMartORM, targets: dict) -> dict:
    target = targets.get(row.sucursal_canon)
    return {
        name: getattr(target, name) if target is not None else None
        for name in TARGET_COLUMNS
    }


def _needs_refresh(row: TrackDailyMartORM, target_month: date, target_values: dict) -> bool:
    return (
        row.target_month != target_month
        or any(getattr(row, name) != value for name, value in target_values.items())
    )


def _copy_mart_row(
    row: TrackDailyMartORM,
    *,
    version_id: int,
    target_month: date,
    targets: dict,
) -> TrackDailyMartORM:
    """Solo cambian campos de metas; todos los valores reales y lineage se copian."""
    values = {
        column.key: getattr(row, column.key)
        for column in TrackDailyMartORM.__table__.columns
        if column.key not in OMITTED_COPY_COLUMNS
    }
    values.update(_target_values(row, targets))
    values["track_daily_version_id"] = version_id
    values["target_month"] = target_month
    return TrackDailyMartORM(**values)


def _republish_date(*, track_date: date, target_month: date, targets: dict, job_id: int, generation: int) -> dict:
    versions = (
        TrackDailyVersionORM.query.filter(
            TrackDailyVersionORM.track_date == track_date,
            TrackDailyVersionORM.is_current.is_(True),
            TrackDailyVersionORM.status == "success",
            TrackDailyVersionORM.version_type.in_(VERSION_TYPES),
        )
        .all()
    )
    versions.sort(key=lambda item: VERSION_TYPES.index(item.version_type))
    replaced = 0
    copied_rows = 0

    for old_version in versions:
        rows = TrackDailyMartORM.query.filter_by(
            track_daily_version_id=old_version.id
        ).order_by(TrackDailyMartORM.sucursal_canon.asc()).all()
        if not rows or not any(
            _needs_refresh(row, target_month, _target_values(row, targets))
            for row in rows
        ):
            continue

        codes = [row.sucursal_canon for row in rows]
        if len(codes) != len(set(codes)):
            raise TrackTargetsRefreshError(
                f"Mart con sucursales duplicadas: version_id={old_version.id}"
            )
        branch_rows = TrackBranchCatalogORM.query.filter(
            TrackBranchCatalogORM.sucursal_canon.in_(codes)
        ).all()
        if {b.sucursal_canon for b in branch_rows} != set(codes):
            raise TrackTargetsRefreshError(
                f"Catálogo Track no coincide con version_id={old_version.id}"
            )

        base_version_id = old_version.base_version_id
        if old_version.version_type == "cierre_canonico":
            current_base = get_current_track_daily_version(
                track_date=track_date, version_type="base_nocturna_canonica"
            )
            if current_base is not None and current_base.status == "success":
                base_version_id = current_base.id

        successor = replace_current_track_daily_version(
            track_date=track_date,
            version_type=old_version.version_type,
            status="running",
            started_at_utc=_now(),
            base_version_id=base_version_id,
            requested_by=f"targets_refresh_job:{job_id}:g{generation}",
            trigger_source="monthly_targets_publication",
            retry_count=0,
            auto_commit=False,
        )
        db.session.flush()

        copies = [
            _copy_mart_row(
                row,
                version_id=successor.id,
                target_month=target_month,
                targets=targets,
            )
            for row in rows
        ]
        db.session.add_all(copies)
        db.session.flush()
        capture_roster_for_version(
            version_id=successor.id,
            track_date=track_date,
            branch_rows=branch_rows,
            mart_rows=[
                {
                    "track_date": track_date.isoformat(),
                    "generation_mode": row.generation_mode,
                    "sucursal_canon": row.sucursal_canon,
                }
                for row in copies
            ],
            generation_mode=rows[0].generation_mode,
        )
        mark_track_daily_version_success(
            version_id=successor.id,
            generated_at_utc=_now(),
            finished_at_utc=_now(),
            auto_commit=False,
        )
        replaced += 1
        copied_rows += len(copies)

    return {
        "date": track_date.isoformat(),
        "versions_republished": replaced,
        "rows_copied": copied_rows,
    }


def _month_dates_with_versions(month: date) -> list[date]:
    last_day = calendar.monthrange(month.year, month.month)[1]
    end = min(
        date(month.year, month.month, last_day),
        datetime.now(ZoneInfo("America/Tijuana")).date(),
    )
    if end < month:
        return []
    return [
        row[0]
        for row in (
            db.session.query(TrackDailyVersionORM.track_date)
            .filter(
                TrackDailyVersionORM.track_date >= month,
                TrackDailyVersionORM.track_date <= end,
                TrackDailyVersionORM.is_current.is_(True),
                TrackDailyVersionORM.status == "success",
                TrackDailyVersionORM.version_type.in_(VERSION_TYPES),
            )
            .distinct()
            .order_by(TrackDailyVersionORM.track_date.asc())
            .all()
        )
    ]


def _claim_job() -> tuple[int, date, int] | None:
    now = _now()
    table = TrackMonthlyTargetsRefreshJobORM
    job = (
        table.query.filter(
            or_(
                and_(
                    table.status == "pending",
                    or_(table.next_retry_at.is_(None), table.next_retry_at <= now),
                ),
                and_(table.status == "running", table.updated_at <= now - STALE_AFTER),
            )
        )
        .order_by(table.requested_at.asc())
        .with_for_update(skip_locked=True)
        .first()
    )
    if job is None:
        db.session.rollback()
        return None

    job.status = "running"
    job.processing_generation = job.desired_generation
    job.started_at = now
    job.updated_at = now
    job.attempts += 1
    job.next_retry_at = None
    job.error_message = None
    result = (job.id, job.target_month, job.processing_generation)
    db.session.commit()
    return result


def process_next_monthly_targets_refresh() -> dict | None:
    """Atender a lo sumo un mes por ciclo del track-scheduler (nunca en HTTP)."""
    claimed = _claim_job()
    if claimed is None:
        return None

    job_id, month, generation = claimed
    results: list[dict] = []
    try:
        dates = _month_dates_with_versions(month)
        for day in dates:
            targets = {
                row.sucursal_canon: row
                for row in TrackMonthlyTargetORM.query.filter_by(
                    target_month=month, is_active=True
                ).all()
            }
            results.append(
                _republish_date(
                    track_date=day,
                    target_month=month,
                    targets=targets,
                    job_id=job_id,
                    generation=generation,
                )
            )
            job = db.session.get(TrackMonthlyTargetsRefreshJobORM, job_id)
            job.updated_at = _now()
            db.session.commit()

        job = (
            TrackMonthlyTargetsRefreshJobORM.query.filter_by(id=job_id)
            .with_for_update()
            .one()
        )
        newer_publication = job.desired_generation != generation
        job.status = "pending" if newer_publication else "completed"
        job.processing_generation = None
        job.attempts = 0
        job.next_retry_at = None
        job.updated_at = _now()
        job.finished_at = None if newer_publication else _now()
        db.session.commit()
        return {
            "status": "superseded" if newer_publication else "completed",
            "target_month": month.isoformat(),
            "dates_checked": len(results),
            "versions_republished": sum(row["versions_republished"] for row in results),
            "rows_copied": sum(row["rows_copied"] for row in results),
        }
    except Exception as exc:
        db.session.rollback()
        job = (
            TrackMonthlyTargetsRefreshJobORM.query.filter_by(id=job_id)
            .with_for_update()
            .one()
        )
        newer_publication = job.desired_generation != generation
        retry = not newer_publication and job.attempts < MAX_ATTEMPTS
        job.status = "pending" if newer_publication or retry else "failed"
        job.processing_generation = None
        job.next_retry_at = (
            _now() + timedelta(minutes=2 ** job.attempts)
            if retry else None
        )
        job.attempts = 0 if newer_publication else job.attempts
        job.error_message = str(exc)[:1000]
        job.updated_at = _now()
        job.finished_at = _now() if job.status == "failed" else None
        db.session.commit()
        raise
