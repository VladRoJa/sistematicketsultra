"""Vista diaria de evidencia real, sin asignar corridas a slots no persistidos."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.models.attendance import WarehouseAttendanceRunORM
from app.models.marketing import MarketingIventasSyncRunORM, MarketingMetaSyncRunORM
from app.models.routine_control import RoutineControlPipelineRunORM
from app.models.rpa import GascaSmsRequestORM
from app.models.warehouse import TrackDailyVersionORM, WarehouseAuditLogORM
from app.services.automation_control.cobranza_multibranch_observation_service import (
    JOB_KEY as MULTIBRANCH_JOB_KEY, _read_day,
)
from app.services.automation_control.job_catalog import IVENTAS_ACTIVITY_JOB_KEY, get_job_catalog
from app.services.automation_control.churn_observation_service import JOB_KEY as CHURN_JOB_KEY, churn_day_runs
from app.services.automation_control.retention_observation_service import JOB_KEY as RETENTION_JOB_KEY, retention_day_runs
from app.services.automation_control.pass_conversion_observation_service import JOB_KEY as PASS_CONVERSION_JOB_KEY, pass_conversion_day_runs
from app.services.automation_control.job_read_service import (
    _filter_reports_completion, _serialize_reports_completion,
    _filter_iventas_activity, _serialize_iventas_activity, has_completion_marker_source,
    _filter_routine_scheduler, _serialize_routine_pipeline_run,
    _serialize_attendance_run, _serialize_sync_run, _serialize_track_run,
    _serialize_gasca_sms_request,
)

LOCAL_TZ = ZoneInfo("America/Tijuana")
# Inventario de referencia solamente: NO es configuración efectiva.
_REFERENCE = {
    "marketing.iventas_sync": ("08:20", "12:20", "16:20", "20:20"),
    "marketing.meta_sync": ("08:20", "12:20", "16:20", "20:20"),
    "track.preview_operativo": tuple(f"{hour:02d}:00" for hour in range(5, 24)),
    "track.base_nocturna_canonica": ("00:15",),
    "reports.attendance_daily_capture": ("06:20",),
    "reports.reactivation_sources_daily": ("09:00",),
    "reports.reactivation_outcomes_daily": ("09:15",),
    "reports.cobranza_recurrente_rechazados": ("08:00",),
    # No tiene slot independiente: se ejecuta después de descargar el reporte Gasca.
    "reports.cobranza_iventas_multibranch": (),
    "routine_control.scheduled_pipeline": ("09:20", "13:20", "17:20", "21:20"),
}
_TRIGGERS = {
    "track.preview_operativo": "scheduler_hourly_preview",
    "track.base_nocturna_canonica": "scheduler_nightly_base",
}
_MODELS = {
    "marketing.iventas_sync": MarketingIventasSyncRunORM,
    "gasca.sms_dispatch": GascaSmsRequestORM,
    "marketing.meta_sync": MarketingMetaSyncRunORM,
    "track.preview_operativo": TrackDailyVersionORM,
    "track.base_nocturna_canonica": TrackDailyVersionORM,
    "reports.attendance_daily_capture": WarehouseAttendanceRunORM,
    "reports.reactivation_sources_daily": WarehouseAuditLogORM,
    "reports.reactivation_outcomes_daily": WarehouseAuditLogORM,
    "reports.cobranza_recurrente_rechazados": WarehouseAuditLogORM,
    "reports.commercial_daily_reports": WarehouseAuditLogORM,
    IVENTAS_ACTIVITY_JOB_KEY: WarehouseAuditLogORM,
    "routine_control.scheduled_pipeline": RoutineControlPipelineRunORM,
}


def _local_start(value: datetime | None) -> datetime | None:
    if value is None or value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(LOCAL_TZ)


def _observations(job_key: str, day: date) -> list[dict]:
    if job_key == MULTIBRANCH_JOB_KEY:
        # Consultar la fecha solicitada, no una ventana de las últimas diez.
        run = _read_day(day.isoformat())
        if run is None or not run["observed_at_utc"]:
            return []
        stamp = datetime.fromisoformat(run["observed_at_utc"]).astimezone(LOCAL_TZ)
        return [{
            **run, "observed_hour": stamp.strftime("%H:00"),
            "observed_time": stamp.strftime("%H:%M"),
        }]
    if job_key == CHURN_JOB_KEY:
        return [{**run, "observed_hour":stamp.strftime("%H:00"), "observed_time":stamp.strftime("%H:%M")}
                for run in churn_day_runs(day) if run["observed_at_utc"]
                for stamp in [datetime.fromisoformat(run["observed_at_utc"]).astimezone(LOCAL_TZ)]]
    if job_key == RETENTION_JOB_KEY:
        return [{**run, "observed_hour":stamp.strftime("%H:00"), "observed_time":stamp.strftime("%H:%M")}
                for run in retention_day_runs(day) if run["observed_at_utc"]
                for stamp in [datetime.fromisoformat(run["observed_at_utc"]).astimezone(LOCAL_TZ)]]
    if job_key == PASS_CONVERSION_JOB_KEY:
        return [{**run, "observed_hour":stamp.strftime("%H:00"), "observed_time":stamp.strftime("%H:%M")}
                for run in pass_conversion_day_runs(day) if run["observed_at_utc"]
                for stamp in [datetime.fromisoformat(run["observed_at_utc"]).astimezone(LOCAL_TZ)]]
    model = _MODELS.get(job_key)
    if model is None:
        return []
    begin = datetime.combine(day, time.min, LOCAL_TZ).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time.min, LOCAL_TZ).astimezone(timezone.utc)
    stamp = (
        model.started_at
        if model in (MarketingIventasSyncRunORM, MarketingMetaSyncRunORM)
        else model.created_at if model in (
            WarehouseAuditLogORM, RoutineControlPipelineRunORM, GascaSmsRequestORM,
        )
        else model.started_at_utc
    )
    query = model.query.filter(stamp >= begin, stamp < end)
    if job_key == IVENTAS_ACTIVITY_JOB_KEY:
        query = _filter_iventas_activity(query)
    elif model is WarehouseAuditLogORM:
        query = _filter_reports_completion(
            query, job_key=job_key.removeprefix("reports."),
        )
    elif model is RoutineControlPipelineRunORM:
        query = _filter_routine_scheduler(query)
    elif model is TrackDailyVersionORM:
        query = query.filter(model.trigger_source == _TRIGGERS[job_key])
    elif model is WarehouseAttendanceRunORM:
        query = query.filter(model.trigger_source == "REPORTS_SCHEDULER")
    rows = query.order_by(stamp.desc(), model.id.desc()).limit(500).all()
    result = []
    for row in rows:
        local = _local_start(
            row.started_at if model in (
                MarketingIventasSyncRunORM, MarketingMetaSyncRunORM,
            ) else row.created_at if model in (
                WarehouseAuditLogORM, RoutineControlPipelineRunORM, GascaSmsRequestORM,
            )
            else row.started_at_utc
        )
        if local is None or local.date() != day:
            continue
        if job_key == IVENTAS_ACTIVITY_JOB_KEY:
            entry = _serialize_iventas_activity(row)
        elif model is WarehouseAuditLogORM:
            entry = _serialize_reports_completion(row)
        elif model is RoutineControlPipelineRunORM:
            entry = _serialize_routine_pipeline_run(row)
        elif model is GascaSmsRequestORM:
            entry = _serialize_gasca_sms_request(row)
        elif model is TrackDailyVersionORM:
            entry = _serialize_track_run(row)
        elif model is WarehouseAttendanceRunORM:
            entry = _serialize_attendance_run(row)
        else:
            entry = _serialize_sync_run(
                row, is_meta=job_key == "marketing.meta_sync",
            )
        entry["observed_hour"] = local.strftime("%H:00")
        entry["observed_time"] = local.strftime("%H:%M")
        result.append(entry)
    return result


def daily_timeline(day: date) -> dict:
    """Observaciones por hora local; NO infiere que un slot concreto se cumplió."""
    groups: dict[str, list] = {}
    for job in get_job_catalog():
        entries = _observations(job.key, day)
        by_hour: dict[str, list] = {}
        for entry in entries:
            by_hour.setdefault(entry["observed_hour"], []).append(entry)
        groups.setdefault(job.worker_key, []).append({
            "job_key": job.key,
            "label": job.label,
            "schedule_kind": job.schedule_kind,
            "reference_slots": list(_REFERENCE.get(job.key, ())),
            "schedule_verified": False,
            "observed": by_hour,
            "coverage": (
                "OBSERVED_RUNS" if job.key in {MULTIBRANCH_JOB_KEY, CHURN_JOB_KEY, RETENTION_JOB_KEY, PASS_CONVERSION_JOB_KEY}
                else "COMPLETION_MARKERS_ONLY" if has_completion_marker_source(job.key)
                else "OBSERVED_RUNS" if job.key in _MODELS
                else "NOT_INSTRUMENTED"
            ),
        })
    for worker in ("reports-scheduler", "routine-control-scheduler", "ticket-attachment-cleanup"):
        groups.setdefault(worker, [])
    return {"date": day.isoformat(), "timezone": str(LOCAL_TZ),
            "schedule_verified": False, "workers": [
                {"worker_key": worker, "jobs": jobs}
                for worker, jobs in groups.items()
            ]}
