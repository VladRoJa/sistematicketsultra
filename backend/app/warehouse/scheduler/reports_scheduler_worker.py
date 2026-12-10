# backend/app/warehouse/scheduler/reports_scheduler_worker.py

from __future__ import annotations

import logging
import os
import signal
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import create_app
from app.extensions import db
from app.services.automation_control.effective_schedule_service import schedule_spec
from app.services.automation_control.job_catalog import IVENTAS_ACTIVITY_JOB_KEY
from app.services.automation_control.worker_health_service import emit_worker_heartbeat
from app.models.attendance import WarehouseAttendanceRunORM
from app.models.warehouse import (
    ReporteDireccionSnapshotORM,
    WarehouseAuditLogORM,
)
from app.utils.warehouse_audit import log_warehouse_audit
from app.warehouse.jobs.attendance_daily_capture_job import (
    run_job as run_attendance_daily_capture_job,
)
from app.warehouse.jobs.cobranza_recurrente_rechazados_job import (
    CobranzaRecurrenteNotReadyError,
    run_job as run_cobranza_recurrente_job,
)
from app.warehouse.jobs.reporte_direccion_daily_capture_job import (
    run_job as run_reporte_direccion_daily_capture_job,
)
from app.warehouse.jobs.reactivation_sources_daily_job import (
    run_job as run_reactivation_sources_daily_job,
)
from app.warehouse.jobs.reactivation_outcomes_daily_job import (
    run_job as run_reactivation_outcomes_daily_job,
)
from app.warehouse.jobs.commercial_daily_reports_job import (
    run_job as run_commercial_daily_reports_job,
)
from app.warehouse.jobs.iventas_activity_delivery_job import (
    IventasActivityEmailFailed, deliver_hourly_activity, record_activity_failure,
)
from app.warehouse.services.scheduler_priority_service import (
    get_nightly_report_capture_block_reason,
    get_secondary_job_block_reason,
    has_active_track_work,
    is_nightly_report_capture_window,
)

logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [reports-scheduler] %(message)s",
)

_SHOULD_STOP = False

_COMPLETED_BY_JOB_AND_DATE: set[tuple[str, date]] = set()
_NEXT_RETRY_BY_JOB_AND_DATE: dict[tuple[str, date], datetime] = {}
_IVENTAS_NEXT_RETRY_AT: datetime | None = None


def _handle_stop(signum, frame):  # noqa: ARG001
    global _SHOULD_STOP
    logger.info("Señal recibida: %s. Cerrando scheduler...", signum)
    _SHOULD_STOP = True


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)

    if raw is None or not raw.strip():
        return default

    try:
        return int(raw)
    except ValueError:
        logger.warning(
            "Variable %s inválida=%r. Usando default=%s",
            name,
            raw,
            default,
        )
        return default


def _clamp(value: int, *, minimum: int, maximum: int) -> int:
    return max(min(value, maximum), minimum)


def _timezone() -> ZoneInfo:
    tz_name = os.getenv("REPORTS_SCHEDULER_TZ", "America/Tijuana").strip()

    if not tz_name:
        tz_name = "America/Tijuana"

    try:
        return ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001
        logger.warning(
            "Zona horaria inválida %r. Usando America/Tijuana.",
            tz_name,
        )
        return ZoneInfo("America/Tijuana")


def _now_local() -> datetime:
    return datetime.now(_timezone())


def _scheduled_datetime(
    *,
    now: datetime,
    hour_env: str,
    minute_env: str,
    default_hour: int,
    default_minute: int,
) -> datetime:
    run_hour = _clamp(_env_int(hour_env, default_hour), minimum=0, maximum=23)
    run_minute = _clamp(_env_int(minute_env, default_minute), minimum=0, maximum=59)

    return now.replace(
        hour=run_hour,
        minute=run_minute,
        second=0,
        microsecond=0,
    )


def _job_date_key(job_key: str, business_date: date) -> tuple[str, date]:
    return job_key, business_date


def _mark_job_as_completed(job_key: str, business_date: date) -> None:
    run_key = _job_date_key(job_key, business_date)
    _COMPLETED_BY_JOB_AND_DATE.add(run_key)
    _NEXT_RETRY_BY_JOB_AND_DATE.pop(run_key, None)


def _persist_scheduler_job_completion(
    *,
    job_key: str,
    business_date: date,
) -> int:
    performed_by_user_id = _env_int(
        "WAREHOUSE_AUTOMATION_USER_ID",
        0,
    )

    if performed_by_user_id <= 0:
        raise RuntimeError(
            "WAREHOUSE_AUTOMATION_USER_ID debe ser un entero positivo "
            "para persistir la finalización del scheduler."
        )

    audit = log_warehouse_audit(
        action="JOB_COMPLETED",
        performed_by_user_id=performed_by_user_id,
        upload_id=None,
        details={
            "source": "reports_scheduler",
            "job_key": job_key,
            "business_date": business_date.isoformat(),
            "status": "completed",
        },
    )

    db.session.commit()

    return int(audit.id)


