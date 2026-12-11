"""Republicación versionada de metas mensuales, sin consultar Gasca.

La publicación de metas encola trabajo transaccionalmente. El track-scheduler
procesa las fechas ya generadas, conserva sus cifras reales y crea nuevas
versiones del mismo tipo (base/cierre/preview) solo si cambian las metas.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, or_
from sqlalchemy.dialects.postgresql import insert

from app.extensions import db
from app.models.warehouse import (
    TrackDailyMartORM,
    TrackDailyVersionORM,
    TrackMonthlyTargetORM,
    TrackMonthlyTargetsRefreshJobORM,
)
from app.warehouse.services.track_daily_version_service import (
    mark_track_daily_version_success,
    replace_current_track_daily_version,
)
from app.warehouse.services.track_daily_query_version_service import (
    resolve_replaced_track_daily_version_with_rows,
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
# Stable processing order; the original base lineage is retained.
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
            "status": case(
                (table.status == "running", "running"),
                else_="pending",
            ),
            "attempts": case(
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
    # Do not overwrite an in-flight preview or invalidate a pending close.
    versions = (
        TrackDailyVersionORM.query.filter(
            TrackDailyVersionORM.track_date == track_date,
            TrackDailyVersionORM.version_type.in_(VERSION_TYPES),
            or_(
                TrackDailyVersionORM.is_current.is_(True),
                TrackDailyVersionORM.status.in_(("pending", "running")),
            ),
        )
        .order_by(TrackDailyVersionORM.id.asc())
        .with_for_update()
        .populate_existing()
        .all()
    )
    if any(v.status in {"pending", "running"} for v in versions):
        return {
            "date": track_date.isoformat(),
            "versions_republished": 0,
            "rows_copied": 0,
            "deferred": True,
        }

    versions = [v for v in versions if v.is_current]
    versions.sort(key=lambda item: VERSION_TYPES.index(item.version_type))
    replaced = 0
    copied_rows = 0

    for current in versions:
        old_version = current
        rows = TrackDailyMartORM.query.filter_by(
            track_daily_version_id=current.id
        ).order_by(TrackDailyMartORM.sucursal_canon.asc()).all()
        if current.status != "success" or not rows:
            old_version = resolve_replaced_track_daily_version_with_rows(current)
            if old_version is None:
                continue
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

        # Keep the original base lineage. Evidence and upload links remain on
        # the predecessor chain; a historical copy is NOT a live roster capture.
        successor = replace_current_track_daily_version(
            track_date=track_date,
            version_type=current.version_type,
            status="running",
            started_at_utc=_now(),
            base_version_id=old_version.base_version_id,
            requested_by=f"targets_refresh_job:{job_id}:g{generation}",
            trigger_source="monthly_targets_publication",
            retry_count=0,
            auto_commit=False,
        )
        if successor.replaces_version_id != current.id:
            raise TrackTargetsRefreshError(
                f"Versión Track cambió durante republicación: {track_date}"
            )
        # This is a copy of old_version, which can differ from current
        # after a failed refresh. Keep the actual copied income's origin.
        successor.income_forecast_policy_version = old_version.income_forecast_policy_version
        successor.income_forecast_origin_version_id = (
            old_version.income_forecast_origin_version_id or old_version.id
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
                or_(
                    TrackDailyVersionORM.is_current.is_(True),
                    TrackDailyVersionORM.status.in_(("pending", "running")),
                ),
                TrackDailyVersionORM.version_type.in_(VERSION_TYPES),
            )
            .distinct()
            .order_by(TrackDailyVersionORM.track_date.asc())
            .all()
        )
    ]


def _claim_job() -> tuple[int, date, int, datetime] | None:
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
    result = (job.id, job.target_month, job.processing_generation, job.started_at)
    db.session.commit()
    return result


def _lock_job(job_id: int):
    return (
        TrackMonthlyTargetsRefreshJobORM.query.filter_by(id=job_id)
        .with_for_update()
        .populate_existing()
        .one()
    )


def _owns_job(job, generation: int, started_at: datetime) -> bool:
    return (
        job.status == "running"
        and job.processing_generation == generation
        and job.started_at == started_at
    )


def process_next_monthly_targets_refresh() -> dict | None:
    """Atender a lo sumo un mes por ciclo del track-scheduler (nunca en HTTP)."""
    claimed = _claim_job()
    if claimed is None:
        return None

    job_id, month, generation, started_at = claimed
    results: list[dict] = []
    try:
        dates = _month_dates_with_versions(month)
        for day in dates:
            job = _lock_job(job_id)
            if not _owns_job(job, generation, started_at):
                db.session.rollback()
                return {"status": "lease_lost", "target_month": month.isoformat()}
            if job.desired_generation != generation:
                break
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
            job.updated_at = _now()
            db.session.commit()

        job = _lock_job(job_id)
        if not _owns_job(job, generation, started_at):
            db.session.rollback()
            return {"status": "lease_lost", "target_month": month.isoformat()}
        newer_publication = job.desired_generation != generation
        deferred = any(row.get("deferred") for row in results)
        pending = newer_publication or deferred
        job.status = "pending" if pending else "completed"
        job.processing_generation = None
        job.attempts = 0
        job.next_retry_at = (
            _now() + timedelta(minutes=2) if deferred and not newer_publication else None
        )
        job.updated_at = _now()
        job.finished_at = None if pending else _now()
        db.session.commit()
        return {
            "status": "superseded" if newer_publication else ("deferred" if deferred else "completed"),
            "dates_deferred": sum(bool(row.get("deferred")) for row in results),
            "target_month": month.isoformat(),
            "dates_checked": len(results),
            "versions_republished": sum(row["versions_republished"] for row in results),
            "rows_copied": sum(row["rows_copied"] for row in results),
        }
    except Exception as exc:
        db.session.rollback()
        job = _lock_job(job_id)
        if not _owns_job(job, generation, started_at):
            db.session.rollback()
            raise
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
