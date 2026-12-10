#   backend\app\warehouse\scheduler\track_scheduler_worker.py


from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta
from zoneinfo import ZoneInfo

from app import create_app, db
from app.services.automation_control.effective_schedule_service import schedule_spec
from app.services.automation_control.worker_health_service import emit_worker_heartbeat
from app.warehouse.services.track_monthly_target_refresh_service import (
    process_next_monthly_targets_refresh,
)
from app.warehouse.services.track_daily_pipeline_service import (
    run_requested_track_canonical_close,
    run_track_daily_pipeline_for_date,
)
from app.warehouse.services.track_daily_version_service import (
    claim_next_pending_track_canonical_close,
    get_current_track_daily_version,
    get_latest_track_canonical_close_version,
    request_track_canonical_close,
)
from app.warehouse.services.track_source_agregadoras_daily_service import (
    resolve_exact_agregadoras_snapshot_status_for_date,
)
from app.warehouse.services.agregadoras_consolidado_export_service import (
    AgregadorasConsolidadoError,
    AgregadorasTemplateMissingError,
    generate_agregadoras_consolidado,
)
from app.warehouse.jobs.agregadoras_consolidado_publisher import (
    AgregadorasConsolidadoPublishError,
    publish_agregadoras_consolidado_output,
)
from app.warehouse.services.track_venta_total_agg_service import (
    aggregate_missing_venta_total_month_closes,
)
from app.warehouse.services.warehouse_retention_service import (
    purge_venta_total_non_canonical_snapshots,
)

LOGGER = logging.getLogger(__name__)

TRACK_TIMEZONE = ZoneInfo("America/Tijuana")

DEFAULT_POLL_INTERVAL_SECONDS = 60
DEFAULT_PREVIEW_START_HOUR = 5
DEFAULT_PREVIEW_END_HOUR = 23
DEFAULT_NIGHTLY_BASE_HOUR = 0
DEFAULT_NIGHTLY_BASE_MINUTE = 15
DEFAULT_NIGHTLY_RETRY_HOUR = 0
DEFAULT_NIGHTLY_RETRY_MINUTE = 45
DEFAULT_CLOSE_LOOKBACK_DAYS = 7
DEFAULT_AUTO_CLOSE_MAX_ATTEMPTS = 2
DEFAULT_WAREHOUSE_RETENTION_HOUR = 1
DEFAULT_WAREHOUSE_RETENTION_MINUTE = 10
DEFAULT_WAREHOUSE_RETENTION_DAYS = 7
DEFAULT_WAREHOUSE_RETENTION_BATCH_LIMIT = 100
DEFAULT_WAREHOUSE_RETENTION_MAX_BATCHES = 20
DEFAULT_AGREGADORAS_EXPORT_CHECK_MINUTE_STEP = 5


@dataclass(frozen=True)
class TrackSchedulerDecision:
    action: str
    track_date: date
    reason: str


def _now_tijuana() -> datetime:
    return datetime.now(TRACK_TIMEZONE)


def _env_int(name: str, default: int) -> int:
    raw_value = os.getenv(name)

    if raw_value is None or raw_value.strip() == "":
        return default

    try:
        return int(raw_value)
    except ValueError:
        LOGGER.warning(
            "Valor inválido para %s=%r. Usando default=%s.",
            name,
            raw_value,
            default,
        )
        return default


def _is_top_of_hour(value: datetime) -> bool:
    return value.minute == 0


def _is_exact_minute(value: datetime, *, hour: int, minute: int) -> bool:
    return value.hour == hour and value.minute == minute


def _has_success_current_version(*, track_date: date, version_type: str) -> bool:
    version = get_current_track_daily_version(
        track_date=track_date,
        version_type=version_type,
    )

    return bool(version and version.status == "success")


def _has_failed_current_version(*, track_date: date, version_type: str) -> bool:
    version = get_current_track_daily_version(
        track_date=track_date,
        version_type=version_type,
    )

    return bool(version and version.status == "failed")