def _find_persisted_scheduler_job_completion(
    *,
    job_key: str,
    business_date: date,
):
    expected_business_date = business_date.isoformat()

    audits = (
        WarehouseAuditLogORM.query
        .filter_by(action="JOB_COMPLETED")
        .order_by(WarehouseAuditLogORM.id.desc())
        .all()
    )

    for audit in audits:
        details = audit.details or {}

        if details.get("source") != "reports_scheduler":
            continue

        if details.get("job_key") != job_key:
            continue

        if details.get("business_date") != expected_business_date:
            continue

        if details.get("status") != "completed":
            continue

        return audit

    return None


def _schedule_retry(
    *,
    job_key: str,
    business_date: date,
    now: datetime,
    retry_minutes: int,
    reason: str,
) -> datetime:
    run_key = _job_date_key(job_key, business_date)
    next_retry_at = now + timedelta(minutes=retry_minutes)
    _NEXT_RETRY_BY_JOB_AND_DATE[run_key] = next_retry_at

    logger.warning(
        "%s no quedó completado. reason=%s business_date=%s next_retry_at=%s",
        job_key,
        reason,
        business_date.isoformat(),
        next_retry_at.isoformat(timespec="seconds"),
    )

    return next_retry_at


def _should_run_daily_job(
    *,
    job_key: str,
    enabled_env: str,
    hour_env: str,
    minute_env: str,
    now: datetime,
    default_hour: int,
    default_minute: int,
) -> bool:
    enabled = _env_bool(enabled_env, False)

    if not enabled:
        return False

    business_date = now.date()
    run_key = _job_date_key(job_key, business_date)

    if run_key in _COMPLETED_BY_JOB_AND_DATE:
        return False

    scheduled_at = _scheduled_datetime(
        now=now,
        hour_env=hour_env,
        minute_env=minute_env,
        default_hour=default_hour,
        default_minute=default_minute,
    )

    if now < scheduled_at:
        return False

    next_retry_at = _NEXT_RETRY_BY_JOB_AND_DATE.get(run_key)

    if next_retry_at and now < next_retry_at:
        return False

    return True



def _find_existing_attendance_scheduler_success(
    *,
    business_date: date,
):
    return (
        WarehouseAttendanceRunORM.query
        .filter_by(
            business_date=business_date,
            status="SUCCESS",
            trigger_source="REPORTS_SCHEDULER",
        )
        .order_by(
            WarehouseAttendanceRunORM.id.desc()
        )
        .first()
    )


def _run_attendance_daily_capture_if_due(
    now: datetime,
) -> None:
    job_key = "attendance_daily_capture"

    if not _env_bool(
        "ATTENDANCE_DAILY_CAPTURE_ENABLED",
        False,
    ):
        return

    business_date = (
        now.date() - timedelta(days=1)
    )
    run_key = _job_date_key(
        job_key,
        business_date,
    )

    if run_key in _COMPLETED_BY_JOB_AND_DATE:
        return

    scheduled_at = _scheduled_datetime(
        now=now,
        hour_env="ATTENDANCE_DAILY_CAPTURE_RUN_HOUR",
        minute_env="ATTENDANCE_DAILY_CAPTURE_RUN_MINUTE",
        default_hour=6,
        default_minute=20,
    )

    if now < scheduled_at:
        return

    next_retry_at = (
        _NEXT_RETRY_BY_JOB_AND_DATE.get(
            run_key
        )
    )
    if (
        next_retry_at is not None
        and now < next_retry_at
    ):
        return

    block_reason = get_secondary_job_block_reason(
        now
    )
    if block_reason is not None:
        logger.debug(
            "%s diferido por prioridad Track. "
            "reason=%s now=%s business_date=%s",
            job_key,
            block_reason,
            now.isoformat(timespec="seconds"),
            business_date.isoformat(),
        )
        return

    existing_success = (
        _find_existing_attendance_scheduler_success(
            business_date=business_date,
        )
    )
    if existing_success is not None:
        _mark_job_as_completed(
            job_key,
            business_date,
        )
        logger.info(
            "%s ya cuenta con captura SUCCESS "
            "persistida. business_date=%s run_id=%s",
            job_key,
            business_date.isoformat(),
            existing_success.id,
        )
        return

    retry_minutes = max(
        _env_int(
            "ATTENDANCE_DAILY_CAPTURE_RETRY_MINUTES",
            30,
        ),
        5,
    )

    logger.info(
        "%s iniciado. business_date=%s",
        job_key,
        business_date.isoformat(),
    )

    try:
        result = run_attendance_daily_capture_job(
            business_date=business_date,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "%s falló. Se reintentará en %s minutos.",
            job_key,
            retry_minutes,
        )
        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_error",
        )
        return

    _mark_job_as_completed(
        job_key,
        business_date,
    )

    logger.info(
        "%s finalizado OK. business_date=%s "
        "run_id=%s source_rows=%s inserted=%s "
        "updated=%s rejected=%s",
        job_key,
        result.get("business_date"),
        result.get("run_id"),
        result.get("source_rows"),
        result.get("inserted_rows"),
        result.get("updated_rows"),
        result.get("rejected_rows"),
    )

