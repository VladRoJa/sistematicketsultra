"""Opt-in evidence gate for churn; no GASCA calls in the outbound worker."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import os
import re

from app.models.warehouse import (
    ContractPauseCaptureORM as Capture, WarehouseUploadORM as Upload,
    WarehouseAuditLogORM as Audit,
)
from app.services.marketing_contract_pause_preview import (
    identity_digest, normalize_pause_identity, pause_decision,
)

TZ = ZoneInfo("America/Tijuana")
POLICY = "gasca-pause-report-hold-v1"


class ContractPauseBlocked(ValueError):
    """Non-PII operational reason."""


@dataclass(frozen=True)
class PauseSettings:
    mode: str
    history_start: date


def pause_settings(day: date, *, mode_env: str = "CHURN_CONTRACT_PAUSE_MODE") -> PauseSettings | None:
    mode = os.getenv(mode_env, "OFF").strip().upper()
    if mode == "OFF":
        return None
    try:
        start = date.fromisoformat(os.environ["CONTRACT_PAUSE_HISTORY_START"])
    except (ValueError, KeyError):
        raise ContractPauseBlocked("CONTRACT_PAUSE_RANGE_UNCONFIGURED") from None
    if mode not in {"PREVIEW", "ENFORCE"} or start > day:
        raise ContractPauseBlocked("CONTRACT_PAUSE_CONFIG_INVALID")
    # Business rule: the latest valid report is authoritative for suppression.
    # This is not a certification of the actual contract lifecycle or coverage.
    return PauseSettings(mode, start)


@dataclass(frozen=True, repr=False)
class PauseEvidence:
    capture_id: int
    raw_sha256: str
    identity_sha256: str
    member_ids: frozenset[str]

    def binding(self, settings: PauseSettings) -> dict:
        return {
            "policy": POLICY, "mode": settings.mode, "capture_id": self.capture_id,
            "raw_sha256": self.raw_sha256, "identity_sha256": self.identity_sha256,
            "history_start": settings.history_start.isoformat(),
        }


def _latest_capture(*, session, days):
    return session.query(Capture).filter(Capture.date_to.in_(days)).order_by(
        Capture.date_to.desc(), Capture.captured_at.desc(), Capture.id.desc()).first()


def load_pause_evidence(*, settings: PauseSettings, now: datetime, max_age_minutes: int | None,
                        actor_id: int, session, allow_previous_day: bool = False) -> PauseEvidence:
    """Without max_age_minutes, validity depends only on the accepted report dates."""
    day = now.astimezone(TZ).date()
    days = (day, day - timedelta(days=1)) if allow_previous_day else (day,)
    snapshot = _latest_capture(session=session, days=days)
    if snapshot is None:
        raise ContractPauseBlocked("CONTRACT_PAUSE_CAPTURE_MISSING")
    at = snapshot.captured_at
    if (at is None or at.utcoffset() is None or snapshot.date_to not in days
            or at.astimezone(TZ).date() != snapshot.date_to or at > now
            or (max_age_minutes is not None and now - at > timedelta(minutes=max_age_minutes))
            or snapshot.date_from != settings.history_start or snapshot.actor_id != actor_id):
        raise ContractPauseBlocked("CONTRACT_PAUSE_CAPTURE_STALE_OR_SCOPE_CHANGED")
    ids = snapshot.member_ids
    if (not isinstance(ids, list) or not ids or any(
            not isinstance(v, str) or normalize_pause_identity(v) != v for v in ids)
            or ids != sorted(set(ids)) or len(ids) != snapshot.member_count
            or snapshot.row_count < snapshot.member_count
            or identity_digest(ids) != snapshot.identity_sha256
            or not re.fullmatch(r"[0-9a-f]{64}", snapshot.raw_sha256 or "")):
        raise ContractPauseBlocked("CONTRACT_PAUSE_IDENTITY_EVIDENCE_INVALID")
    upload = session.get(Upload, snapshot.warehouse_upload_id)
    if (upload is None or upload.status != "ACTIVE" or upload.source_file_deleted_at is not None
            or upload.report_type is None or upload.report_type.key != "contratos_pausados"
            or upload.source is None or upload.source.key != "gasca"
            or upload.date_from != snapshot.date_from or upload.date_to != snapshot.date_to
            or upload.file_hash_sha256 != snapshot.raw_sha256):
        raise ContractPauseBlocked("CONTRACT_PAUSE_RAW_EVIDENCE_INVALID")
    # The audit is atomically appended with the structured snapshot.
    audits = session.query(Audit).filter(
        Audit.upload_id == upload.id, Audit.action == "CONTRACT_PAUSE_CAPTURED",
        Audit.details["capture_id"].as_integer() == snapshot.id,
    ).all()
    expected = {
        "capture_id": snapshot.id, "sha256": snapshot.raw_sha256,
        "identity_sha256": snapshot.identity_sha256, "date_from": snapshot.date_from.isoformat(),
        "date_to": snapshot.date_to.isoformat(), "row_count": snapshot.row_count,
        "unique_member_count": snapshot.member_count, "capture_kind": "GASCA_PAUSE_EVENTS",
        "current_state_certified": False,
    }
    if (len(audits) != 1 or audits[0].performed_by_user_id != actor_id
            or any((audits[0].details or {}).get(k) != v for k, v in expected.items())):
        raise ContractPauseBlocked("CONTRACT_PAUSE_AUDIT_INVALID")
    return PauseEvidence(snapshot.id, snapshot.raw_sha256, snapshot.identity_sha256, frozenset(ids))


def refresh_pause_evidence(*, settings: PauseSettings, day: date, actor_id: int, session):
    """Scheduler only; failure propagates and prevents a protected run."""
    from app.warehouse.services.gasca_single_report_runner_impl import capture_gasca_contract_pauses
    from app.warehouse.services.contratos_pausados_storage import persist_contract_pause_capture
    session.rollback()  # Source work occurs outside any open read transaction.
    try:
        capture = capture_gasca_contract_pauses(date_from=settings.history_start, date_to=day)
        saved = persist_contract_pause_capture(capture, actor_id=actor_id)
        session.expire_all()
    except Exception:
        session.rollback()
        raise ContractPauseBlocked("CONTRACT_PAUSE_REFRESH_FAILED") from None
    return saved["capture_id"]


def assert_pause_binding(*, settings: PauseSettings, evidence: PauseEvidence,
                         binding: dict, member_ids) -> None:
    if evidence.binding(settings) != binding:
        raise ContractPauseBlocked("CONTRACT_PAUSE_EVIDENCE_CHANGED")
    if settings.mode != "ENFORCE":
        raise ContractPauseBlocked("CONTRACT_PAUSE_PREVIEW_CANNOT_SEND")
    if any(pause_decision(member, evidence.member_ids) != "NOT_REPORTED" for member in member_ids):
        raise ContractPauseBlocked("CONTRACT_PAUSE_AUDIENCE_CHANGED")