def _is_close_check_minute(value: datetime) -> bool:
    return value.minute in {5, 20, 35, 50}


def _find_automatic_canonical_close_date(
    *,
    today: date,
    lookback_days: int,
) -> date | None:
    max_attempts = max(
        1,
        _env_int(
            "TRACK_AUTO_CLOSE_MAX_ATTEMPTS",
            DEFAULT_AUTO_CLOSE_MAX_ATTEMPTS,
        ),
    )

    for days_back in range(1, max(0, lookback_days) + 1):
        candidate_date = today - timedelta(days=days_back)

        if not _has_success_current_version(
            track_date=candidate_date,
            version_type="base_nocturna_canonica",
        ):
            continue

        if _has_success_current_version(
            track_date=candidate_date,
            version_type="cierre_canonico",
        ):
            continue

        latest_attempt = get_latest_track_canonical_close_version(
            track_date=candidate_date,
        )

        if latest_attempt is not None:
            if latest_attempt.status in {"pending", "running", "success"}:
                continue

            if latest_attempt.status == "failed":
                attempts_used = int(
                    latest_attempt.retry_count or 0
                ) + 1

                if attempts_used >= max_attempts:
                    continue

        readiness = (
            resolve_exact_agregadoras_snapshot_status_for_date(
                business_date=candidate_date,
            )
        )

        if not readiness.get("is_ready"):
            continue

        return candidate_date

    return None


def decide_track_scheduler_action(now_local: datetime) -> TrackSchedulerDecision | None:
    preview_start_hour = _env_int(
        "TRACK_PREVIEW_START_HOUR",
        DEFAULT_PREVIEW_START_HOUR,
    )
    preview_end_hour = _env_int(
        "TRACK_PREVIEW_END_HOUR",
        DEFAULT_PREVIEW_END_HOUR,
    )
    nightly_base_hour = _env_int(
        "TRACK_NIGHTLY_BASE_HOUR",
        DEFAULT_NIGHTLY_BASE_HOUR,
    )
    nightly_base_minute = _env_int(
        "TRACK_NIGHTLY_BASE_MINUTE",
        DEFAULT_NIGHTLY_BASE_MINUTE,
    )
    nightly_retry_hour = _env_int(
        "TRACK_NIGHTLY_RETRY_HOUR",
        DEFAULT_NIGHTLY_RETRY_HOUR,
    )
    nightly_retry_minute = _env_int(
        "TRACK_NIGHTLY_RETRY_MINUTE",
        DEFAULT_NIGHTLY_RETRY_MINUTE,
    )

    today = now_local.date()

    if (
        preview_start_hour <= now_local.hour <= preview_end_hour
        and _is_top_of_hour(now_local)
    ):
        return TrackSchedulerDecision(
            action="preview_operativo",
            track_date=today,
            reason="hourly_preview_window",
        )

    if _is_exact_minute(
        now_local,
        hour=nightly_base_hour,
        minute=nightly_base_minute,
    ):
        # The 00:15 D+1 capture closes the FULL previous business day,
        # including sales registered between 23:30 and 23:59.
        return TrackSchedulerDecision(
            action="base_nocturna_canonica",
            track_date=today - timedelta(days=1),
            reason="nightly_base_window",
        )

    if _is_exact_minute(
        now_local,
        hour=nightly_retry_hour,
        minute=nightly_retry_minute,
    ):
        previous_day = today - timedelta(days=1)

        if _has_failed_current_version(
            track_date=previous_day,
            version_type="base_nocturna_canonica",
        ) and not _has_success_current_version(
            track_date=previous_day,
            version_type="base_nocturna_canonica",
        ):
            return TrackSchedulerDecision(
                action="base_nocturna_retry",
                track_date=previous_day,
                reason="nightly_base_retry_after_failure",
            )

    if _is_close_check_minute(now_local):
        close_lookback_days = max(
            0,
            _env_int(
                "TRACK_CLOSE_LOOKBACK_DAYS",
                DEFAULT_CLOSE_LOOKBACK_DAYS,
            ),
        )

        pending_close_date = (
            _find_automatic_canonical_close_date(
                today=today,
                lookback_days=close_lookback_days,
            )
        )

        if pending_close_date is not None:
            return TrackSchedulerDecision(
                action="request_cierre_canonico",
                track_date=pending_close_date,
                reason=(
                    "exact_agregadoras_available_for_closed_day"
                ),
            )

    return None