def _find_existing_nightly_reporte_direccion_snapshot(
    *,
    business_date: date,
    now: datetime,
):
    snapshots = (
        ReporteDireccionSnapshotORM.query
        .filter_by(
            business_date=business_date,
            snapshot_kind="daily",
        )
        .order_by(
            ReporteDireccionSnapshotORM.id.desc()
        )
        .all()
    )

    target_timezone = (
        now.tzinfo
        if now.tzinfo is not None
        else _timezone()
    )

    for snapshot in snapshots:
        captured_at = snapshot.captured_at

        if captured_at is None:
            continue

        if captured_at.tzinfo is None:
            captured_at = captured_at.replace(
                tzinfo=ZoneInfo("UTC")
            )

        captured_local = captured_at.astimezone(
            target_timezone
        )

        if captured_local.date() != business_date:
            continue

        if is_nightly_report_capture_window(
            captured_local
        ):
            return snapshot

    return None


def _run_reporte_direccion_daily_capture_if_due(
    now: datetime,
) -> None:
    job_key = "reporte_direccion_daily_capture"

    if not _env_bool(
        "REPORTE_DIRECCION_DAILY_CAPTURE_ENABLED",
        False,
    ):
        return

    business_date = now.date()
    run_key = _job_date_key(
        job_key,
        business_date,
    )

    if run_key in _COMPLETED_BY_JOB_AND_DATE:
        return

    existing_snapshot = (
        _find_existing_nightly_reporte_direccion_snapshot(
            business_date=business_date,
            now=now,
        )
    )

    if existing_snapshot is not None:
        _mark_job_as_completed(
            job_key,
            business_date,
        )

        logger.info(
            "%s ya cuenta con captura nocturna persistida. "
            "business_date=%s snapshot_id=%s upload_id=%s",
            job_key,
            business_date.isoformat(),
            existing_snapshot.id,
            existing_snapshot.warehouse_upload_id,
        )
        return

    next_retry_at = _NEXT_RETRY_BY_JOB_AND_DATE.get(
        run_key
    )

    if next_retry_at and now < next_retry_at:
        return

    block_reason = (
        get_nightly_report_capture_block_reason(
            now
        )
    )

    if block_reason is not None:
        logger.debug(
            "%s diferido. reason=%s now=%s",
            job_key,
            block_reason,
            now.isoformat(timespec="seconds"),
        )
        return

    retry_minutes = max(
        _env_int(
            "REPORTE_DIRECCION_DAILY_CAPTURE_RETRY_MINUTES",
            2,
        ),
        1,
    )

    logger.info(
        "%s iniciado. business_date=%s",
        job_key,
        business_date.isoformat(),
    )

    try:
        result = run_reporte_direccion_daily_capture_job(
            business_date=business_date,
        )

    except Exception:  # noqa: BLE001
        logger.exception(
            "%s falló. Se reintentará dentro de la "
            "ventana nocturna si todavía hay tiempo.",
            job_key,
        )

        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_error",
        )
        return

    _mark_job_as_completed(
        job_key,
        business_date,
    )

    logger.info(
        "%s finalizado OK. business_date=%s "
        "upload_id=%s snapshot_id=%s ingestion_status=%s",
        job_key,
        result.get("business_date"),
        result.get("warehouse_upload_id"),
        result.get("snapshot_id"),
        result.get("ingestion_status"),
    )



