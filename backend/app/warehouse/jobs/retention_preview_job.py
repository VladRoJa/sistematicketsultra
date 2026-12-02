"""Opt-in retention detection, followups and independently gated dispatch."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import os

from app.extensions import db
from app.models.marketing import MarketingRetentionPreviewRunORM as Run
from app.models.warehouse import WarehouseAuditLogORM as Audit
from app.services.marketing_retention_campaign_plan import campaign_plan, _scope
from app.services.marketing_retention_preview_service import _lock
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
    return _configured_start_actor()


def _configured_start_actor():
    try:
        start = date.fromisoformat(os.environ["RETENTION_IVENTAS_START_CUTOFF"])
        actor = int(os.environ["RETENTION_IVENTAS_OPERATOR_ID"])
    except (ValueError, KeyError):
        raise RetentionPreviewBlocked("CONFIG_INCOMPLETE") from None
    if actor <= 0 or not is_detection_cutoff(start):
        raise RetentionPreviewBlocked("CONFIG_INVALID")
    return start, actor


from app.services.marketing_retention_sequence import (
    OPERATIONAL_PREVIEW_ACTION as AUDIT_ACTION, SCHEDULER_BLOCK_ACTION as BLOCK_ACTION,
    JOB_KEY,
)


def record_retention_block(*, now, mode, reason):
    """Persist only aggregate evidence of a blocked dispatch/preview attempt."""
    import re
    start, actor = _configured_start_actor()
    day = now.astimezone(TIJUANA).date()
    cutoff = day - timedelta(days=1)
    while not is_detection_cutoff(cutoff):
        cutoff -= timedelta(days=1)
    if cutoff < start or (day - cutoff).days > 2:
        return
    # No arbitrary exception strings, identities, source rows or credentials.
    code = reason if isinstance(reason, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", reason) else "RETENTION_ATTEMPT_BLOCKED"
    details = {"job_key": JOB_KEY, "source": "reports_scheduler",
               "mode": mode, "business_date": day.isoformat(), "cutoff_date": cutoff.isoformat(),
               "status": "BLOCKED", "reason": code}
    session = db.session
    session.rollback()
    _lock(cutoff)
    prior = session.query(Audit).filter(
        Audit.action == BLOCK_ACTION,
        Audit.details["business_date"].as_string() == day.isoformat(),
        Audit.details["mode"].as_string() == mode,
    ).order_by(Audit.id.desc()).first()
    if not prior or prior.details != details:
        session.add(Audit(action=BLOCK_ACTION, performed_by_user_id=actor, details=details))
        session.commit()
    else:
        session.rollback()


def run_operational_preview(*, cutoff: date, actor: int, now: datetime) -> dict:
    """Durable aggregate rehearsal, once per detection cutoff.

    Missing current sources can be retried in the existing PREVIEW window.
    Consent, template or budget blockers are recorded, never authorized.
    The historical cohort/followup evidence remains unchanged.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise RetentionPreviewBlocked("CLOCK_INVALID")
    day = now.astimezone(TIJUANA).date()
    if not is_detection_cutoff(cutoff) or not 1 <= (day-cutoff).days <= 2:
        raise RetentionPreviewBlocked("LIVE_PREVIEW_WINDOW_EXPIRED")
    scope = _scope(actor)
    active = db.session
    _lock(cutoff)
    run = active.query(Run).filter_by(cutoff_date=cutoff).first()
    if not run or set(run.evidence["branch_ids"]) != set(scope.allowed_branch_ids):
        raise RetentionPreviewBlocked("FROZEN_COHORT_MISSING_OR_SCOPE_MISMATCH")
    previous = active.query(Audit).filter(
        Audit.action == AUDIT_ACTION,
        Audit.details["run_id"].as_integer() == int(run.id),
        Audit.details["mode"].as_string() == "PREVIEW",
    ).first()
    if previous:
        ident = int(previous.id)
        active.rollback()
        return {"status": "ALREADY_OBSERVED", "audit_id": ident,
                "provider_requests": 0, "send_authorized": False}
    plan = campaign_plan(cutoff=cutoff, actor_id=actor, live=True, operational=True, now=now)
    if plan["run_id"] != run.id or plan["send_authorized"] or plan["campaigns_created"] or plan["provider_requests"]:
        raise RetentionPreviewBlocked("OPERATIONAL_PREVIEW_CONTRACT_INVALID")
    summary = plan["operational"]
    if any(summary[k] for k in ("campaigns_created", "reservations_created", "jobs_enqueued",
                               "provider_requests", "send_authorized")):
        raise RetentionPreviewBlocked("OPERATIONAL_PREVIEW_CONTRACT_INVALID")
    # Explicit aggregate-only audit contract. No identity/phone/name, raw
    # importer rows or synthetic dispatch approval/quote fingerprint.
    groups = [
        {k: r[k] for k in ("branch_id", "branch", "stage", "template_id", "template_name",
                           "status", "operational_status", "potential_recipients",
                           "maximum_estimated_usd", "capacity") if k in r}
        for r in plan["branches"]
    ]
    record = Audit(
        action=AUDIT_ACTION, performed_by_user_id=actor,
        details={"source": "reports_scheduler", "job_key": "reports.retention_iventas",
                 "mode": "PREVIEW", "status": "OPERATIONAL_PREVIEW_COMPLETED",
                 "run_id": int(run.id), "business_date": day.isoformat(),
                 "cutoff_date": cutoff.isoformat(), "evaluated_at": now.isoformat(),
                 "sources": plan["current_sources"], "candidate_count": plan["candidate_count"],
                 "potential_recipients": plan["potential_recipients"],
                 "excluded": plan["excluded"], "groups": groups, "summary": summary,
                 "send_authorized": False},
    )
    active.add(record)
    active.flush()
    ident = int(record.id)
    active.commit()
    return {"status": "OPERATIONAL_PREVIEW_COMPLETED", "audit_id": ident,
            "summary": summary, "provider_requests": 0, "send_authorized": False}