def execute_track_scheduler_decision(decision: TrackSchedulerDecision) -> dict:
    LOGGER.info(
        "Ejecutando decisión scheduler Track: action=%s track_date=%s reason=%s",
        decision.action,
        decision.track_date.isoformat(),
        decision.reason,
    )

    if decision.action == "preview_operativo":
        return run_track_daily_pipeline_for_date(
            business_date=decision.track_date,
            generation_mode="manual_preview",
            requested_by="track_scheduler",
            trigger_source="scheduler_hourly_preview",
        )

    if decision.action == "base_nocturna_canonica":
        return run_track_daily_pipeline_for_date(
            business_date=decision.track_date,
            generation_mode="official_closed_day",
            requested_by="track_scheduler",
            trigger_source="scheduler_nightly_base",
        )

    if decision.action == "base_nocturna_retry":
        return run_track_daily_pipeline_for_date(
            business_date=decision.track_date,
            generation_mode="official_closed_day",
            requested_by="track_scheduler",
            trigger_source="scheduler_nightly_retry",
        )

    if decision.action == "request_cierre_canonico":
        request_version = request_track_canonical_close(
            track_date=decision.track_date,
            requested_by="track_scheduler",
            trigger_source="scheduler_auto_canonical_close",
            auto_commit=True,
        )

        return {
            "status": "accepted",
            "track_date": decision.track_date.isoformat(),
            "track_daily_version": {
                "id": request_version.id,
                "version_type": request_version.version_type,
                "status": request_version.status,
                "is_current": bool(request_version.is_current),
                "base_version_id": request_version.base_version_id,
                "retry_count": int(
                    request_version.retry_count or 0
                ),
            },
        }

    raise RuntimeError(f"Acción scheduler no soportada: {decision.action!r}")


def execute_pending_track_canonical_close_request() -> dict | None:
    """
    Reclama y ejecuta como máximo una solicitud explícita pendiente.

    La selección/claim ocurre en track_daily_version_service con
    FOR UPDATE SKIP LOCKED. El trabajo largo recibe el version_id
    persistido y nunca selecciona fechas históricas por su cuenta.
    """
    request_version = claim_next_pending_track_canonical_close(
        auto_commit=True,
    )

    if request_version is None:
        return None

    request_version_id = int(request_version.id)
    request_track_date = request_version.track_date

    LOGGER.info(
        "Track scheduler reclamó cierre canónico manual: "
        "version_id=%s track_date=%s requested_by=%s",
        request_version_id,
        request_track_date.isoformat(),
        request_version.requested_by,
    )

    return run_requested_track_canonical_close(
        track_daily_version_id=request_version_id,
    )

def execute_warehouse_retention() -> dict:
    retention_days = _env_int(
        "WAREHOUSE_RETENTION_DAYS",
        DEFAULT_WAREHOUSE_RETENTION_DAYS,
    )
    batch_limit = _env_int(
        "WAREHOUSE_RETENTION_BATCH_LIMIT",
        DEFAULT_WAREHOUSE_RETENTION_BATCH_LIMIT,
    )
    max_batches = _env_int(
        "WAREHOUSE_RETENTION_MAX_BATCHES",
        DEFAULT_WAREHOUSE_RETENTION_MAX_BATCHES,
    )

    LOGGER.info(
        "Ejecutando retención Warehouse: report_type=venta_total retention_days=%s batch_limit=%s max_batches=%s",
        retention_days,
        batch_limit,
        max_batches,
    )

    result = purge_venta_total_non_canonical_snapshots(
        retention_days=retention_days,
        batch_limit=batch_limit,
        max_batches=max_batches,
        dry_run=False,
    )

    LOGGER.info(
        "Retención Warehouse terminó: report_type=%s deleted_snapshots=%s deleted_rows=%s batches=%s cutoff_date=%s",
        result.get("report_type_key"),
        result.get("deleted_snapshots"),
        result.get("deleted_rows"),
        result.get("batches"),
        result.get("cutoff_date"),
    )

    return result