def _run_reactivation_sources_if_due(now: datetime) -> None:
    job_key = "reactivation_sources_daily"

    if not _should_run_daily_job(
        job_key=job_key,
        enabled_env="REACTIVATION_SOURCES_ENABLED",
        hour_env="REACTIVATION_SOURCES_RUN_HOUR",
        minute_env="REACTIVATION_SOURCES_RUN_MINUTE",
        now=now,
        default_hour=9,
        default_minute=0,
    ):
        return

    block_reason = get_secondary_job_block_reason(now)
    if block_reason is not None:
        logger.debug(
            "%s diferido por prioridad Track. reason=%s now=%s",
            job_key,
            block_reason,
            now.isoformat(timespec="seconds"),
        )
        return

    business_date = now.date()

    existing_completion = _find_persisted_scheduler_job_completion(
        job_key=job_key,
        business_date=business_date,
    )
    if existing_completion is not None:
        _mark_job_as_completed(job_key, business_date)
        logger.info(
            "%s ya cuenta con finalizacion persistida. "
            "business_date=%s completion_audit_id=%s",
            job_key,
            business_date.isoformat(),
            existing_completion.id,
        )
        return

    retry_minutes = max(
        _env_int("REACTIVATION_SOURCES_RETRY_MINUTES", 30),
        5,
    )

    logger.info(
        "%s iniciado por horario/retry. business_date=%s",
        job_key,
        business_date.isoformat(),
    )

    try:
        result = run_reactivation_sources_daily_job(
            business_date=business_date,
            requested_by="reports_scheduler",
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "%s fallo por error tecnico. Se reintentara en %s minutos.",
            job_key,
            retry_minutes,
        )
        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_error",
        )
        return

    _mark_job_as_completed(job_key, business_date)

    try:
        completion_audit_id = _persist_scheduler_job_completion(
            job_key=job_key,
            business_date=business_date,
        )
    except Exception:  # noqa: BLE001
        db.session.rollback()
        logger.exception(
            "%s finalizo correctamente, pero no se pudo persistir "
            "la marca JOB_COMPLETED.",
            job_key,
        )
        completion_audit_id = None

    activos = result.get("socios_activos") or {}
    vencidos = result.get("socios_vencidos") or {}

    logger.info(
        "%s finalizado OK. completion_audit_id=%s "
        "business_date=%s activos_date=%s activos_snapshot_id=%s "
        "vencidos_date=%s vencidos_snapshot_id=%s",
        job_key,
        completion_audit_id,
        result.get("business_date"),
        result.get("socios_activos_business_date"),
        activos.get("snapshot_id"),
        result.get("socios_vencidos_business_date"),
        vencidos.get("snapshot_id"),
    )



def _run_reactivation_outcomes_if_due(now: datetime) -> None:
    job_key = "reactivation_outcomes_daily"

    if not _should_run_daily_job(
        job_key=job_key,
        enabled_env="REACTIVATION_SOURCES_ENABLED",
        hour_env="REACTIVATION_OUTCOMES_RUN_HOUR",
        minute_env="REACTIVATION_OUTCOMES_RUN_MINUTE",
        now=now,
        default_hour=9,
        default_minute=15,
    ):
        return

    block_reason = get_secondary_job_block_reason(now)
    if block_reason is not None:
        logger.debug(
            "%s diferido por prioridad Track. reason=%s now=%s",
            job_key,
            block_reason,
            now.isoformat(timespec="seconds"),
        )
        return

    business_date = now.date()
    source_key = _job_date_key("reactivation_sources_daily", business_date)
    source_completion = _find_persisted_scheduler_job_completion(
        job_key="reactivation_sources_daily",
        business_date=business_date,
    )
    retry_minutes = max(
        _env_int("REACTIVATION_OUTCOMES_RETRY_MINUTES", 15),
        5,
    )
    if source_key not in _COMPLETED_BY_JOB_AND_DATE and source_completion is None:
        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="reactivation_sources_not_ready",
        )
        return

    existing_completion = _find_persisted_scheduler_job_completion(
        job_key=job_key,
        business_date=business_date,
    )
    if existing_completion is not None:
        _mark_job_as_completed(job_key, business_date)
        logger.info(
            "%s ya cuenta con finalizacion persistida. "
            "business_date=%s completion_audit_id=%s",
            job_key,
            business_date.isoformat(),
            existing_completion.id,
        )
        return

    logger.info(
        "%s iniciado. business_date=%s",
        job_key,
        business_date.isoformat(),
    )
    try:
        result = run_reactivation_outcomes_daily_job(
            business_date=business_date,
            requested_by="reports_scheduler",
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "%s fallo. Se reintentara en %s minutos.",
            job_key,
            retry_minutes,
        )
        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_error",
        )
        return

    _mark_job_as_completed(job_key, business_date)
    try:
        completion_audit_id = _persist_scheduler_job_completion(
            job_key=job_key,
            business_date=business_date,
        )
    except Exception:  # noqa: BLE001
        db.session.rollback()
        logger.exception(
            "%s finalizo correctamente, pero no se pudo persistir "
            "la marca JOB_COMPLETED.",
            job_key,
        )
        completion_audit_id = None

    logger.info(
        "%s finalizado OK. completion_audit_id=%s "
        "campaigns=%s recipients=%s checked=%s reactivated=%s "
        "pending=%s review=%s window_closed=%s latest_activos=%s",
        job_key,
        completion_audit_id,
        result.get("campaigns"),
        result.get("recipients"),
        result.get("checked"),
        result.get("reactivated"),
        result.get("pending"),
        result.get("review"),
        result.get("window_closed"),
        result.get("latest_activos_cutoff_date"),
    )