def run_retention_preview_day(*, now: datetime | None = None) -> dict:
    settings = preview_settings()
    if settings is None:
        return {"status": "OFF", "provider_requests": 0, "send_authorized": False}
    return _run_day(settings=settings, now=now, execute=False)


def run_retention_send_day(*, now: datetime | None = None) -> dict:
    """Scheduled SEND is opt-in and never catches up an old send."""
    if os.getenv("RETENTION_IVENTAS_MODE", "OFF").strip().upper() != "SEND":
        raise RetentionPreviewBlocked("RETENTION_SEND_SWITCH_OFF")
    enabled = (os.getenv("RETENTION_IVENTAS_AUTO_SEND_ENABLED", "false").strip().lower() == "true"
               and os.getenv("RETENTION_IVENTAS_DISPATCH_ENABLED", "false").strip().lower() == "true")
    return _run_day(settings=_configured_start_actor(), now=now, execute=enabled)


def _run_day(*, settings, now, execute):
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
    operational = None
    # Never plan a stale campaign merely because an older cohort was missed.
    if cutoff >= start and (closed == cutoff if execute else 0 <= (closed-cutoff).days <= 1):
        if detection and detection["status"] == "BLOCKED":
            operational = {"status": "BLOCKED", "reason": "DETECTION_NOT_READY"}
        else:
            try:
                if execute:
                    from app.services.marketing_retention_dispatch_service import run_dispatch
                    operational = run_dispatch(cutoff=cutoff, actor=actor, execute=True)
                else:
                    operational = run_operational_preview(cutoff=cutoff, actor=actor, now=at)
            except RetentionPreviewBlocked as exc:
                db.session.rollback()
                operational = {"status": "BLOCKED", "reason": str(exc)}
            except Exception as exc:
                db.session.rollback()
                operational = {"status": "BLOCKED", "reason": type(exc).__name__}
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
    blocked = ((detection is not None and detection["status"] == "BLOCKED")
               or (operational is not None and operational["status"] in {"BLOCKED", "DISPATCH_PREPARATION_BLOCKED"})
               or any(o["status"] == "BLOCKED" for o in outcomes))
    status = "FOLLOWUP_PENDING" if blocked else ("SEND_DAY_COMPLETED" if execute else "PREVIEW_DAY_COMPLETED")
    return {"status": status, "detection": detection, "operational": operational, "outcomes": outcomes,
            "provider_requests": 0, "send_authorized": bool(execute and operational and operational.get("send_authorized"))}