def execute_agregadoras_consolidado_export() -> dict:
    export_result = generate_agregadoras_consolidado()

    publication_result = publish_agregadoras_consolidado_output(
        file_path=export_result["output_path"],
        cutoff_date=export_result["cutoff_date"],
        download_filename=export_result.get("download_filename"),
    )

    return {
        "export": export_result,
        "publication": publication_result,
    }


def _agregadoras_export_check_key(
    now_local: datetime,
) -> str | None:
    step = max(
        1,
        _env_int(
            "AGREGADORAS_EXPORT_CHECK_MINUTE_STEP",
            DEFAULT_AGREGADORAS_EXPORT_CHECK_MINUTE_STEP,
        ),
    )

    if now_local.minute % step != 0:
        return None

    return now_local.strftime("%Y-%m-%dT%H:%M")


def _should_run_warehouse_retention(
    *,
    now_local: datetime,
    last_run_date: date | None,
) -> bool:
    retention_hour = _env_int(
        "WAREHOUSE_RETENTION_HOUR",
        DEFAULT_WAREHOUSE_RETENTION_HOUR,
    )
    retention_minute = _env_int(
        "WAREHOUSE_RETENTION_MINUTE",
        DEFAULT_WAREHOUSE_RETENTION_MINUTE,
    )

    return (
        _is_exact_minute(
            now_local,
            hour=retention_hour,
            minute=retention_minute,
        )
        and last_run_date != now_local.date()
    )



def _resolved_schedule_snapshot() -> dict:
    """Current worker-local resolver inputs, not a guarantee of job execution."""
    start = _env_int("TRACK_PREVIEW_START_HOUR", DEFAULT_PREVIEW_START_HOUR)
    end = _env_int("TRACK_PREVIEW_END_HOUR", DEFAULT_PREVIEW_END_HOUR)
    if not 0 <= start <= end <= 23:
        raise ValueError("Invalid Track preview window")
    def at(h, m):
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError("Invalid Track scheduled time")
        return f"{h:02d}:{m:02d}"
    base = at(
        _env_int("TRACK_NIGHTLY_BASE_HOUR", DEFAULT_NIGHTLY_BASE_HOUR),
        _env_int("TRACK_NIGHTLY_BASE_MINUTE", DEFAULT_NIGHTLY_BASE_MINUTE),
    )
    retry = at(
        _env_int("TRACK_NIGHTLY_RETRY_HOUR", DEFAULT_NIGHTLY_RETRY_HOUR),
        _env_int("TRACK_NIGHTLY_RETRY_MINUTE", DEFAULT_NIGHTLY_RETRY_MINUTE),
    )
    retention = at(
        _env_int("WAREHOUSE_RETENTION_HOUR", DEFAULT_WAREHOUSE_RETENTION_HOUR),
        _env_int("WAREHOUSE_RETENTION_MINUTE", DEFAULT_WAREHOUSE_RETENTION_MINUTE),
    )
    step = max(1, _env_int(
        "AGREGADORAS_EXPORT_CHECK_MINUTE_STEP",
        DEFAULT_AGREGADORAS_EXPORT_CHECK_MINUTE_STEP,
    ))
    tz = TRACK_TIMEZONE.key
    return {
        "track.preview_operativo": schedule_spec(
            enabled=True, timezone_name=tz, kind="HOURLY_WINDOW",
            slots=[at(hour, 0) for hour in range(start, end + 1)],
            conditional=False,
        ),
        "track.base_nocturna_canonica": schedule_spec(
            enabled=True, timezone_name=tz, kind="DAILY_TIME",
            slots=[base], conditional=False,
        ),
        "track.base_nocturna_retry": schedule_spec(
            enabled=True, timezone_name=tz, kind="DAILY_TIME",
            slots=[retry], conditional=True,
        ),
        "track.request_cierre_canonico": schedule_spec(
            enabled=True, timezone_name=tz, kind="CONDITIONAL",
            conditional=True,
        ),
        "track.pending_manual_canonical_close": schedule_spec(
            enabled=True, timezone_name=tz, kind="PENDING_REQUEST",
            conditional=True,
        ),
        "track.agregadoras_consolidado_export": schedule_spec(
            enabled=True, timezone_name=tz, kind="INTERVAL_CHECK",
            interval_seconds=step * 60 if step <= 60 else None,
            conditional=True,
        ),
        "track.warehouse_retention": schedule_spec(
            enabled=True, timezone_name=tz, kind="DAILY_TIME",
            slots=[retention], conditional=True,
        ),
    }