def _run_cobranza_recurrente_if_due(now: datetime) -> None:
    job_key = "cobranza_recurrente_rechazados"

    if not _should_run_daily_job(
        job_key=job_key,
        enabled_env="COBRANZA_RECURRENTE_ENABLED",
        hour_env="COBRANZA_RECURRENTE_RUN_HOUR",
        minute_env="COBRANZA_RECURRENTE_RUN_MINUTE",
        now=now,
        default_hour=8,
        default_minute=0,
    ):
        return

    block_reason = get_secondary_job_block_reason(now)

    if block_reason is not None:
        logger.debug(
            "%s diferido por prioridad Track. reason=%s now=%s",
            job_key,
            block_reason,
            now.isoformat(timespec="seconds"),
        )
        return

    business_date = now.date()

    existing_completion = (
        _find_persisted_scheduler_job_completion(
            job_key=job_key,
            business_date=business_date,
        )
    )

    if existing_completion is not None:
        _mark_job_as_completed(
            job_key,
            business_date,
        )

        logger.info(
            "%s ya cuenta con finalización persistida. "
            "business_date=%s completion_audit_id=%s",
            job_key,
            business_date.isoformat(),
            existing_completion.id,
        )
        return

    retry_minutes = max(_env_int("COBRANZA_RECURRENTE_RETRY_MINUTES", 30), 5)

    logger.info(
        "%s iniciado por horario/retry. business_date=%s",
        job_key,
        business_date.isoformat(),
    )

    try:
        result = run_cobranza_recurrente_job(business_date=business_date)

    except CobranzaRecurrenteNotReadyError:
        logger.warning(
            "%s todavía no está listo. Se reintentará en %s minutos.",
            job_key,
            retry_minutes,
            exc_info=True,
        )

        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="not_ready",
        )
        return

    except Exception:  # noqa: BLE001
        logger.exception(
            "%s falló por error técnico. Se reintentará en %s minutos.",
            job_key,
            retry_minutes,
        )

        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_error",
        )
        return

    _mark_job_as_completed(job_key, business_date)

    try:
        completion_audit_id = (
            _persist_scheduler_job_completion(
                job_key=job_key,
                business_date=business_date,
            )
        )
    except Exception:  # noqa: BLE001
        db.session.rollback()
        logger.exception(
            "%s finalizó correctamente, pero no se pudo persistir "
            "la marca JOB_COMPLETED.",
            job_key,
        )
        completion_audit_id = None

    logger.info(
        "%s finalizado OK. completion_audit_id=%s "
        "rows=%s files=%s uploads=%s internal_documents=%s duration=%ss",
        job_key,
        completion_audit_id,
        result.get("total_rows"),
        result.get("total_files"),
        (result.get("warehouse_publication") or {}).get("total_uploads"),
        (result.get("warehouse_publication") or {}).get("total_internal_documents"),
        result.get("duration_seconds"),
    )


def _run_commercial_daily_reports_if_due(now: datetime) -> None:
    """Publish previous day's closed Track data, never today's preview."""
    job_key = "commercial_daily_reports"
    if not _env_bool("COMMERCIAL_DAILY_REPORTS_ENABLED", False):
        return

    business_date = now.date() - timedelta(days=1)
    run_key = _job_date_key(job_key, business_date)
    if run_key in _COMPLETED_BY_JOB_AND_DATE:
        return

    scheduled = _scheduled_datetime(
        now=now,
        hour_env="COMMERCIAL_DAILY_REPORTS_RUN_HOUR",
        minute_env="COMMERCIAL_DAILY_REPORTS_RUN_MINUTE",
        default_hour=1,
        default_minute=20,
    )
    if now < scheduled:
        return

    retry_at = _NEXT_RETRY_BY_JOB_AND_DATE.get(run_key)
    if retry_at is not None and now < retry_at:
        return

    completion = _find_persisted_scheduler_job_completion(
        job_key=job_key, business_date=business_date
    )
    if completion is not None:
        _mark_job_as_completed(job_key, business_date)
        return

    block_reason = get_secondary_job_block_reason(now)
    if block_reason is not None:
        return

    retry_minutes = max(
        _env_int("COMMERCIAL_DAILY_REPORTS_RETRY_MINUTES", 30), 5
    )
    try:
        result = run_commercial_daily_reports_job(business_date=business_date)
        completion_id = _persist_scheduler_job_completion(
            job_key=job_key, business_date=business_date
        )
    except Exception:
        db.session.rollback()
        logger.exception(
            "%s failed for %s; retry in %s minutes",
            job_key, business_date.isoformat(), retry_minutes
        )
        _schedule_retry(
            job_key=job_key,
            business_date=business_date,
            now=now,
            retry_minutes=retry_minutes,
            reason="technical_or_source_not_ready",
        )
        return

    _mark_job_as_completed(job_key, business_date)
    logger.info(
        "%s completed for %s audit=%s reports=%s",
        job_key, business_date.isoformat(), completion_id, len(result["reports"])
    )



