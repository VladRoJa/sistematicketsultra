"""Opt-in PREVIEW cadence. Deliberately no SEND mode."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os

from app.extensions import db
from app.models.marketing import MarketingRetentionPreviewRunORM as Run
from app.services.marketing_retention_preview_service import (
    HORIZONS, TIJUANA, RetentionPreviewBlocked, evaluate_followup,
    is_detection_cutoff, preview_retention,
)


def preview_settings():
    mode = os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper()
    if mode == "OFF":
        return None
    if mode != "PREVIEW":
        raise RetentionPreviewBlocked("ONLY_PREVIEW_SUPPORTED")
    try:
        start = date.fromisoformat(os.environ["RETENTION_IVENTAS_START_CUTOFF"])
        actor = int(os.environ["RETENTION_IVENTAS_OPERATOR_ID"])
    except (ValueError, KeyError):
        raise RetentionPreviewBlocked("CONFIG_INCOMPLETE") from None
    if actor <= 0 or not is_detection_cutoff(start):
        raise RetentionPreviewBlocked("CONFIG_INVALID")
    return start, actor


def run_retention_preview_day(*, now: datetime | None = None) -> dict:
    settings = preview_settings()
    if settings is None:
        return {"status": "OFF", "provider_requests": 0, "send_authorized": False}
    start, actor = settings
    at = now or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise RetentionPreviewBlocked("CLOCK_INVALID")
    closed = at.astimezone(TIJUANA).date() - timedelta(days=1)
    if closed < start:
        return {"status": "NOT_DUE", "provider_requests": 0, "send_authorized": False}
    # Catch up only the most recent scheduled cut; older missed cuts require
    # explicit historical preview, never a silent series of queued campaigns.
    cutoff = closed
    while not is_detection_cutoff(cutoff):
        cutoff -= timedelta(days=1)
    detection = None
    if cutoff >= start:
        try:
            detection = preview_retention(cutoff=cutoff, actor_id=actor, persist=True, now=at)
        except RetentionPreviewBlocked as exc:
            db.session.rollback()
            detection = {"status": "BLOCKED", "reason": str(exc)}
    # Snapshot pending work before commit/rollback boundaries inside service.
    runs = db.session.query(Run).filter(
        Run.cutoff_date >= start, Run.cutoff_date <= closed - timedelta(days=min(HORIZONS)),
        Run.cutoff_date >= closed - timedelta(days=60),
    ).order_by(Run.cutoff_date).all()
    pending = [(r.cutoff_date, h) for r in runs for h in HORIZONS
               if r.cutoff_date + timedelta(days=h) <= closed and str(h) not in r.followups]
    db.session.rollback()
    outcomes = []
    for day, horizon in pending:
        try:
            result = evaluate_followup(cutoff=day, horizon=horizon, actor_id=actor, now=at)
            outcomes.append({"cutoff_date": day.isoformat(), "horizon": horizon, "status": result["status"]})
        except RetentionPreviewBlocked as exc:
            db.session.rollback()
            outcomes.append({"cutoff_date": day.isoformat(), "horizon": horizon, "status": "BLOCKED",
                             "reason": str(exc)})
    blocked = (detection is not None and detection["status"] == "BLOCKED") or any(o["status"] == "BLOCKED" for o in outcomes)
    return {"status": "FOLLOWUP_PENDING" if blocked else "PREVIEW_DAY_COMPLETED",
            "detection": detection, "outcomes": outcomes,
            "provider_requests": 0, "send_authorized": False}