def _should_run_forecast_history_recovery(
    *, now_local: datetime, last_run_date: date | None,
) -> bool:
    # Opt-in rollout; the historical backfill is never run inside a web request.
    enabled = os.getenv("TRACK_FORECAST_MONTH_CLOSE_AGG_ENABLED", "").strip().lower() in {
        "1", "true", "yes", "on",
    }
    # Start at local noon, or the first free cycle after noon.
    return enabled and now_local.hour >= 12 and last_run_date != now_local.date()


def run_scheduler_loop() -> None:
    poll_interval_seconds = _env_int(
        "TRACK_SCHEDULER_POLL_INTERVAL_SECONDS",
        DEFAULT_POLL_INTERVAL_SECONDS,
    )

    LOGGER.info(
        "Track scheduler iniciado. timezone=%s poll_interval_seconds=%s",
        TRACK_TIMEZONE.key,
        poll_interval_seconds,
    )

    app = create_app()
    last_warehouse_retention_run_date: date | None = None
    last_forecast_history_run_date: date | None = None
    last_agregadoras_export_check_key: str | None = None
    last_agregadoras_export_error: str | None = None

    with app.app_context():
        while True:
            try:
                emit_worker_heartbeat(
                    'track-scheduler',
                    poll_interval_seconds=poll_interval_seconds,
                    schedules_provider=_resolved_schedule_snapshot,
                )
                now_local = _now_tijuana()
                decision = decide_track_scheduler_action(now_local)

                if decision is not None:
                    try:
                        result = execute_track_scheduler_decision(decision)
                        LOGGER.info(
                            "Track scheduler terminó action=%s track_date=%s result_status=%s",
                            decision.action,
                            decision.track_date.isoformat(),
                            result.get("status") if isinstance(result, dict) else None,
                        )
                    except Exception:
                        LOGGER.exception(
                            "Track scheduler falló action=%s track_date=%s",
                            decision.action,
                            decision.track_date.isoformat(),
                        )
                agregadoras_check_key = _agregadoras_export_check_key(
                    now_local
                )
                if (
                    agregadoras_check_key is not None
                    and agregadoras_check_key
                    != last_agregadoras_export_check_key
                ):
                    last_agregadoras_export_check_key = (
                        agregadoras_check_key
                    )

                    try:
                        agregadoras_result = (
                            execute_agregadoras_consolidado_export()
                        )
                        export_result = agregadoras_result["export"]
                        publication_result = (
                            agregadoras_result["publication"]
                        )
                        last_agregadoras_export_error = None

                        if export_result.get("status") == "generated":
                            LOGGER.info(
                                "Consolidado agregadoras generado: "
                                "cutoff_date=%s wellhub_rows=%s "
                                "totalpass_rows=%s size_bytes=%s",
                                export_result.get("cutoff_date"),
                                export_result.get("wellhub_rows_added"),
                                export_result.get("totalpass_rows_added"),
                                export_result.get("file_size_bytes"),
                            )

                        LOGGER.info(
                            "Consolidado agregadoras publicado en Nube: "
                            "cutoff_date=%s action=%s "
                            "warehouse_upload_id=%s document_id=%s",
                            export_result.get("cutoff_date"),
                            publication_result.get("action"),
                            publication_result.get(
                                "warehouse_upload_id"
                            ),
                            publication_result.get("document_id")
                            or (
                                publication_result.get("publication")
                                or {}
                            ).get("document_id"),
                        )
                    except AgregadorasTemplateMissingError as exc:
                        error_key = f"template_missing:{exc}"
                        if error_key != last_agregadoras_export_error:
                            LOGGER.info(
                                "Consolidado agregadoras pendiente: %s",
                                exc,
                            )
                        last_agregadoras_export_error = error_key
                    except AgregadorasConsolidadoError as exc:
                        error_key = str(exc)
                        if error_key != last_agregadoras_export_error:
                            LOGGER.warning(
                                "No se actualizó consolidado agregadoras: %s",
                                exc,
                            )
                        last_agregadoras_export_error = error_key
                    except AgregadorasConsolidadoPublishError as exc:
                        error_key = f"publish:{exc}"
                        if error_key != last_agregadoras_export_error:
                            LOGGER.warning(
                                "Consolidado generado pero no publicado "
                                "en Nube: %s",
                                exc,
                            )
                        last_agregadoras_export_error = error_key
                    except Exception:
                        LOGGER.exception(
                            "Fallo inesperado generando consolidado "
                            "de agregadoras."
                        )

                if _should_run_warehouse_retention(
                    now_local=now_local,
                    last_run_date=(
                        last_warehouse_retention_run_date
                    ),
                ):
                    try:
                        execute_warehouse_retention()
                        last_warehouse_retention_run_date = (
                            now_local.date()
                        )
                    except Exception:
                        LOGGER.exception(
                            "Retención Warehouse falló "
                            "para fecha local=%s",
                            now_local.date().isoformat(),
                        )

                if decision is None:
                    try:
                        close_result = (
                            execute_pending_track_canonical_close_request()
                        )

                        if close_result is not None:
                            LOGGER.info(
                                "Track scheduler terminó cierre canónico "
                                "manual: version_id=%s track_date=%s "
                                "result_status=%s",
                                (
                                    close_result.get(
                                        "track_daily_version",
                                        {},
                                    ).get("id")
                                    if isinstance(close_result, dict)
                                    else None
                                ),
                                (
                                    close_result.get("track_date")
                                    if isinstance(close_result, dict)
                                    else None
                                ),
                                (
                                    close_result.get("status")
                                    if isinstance(close_result, dict)
                                    else None
                                ),
                            )
                    except Exception:
                        LOGGER.exception(
                            "Track scheduler falló procesando "
                            "solicitud manual de cierre canónico."
                        )

                if decision is None and _should_run_forecast_history_recovery(
                    now_local=now_local, last_run_date=last_forecast_history_run_date,
                ):
                    last_forecast_history_run_date = now_local.date()
                    try:
                        # Clear the previous read transaction; work is bounded to one closure.
                        db.session.remove()
                        result = aggregate_missing_venta_total_month_closes(
                            before_date=now_local.date(), limit=1, dry_run=False,
                        )
                        LOGGER.info("Track forecast historical close recovery: %s", result)
                    except Exception:
                        LOGGER.exception("Track forecast historical close recovery failed")
                    finally:
                        db.session.remove()

                if decision is None:
                    try:
                        target_result = process_next_monthly_targets_refresh()
                        if target_result is not None:
                            LOGGER.info(
                                "Track metas republicadas: %s", target_result
                            )
                    except Exception:
                        LOGGER.exception(
                            "Track scheduler falló republicando metas mensuales."
                        )

            finally:
                db.session.remove()

            time.sleep(poll_interval_seconds)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_scheduler_loop()