def _run_iventas_activity_if_due(now: datetime) -> None:
    global _IVENTAS_NEXT_RETRY_AT
    if not _env_bool("IVENTAS_ACTIVITY_EXPORT_ENABLED", False):
        return
    if _IVENTAS_NEXT_RETRY_AT is not None and now < _IVENTAS_NEXT_RETRY_AT:
        return
    if has_active_track_work() or is_nightly_report_capture_window(now):
        return

    try:
        status = deliver_hourly_activity(
            now=now,
            email_enabled=_env_bool("IVENTAS_ACTIVITY_EMAIL_ENABLED", False),
            recipient=os.getenv("IVENTAS_ACTIVITY_EMAIL_TO", ""),
            recipient_cc=os.getenv("IVENTAS_ACTIVITY_EMAIL_CC", ""),
            daily_cc=os.getenv("IVENTAS_ACTIVITY_DAILY_CC", ""),
        )
    except Exception as exc:
        db.session.rollback()
        _IVENTAS_NEXT_RETRY_AT = now + timedelta(minutes=5)
        logger.exception("Falló la actividad horaria de iVentas. Reintento en cinco minutos.")
        if not isinstance(exc, IventasActivityEmailFailed):
            try:
                record_activity_failure()
            except Exception as audit_exc:
                db.session.rollback()
                logger.warning("No se pudo auditar el fallo de iVentas. error_type=%s", type(audit_exc).__name__)
        return

    _IVENTAS_NEXT_RETRY_AT = None
    if status in {"baselined", "no_new_movements", "published", "sent"}:
        logger.info("Actividad horaria de iVentas: %s", status)


def _run_churn_monday_if_due(now: datetime) -> None:
    # Lazy import keeps OFF as a true no-op and preserves existing startup.
    if os.getenv("CHURN_IVENTAS_MODE", "OFF").strip().upper() == "OFF":
        return
    now = now.astimezone(ZoneInfo("America/Tijuana"))
    key = _job_date_key("churn_mensual_iventas", now.date())
    if (now.weekday() != 0 or key in _COMPLETED_BY_JOB_AND_DATE
            or now < _scheduled_datetime(now=now, hour_env="CHURN_IVENTAS_RUN_HOUR",
                                         minute_env="CHURN_IVENTAS_RUN_MINUTE",
                                         default_hour=9, default_minute=0)
            or (key in _NEXT_RETRY_BY_JOB_AND_DATE and now < _NEXT_RETRY_BY_JOB_AND_DATE[key])):
        return
    if get_secondary_job_block_reason(now) is not None:
        return
    from app.warehouse.jobs.churn_monthly_iventas_job import run_churn_monday
    from app.services.marketing_churn_operational_gates import ChurnOperationalBlocked
    try:
        result = run_churn_monday()
        if result["status"] in {"ALREADY_OBSERVED", "QUEUE_PHASE_FINISHED", "PREVIEW_COMPLETED"}:
            _mark_job_as_completed("churn_mensual_iventas", now.date())
            logger.info("churn_mensual_iventas status=%s", result["status"])
            return
    except ChurnOperationalBlocked as exc:
        db.session.rollback()
        logger.info("churn_mensual_iventas diferido: %s", str(exc))
    except Exception as exc:
        db.session.rollback()
        logger.error("churn_mensual_iventas bloqueado: %s", type(exc).__name__)
    _schedule_retry(job_key="churn_mensual_iventas", business_date=now.date(),
                    now=now, retry_minutes=30, reason="churn_not_ready")


def _run_retention_preview_if_due(now: datetime) -> None:
    mode = os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper()
    if mode == "OFF":
        return
    now = now.astimezone(ZoneInfo("America/Tijuana"))
    job_key = "retention_iventas_send" if mode == "SEND" else "retention_iventas_preview"
    key = _job_date_key(job_key, now.date())
    if (key in _COMPLETED_BY_JOB_AND_DATE
            or now < _scheduled_datetime(now=now, hour_env="RETENTION_IVENTAS_RUN_HOUR",
                                         minute_env="RETENTION_IVENTAS_RUN_MINUTE",
                                         default_hour=10, default_minute=0)
            or (key in _NEXT_RETRY_BY_JOB_AND_DATE and now < _NEXT_RETRY_BY_JOB_AND_DATE[key])):
        return
    if get_secondary_job_block_reason(now) is not None:
        return
    from app.warehouse.jobs.retention_preview_job import run_retention_preview_day, run_retention_send_day
    from app.services.marketing_retention_preview_service import RetentionPreviewBlocked
    try:
        result = run_retention_send_day(now=now) if mode == "SEND" else run_retention_preview_day(now=now)
        operational = result.get("operational")
        if operational is not None and operational.get("status") in {"BLOCKED", "DISPATCH_PREPARATION_BLOCKED"}:
            from app.warehouse.jobs.retention_preview_job import record_retention_block
            record_retention_block(now=now, mode=mode, reason=operational.get("reason") or operational["status"])
        if operational is not None:
            logger.info("%s operational_status=%s audit_id=%s reason=%s", job_key,
                        operational.get("status"), operational.get("audit_id", operational.get("mandate_id")),
                        operational.get("reason"))
        if result["status"] in {"OFF", "NOT_DUE", "PREVIEW_DAY_COMPLETED", "SEND_DAY_COMPLETED"}:
            _mark_job_as_completed(job_key, now.date())
            logger.info("%s status=%s", job_key, result["status"])
            return
        logger.info("%s preview operativo o seguimiento pendiente", job_key)
    except RetentionPreviewBlocked as exc:
        db.session.rollback()
        logger.info("%s diferido: %s", job_key, str(exc))
    except Exception as exc:
        db.session.rollback()
        logger.error("%s bloqueado: %s", job_key, type(exc).__name__)
    _schedule_retry(job_key=job_key, business_date=now.date(), now=now,
                    retry_minutes=30, reason="retention_preview_not_ready")



