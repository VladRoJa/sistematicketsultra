"""Churn operational prerequisites shared by scheduler and the provider worker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import os
import re
from zoneinfo import ZoneInfo
from typing import Any

from app.models.warehouse import (
    SociosVencidosSnapshotORM as ExpiredSnapshot,
    WarehouseAuditLogORM as Audit,
    SociosVencidosCarteraORM as Episode,
    SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
)
from app.services.automation_control.cobranza_multibranch_observation_service import (
    read_multibranch_day, JOB_KEY as DEPENDENCY_KEY,
)
from app.services.marketing_campaign_v2_dispatch_branch_service import CampaignV2DispatchBranchResolver
from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY
from app.warehouse.services.socios_vencidos_churn_range import (
    CHURN_REFRESH_TRIGGER, churn_request_metadata,
)

TIJUANA = ZoneInfo("America/Tijuana")
STAGES = frozenset(f"{s}{i}" for s in "AB" for i in range(1, 5))


class ChurnOperationalBlocked(ValueError):
    """Safe, non-PII operational reason."""


@dataclass(frozen=True)
class ChurnSettings:
    mode: str
    start_date: date
    actor_id: int
    branches: tuple[str, ...]
    template_ids: dict[str, int]
    max_age_minutes: int
    cadence: str
    pilot_limit: int = 0
    pilot_active_id: int = 0
    pilot_expired_ids: tuple[int, ...] = ()


def churn_settings(day: date) -> ChurnSettings | None:
    mode = os.getenv("CHURN_IVENTAS_MODE", "OFF").strip().upper()
    pilot = os.getenv("CHURN_IVENTAS_PILOT_DATE", "") == day.isoformat() and day.weekday() != 0
    if mode == "OFF" or (day.weekday() != 0 and not pilot):
        return None
    if pilot and mode != "PREVIEW":
        raise ChurnOperationalBlocked("PILOT_REQUIRES_PREVIEW")
    try:
        start = date.fromisoformat(os.environ["CHURN_IVENTAS_START_DATE"])
        actor = int(os.environ["CHURN_IVENTAS_OPERATOR_ID"])
        branches = tuple(v.strip() for v in os.environ["CHURN_IVENTAS_BRANCH_KEYS"].split(","))
        templates = json.loads(os.environ.get("CHURN_IVENTAS_TEMPLATE_IDS", "{}"))
        age = int(os.environ.get("CHURN_IVENTAS_MAX_SOURCE_AGE_MINUTES", "120"))
        dependency = os.environ["CHURN_IVENTAS_DEPENDENCY"]
        cadence = os.environ["CHURN_IVENTAS_CADENCE"]
        limit = int(os.environ["CHURN_IVENTAS_PILOT_MAX_RECIPIENTS"]) if pilot else 0
        active_id = int(os.environ["CHURN_IVENTAS_PILOT_ACTIVE_SNAPSHOT_ID"]) if pilot else 0
        expired_ids = tuple(int(v) for v in os.environ["CHURN_IVENTAS_PILOT_EXPIRED_SNAPSHOT_IDS"].split(",")) if pilot else ()
    except (ValueError, KeyError, TypeError):
        raise ChurnOperationalBlocked("CONFIG_INCOMPLETE") from None
    if (mode not in {"PREVIEW", "SEND"} or start.weekday() != 0 or actor <= 0
            or not 1 <= len(branches) <= 100 or len(set(branches)) != len(branches)
            or any(not re.fullmatch(r"[A-Z0-9_]{1,100}", b) for b in branches)
            or not isinstance(templates, dict) or set(templates) - STAGES
            or any(type(v) is not int or v <= 0 for v in templates.values())
            or len(set(templates.values())) != len(templates)
            or (mode == "SEND" and set(templates) != STAGES)
            or dependency != DEPENDENCY_KEY or cadence != CADENCE_LAST_MONDAY
            or not 15 <= age <= 240):
        raise ChurnOperationalBlocked("CONFIG_INVALID")
    if pilot:
        if (not 1 <= limit <= 1000 or active_id <= 0 or not expired_ids
                or any(v <= 0 for v in expired_ids) or len(set(expired_ids)) != len(expired_ids)
                or set(templates) != STAGES):
            raise ChurnOperationalBlocked("PILOT_CONFIG_INVALID")
        return ChurnSettings("SEND", start, actor, branches, templates, age, cadence,
                             limit, active_id, expired_ids)
    if day < start:
        return None
    return ChurnSettings(mode, start, actor, branches, templates, age, cadence)


def require_pilot_sources(settings: ChurnSettings, sources: dict) -> None:
    if settings.pilot_limit and (
        sources.get("current_active_snapshot_id") != settings.pilot_active_id
        or tuple(sources.get("fresh_expired_snapshot_ids") or ()) != settings.pilot_expired_ids
    ):
        raise ChurnOperationalBlocked("PILOT_APPROVED_SOURCES_CHANGED")


def dependency_ready_branches(*, day: date, settings: ChurnSettings, session: Any) -> set[str]:
    result = read_multibranch_day(day, session=session)
    if not result or result["business_date"] != day.isoformat() or result["evidence_truncated"]:
        raise ChurnOperationalBlocked("COLLECTION_EVIDENCE_MISSING")
    counts = result["counts"]
    if (not counts.get("branches_expected") or counts.get("branches_missing") != 0
            or counts.get("branches_pending") != 0
            or counts["branches_expected"] != counts["branches_observed"]):
        raise ChurnOperationalBlocked("COLLECTION_NOT_TERMINAL")
    by_branch = {v["branch"]: v for v in result["branches"]}
    if not set(settings.branches).issubset(by_branch):
        raise ChurnOperationalBlocked("COLLECTION_ROSTER_MISMATCH")
    # Only unequivocal branch-level provider acceptance permits churn.
    return {b for b in settings.branches if by_branch[b]["status"] == "SUBMITTED"}


def _fresh(value: datetime, now: datetime, age: int) -> bool:
    return bool(value and value.tzinfo is not None and value.utcoffset() is not None
                and value.astimezone(TIJUANA).date() == now.astimezone(TIJUANA).date()
                and timedelta(0) <= now - value <= timedelta(minutes=age))


def monthly_expired_windows(day: date) -> tuple[tuple[date, date], ...]:
    """Disjoint inclusive ranges anchored to day one; never exceed seven days."""
    start = day.replace(day=1)
    windows = []
    while start <= day:
        end = min(start + timedelta(days=6), day)
        windows.append((start, end))
        start = end + timedelta(days=1)
    return tuple(windows)


def fresh_expired_window(*, start: date, end: date, now: datetime,
                         max_age_minutes: int, session: Any):
    snapshot = session.query(ExpiredSnapshot).filter(
        ExpiredSnapshot.report_type_key == "socios_vencidos",
        ExpiredSnapshot.row_storage_mode == "CARTERA_ONLY",
        ExpiredSnapshot.date_from == start,
        ExpiredSnapshot.date_to == end,
    ).order_by(ExpiredSnapshot.captured_at.desc(), ExpiredSnapshot.id.desc()).first()
    if (snapshot is None or not _fresh(snapshot.captured_at, now, max_age_minutes)
            or snapshot.row_count_rejected != 0 or snapshot.row_count_valid <= 0):
        raise ChurnOperationalBlocked(f"MONTHLY_EXPIRED_REFRESH_REQUIRED {start}..{end}")
    audit = session.query(Audit).filter(
        Audit.upload_id == snapshot.warehouse_upload_id, Audit.action == "UPLOAD",
    ).order_by(Audit.id.asc()).first()
    details = (audit.details or {}) if audit is not None else {}
    expected = {
        "trigger_source": CHURN_REFRESH_TRIGGER,
        "report_type_key": "socios_vencidos",
        "upload_origin": "internal_pipeline", "source_key": "gasca",
        "date_from": start.isoformat(), "date_to": end.isoformat(),
        **churn_request_metadata(start, end),
    }
    if any(details.get(key) != value for key, value in expected.items()):
        raise ChurnOperationalBlocked(f"MONTHLY_EXPIRED_REFRESH_REQUIRED {start}..{end} provenance")
    rows = session.query(Episode.sucursal_key, Episode.id).filter(
        Episode.last_source_snapshot_id == snapshot.id,
        Episode.fecha_vencimiento_date.between(start, end),
    ).all()
    if len(rows) != snapshot.row_count_valid:
        raise ChurnOperationalBlocked(
            f"MONTHLY_EXPIRED_OBSERVATIONS_INCOMPLETE {start}..{end} "
            f"snapshot={snapshot.id} expected={snapshot.row_count_valid} observed_in_range={len(rows)}"
        )
    return int(snapshot.id), {r[0] for r in rows}


def fresh_monthly_snapshots(*, now: datetime, max_age_minutes: int, session: Any):
    day = now.astimezone(TIJUANA).date()
    ids, branches = [], set()
    for start, end in monthly_expired_windows(day):
        snapshot_id, covered = fresh_expired_window(
            start=start, end=end, now=now, max_age_minutes=max_age_minutes, session=session,
        )
        ids.append(snapshot_id)
        branches.update(covered)
    return ids, branches


def fresh_current_active_snapshot(*, now: datetime, settings: ChurnSettings, session: Any):
    day = now.astimezone(TIJUANA).date()
    current = session.query(ActiveSnapshot).filter(
        ActiveSnapshot.report_type_key == "socios_activos",
        ActiveSnapshot.snapshot_kind == "daily",
        ActiveSnapshot.is_canonical.is_(True), ActiveSnapshot.cutoff_date == day,
    ).order_by(ActiveSnapshot.captured_at.desc(), ActiveSnapshot.id.desc()).first()
    if (current is None or current.row_count_rejected != 0 or current.row_count_valid <= 0
            or not _fresh(current.captured_at, now, settings.max_age_minutes)):
        raise ChurnOperationalBlocked("CURRENT_ACTIVE_REFRESH_REQUIRED")
    return current


def verified_source_branches(*, now: datetime, settings: ChurnSettings,
                             session: Any, sources: dict) -> set[str]:
    day = now.astimezone(TIJUANA).date()
    snapshot_ids, expired_branches = fresh_monthly_snapshots(
        now=now, max_age_minutes=settings.max_age_minutes, session=session,
    )
    if sources.get("fresh_expired_snapshot_ids") != snapshot_ids:
        raise ChurnOperationalBlocked("MONTHLY_EXPIRED_SNAPSHOT_CHANGED")
    current = fresh_current_active_snapshot(now=now, settings=settings, session=session)
    if current.id != sources.get("current_active_snapshot_id"):
        raise ChurnOperationalBlocked("CURRENT_ACTIVE_SNAPSHOT_CHANGED")
    resolver = CampaignV2DispatchBranchResolver(session=session)
    def canon(keys):
        return {v.sucursal_canon for key in keys if (v := resolver.resolve(key))}
    active_branches = session.query(ActiveRow.sucursal_raw).filter(
        ActiveRow.snapshot_id == current.id,
    ).distinct().all()
    return set(settings.branches) & canon(expired_branches) & canon(r[0] for r in active_branches)