def _run_pass_conversion_preview_if_due(now: datetime) -> None:
    mode = os.getenv("PASS_CONVERSION_IVENTAS_MODE", "OFF").strip().upper()
    if mode not in {"PREVIEW", "SEND"}:
        return
    now = now.astimezone(ZoneInfo("America/Tijuana"))
    job_key = "pass_conversion_iventas_" + mode.lower()
    key = _job_date_key(job_key, now.date())
    if (now.weekday() != 1 or key in _COMPLETED_BY_JOB_AND_DATE
            or now < _scheduled_datetime(now=now, hour_env="PASS_CONVERSION_RUN_HOUR",
                                         minute_env="PASS_CONVERSION_RUN_MINUTE",
                                         default_hour=10, default_minute=0)
            or (key in _NEXT_RETRY_BY_JOB_AND_DATE and now < _NEXT_RETRY_BY_JOB_AND_DATE[key])):
        return
    if get_secondary_job_block_reason(now) is not None:
        return
    from app.warehouse.jobs.pass_conversion_preview_job import run_preview, record_block
    try:
        if mode == "SEND":
            from app.services.marketing_pass_conversion_dispatch import run_send
            result = run_send()
        else:
            result = run_preview(now=now)
        if result["status"] in {"PREVIEW_COMPLETED", "ALREADY_OBSERVED", "QUEUE_PHASE_FINISHED",
                                "PARTIAL_REVIEW", "MANDATE_EXISTS_REVIEW"}:
            _mark_job_as_completed(job_key, now.date())
            logger.info("%s status=%s audit_id=%s", job_key, result["status"], result.get("audit_id"))
            return
    except Exception as exc:
        db.session.rollback()
        logger.error("%s bloqueado: %s", job_key, type(exc).__name__)
        try:
            record_block(now=now,mode=mode,reason=str(exc))
        except Exception:
            db.session.rollback()
            logger.warning("%s no pudo registrar bloqueo", job_key)
    finally:
        db.session.remove()
    _schedule_retry(job_key=job_key, business_date=now.date(), now=now,
                    retry_minutes=30, reason="pass_conversion_preview_not_ready")


def _resolved_schedule_snapshot() -> dict:
    """Use the same flag/time resolvers used for real reports decisions."""
    now = _now_local()
    tz = now.tzinfo.key
    def schedule_hour(hour_key: str, minute_key: str, hour: int, minute: int) -> list[str]:
        resolved = _scheduled_datetime(
            now=now, hour_env=hour_key, minute_env=minute_key,
            default_hour=hour, default_minute=minute,
        )
        return [resolved.strftime("%H:%M")]
    def daily(prefix: str, key: str, hour: int, minute: int, flag: str):
        return schedule_spec(
            enabled=_env_bool(flag, False), timezone_name=tz,
            kind="DAILY_TIME", slots=schedule_hour(
                prefix + "_RUN_HOUR", prefix + "_RUN_MINUTE", hour, minute,
            ), conditional=True,
        )
    return {
        IVENTAS_ACTIVITY_JOB_KEY: schedule_spec(
            enabled=(
                _env_bool("IVENTAS_ACTIVITY_EXPORT_ENABLED", False)
                and _env_bool("IVENTAS_ACTIVITY_EMAIL_ENABLED", False)
            ),
            timezone_name=tz, kind="CONDITIONAL", conditional=True,
        ),
        "reports.attendance_daily_capture": daily(
            "ATTENDANCE_DAILY_CAPTURE", "", 6, 20, "ATTENDANCE_DAILY_CAPTURE_ENABLED",
        ),
        "reports.reactivation_sources_daily": daily(
            "REACTIVATION_SOURCES", "", 9, 0, "REACTIVATION_SOURCES_ENABLED",
        ),
        "reports.reactivation_outcomes_daily": daily(
            "REACTIVATION_OUTCOMES", "", 9, 15, "REACTIVATION_SOURCES_ENABLED",
        ),
        "reports.cobranza_recurrente_rechazados": daily(
            "COBRANZA_RECURRENTE", "", 8, 0, "COBRANZA_RECURRENTE_ENABLED",
        ),
        "reports.cobranza_iventas_multibranch": schedule_spec(
            enabled=(
                _env_bool("COBRANZA_IVENTAS_MULTI_BRANCH_ENABLED", False)
                and _env_bool("COBRANZA_RECURRENTE_ENABLED", False)
            ),
            timezone_name=tz, kind="DAILY_TIME",
            slots=schedule_hour(
                "COBRANZA_RECURRENTE_RUN_HOUR",
                "COBRANZA_RECURRENTE_RUN_MINUTE", 8, 0,
            ),
            conditional=True,
        ),
        "reports.churn_mensual_iventas": schedule_spec(
            enabled=os.getenv("CHURN_IVENTAS_MODE", "OFF").strip().upper() in {"PREVIEW", "SEND"},
            timezone_name="America/Tijuana", kind="CONDITIONAL", conditional=True,
        ),
        "reports.pass_conversion_iventas": schedule_spec(
            enabled=os.getenv("PASS_CONVERSION_IVENTAS_MODE", "OFF").strip().upper() == "PREVIEW"
            or (os.getenv("PASS_CONVERSION_IVENTAS_MODE", "OFF").strip().upper() == "SEND"
                and _env_bool("PASS_CONVERSION_SEND_ENABLED", False)),
            timezone_name="America/Tijuana", kind="CONDITIONAL", conditional=True,
            slots=schedule_hour("PASS_CONVERSION_RUN_HOUR", "PASS_CONVERSION_RUN_MINUTE", 10, 0),
        ),
        "reports.retention_iventas": schedule_spec(
            enabled=os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper() in {"PREVIEW", "SEND"},
            timezone_name="America/Tijuana",
            kind=("RETENTION_AUTO_SEND" if os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper() == "SEND"
                  and _env_bool("RETENTION_IVENTAS_DISPATCH_ENABLED", False)
                  and _env_bool("RETENTION_IVENTAS_AUTO_SEND_ENABLED", False) else "RETENTION_PREVIEW"),
            slots=schedule_hour("RETENTION_IVENTAS_RUN_HOUR", "RETENTION_IVENTAS_RUN_MINUTE", 10, 0),
            conditional=True,
        ),
        "reports.commercial_daily_reports": daily(
            "COMMERCIAL_DAILY_REPORTS", "", 1, 20,
            "COMMERCIAL_DAILY_REPORTS_ENABLED",
        ),
        "reports.reporte_direccion_daily_capture": schedule_spec(
            enabled=_env_bool("REPORTE_DIRECCION_DAILY_CAPTURE_ENABLED", False),
            timezone_name=tz, kind="NIGHTLY_WINDOW",
            conditional=True,
        ),
    }


def run_scheduler_loop() -> None:
    enabled = _env_bool("REPORTS_SCHEDULER_ENABLED", True)
    sleep_seconds = max(_env_int("REPORTS_SCHEDULER_SLEEP_SECONDS", 60), 10)

    logger.info(
        "reports-scheduler iniciado. enabled=%s sleep=%ss",
        enabled,
        sleep_seconds,
    )

    if not enabled:
        logger.info("REPORTS_SCHEDULER_ENABLED=false. Scheduler inactivo.")
        return

    while not _SHOULD_STOP:
        try:
            emit_worker_heartbeat(
                'reports-scheduler', poll_interval_seconds=sleep_seconds,
                schedules_provider=_resolved_schedule_snapshot,
            )
            now = _now_local()

            logger.info(
                "Ciclo activo. now=%s",
                now.isoformat(timespec="seconds"),
            )

            _run_reporte_direccion_daily_capture_if_due(
                now
            )
            _run_attendance_daily_capture_if_due(now)
            _run_reactivation_sources_if_due(now)
            _run_reactivation_outcomes_if_due(now)
            _run_cobranza_recurrente_if_due(now)
            _run_churn_monday_if_due(now)
            _run_retention_preview_if_due(now)
            _run_pass_conversion_preview_if_due(now)
            _run_commercial_daily_reports_if_due(now)
            _run_iventas_activity_if_due(now)

        except Exception:  # noqa: BLE001
            logger.exception("Error no controlado en ciclo de reports-scheduler.")
        finally:
            db.session.remove()

        time.sleep(sleep_seconds)

    logger.info("reports-scheduler detenido correctamente.")


def main() -> None:
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    app = create_app()

    with app.app_context():
        run_scheduler_loop()


if __name__ == "__main__":
    main()
