"""Monday churn orchestration. No direct provider HTTP, opt-in only."""
from __future__ import annotations

from collections import defaultdict, Counter
from datetime import datetime, timezone
import time
from typing import Any

from flask import current_app
from sqlalchemy import or_, text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.marketing import (
    MarketingChurnContactORM as Contact, MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
)
from app.models.user_model import UserORM
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as DispatchJob
from app.models.warehouse import WarehouseAuditLogORM as Audit
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_cobranza_send_service import enqueue_verified_campaign
from app.services.marketing_churn_campaign_service import (
    JOB_KEY, _freeze_verified_cohort, inspect_frozen_churn_preflight,
)
from app.services.marketing_churn_contact_evidence import reconcile_churn_campaign
from app.services.marketing_churn_operational_gates import (
    TIJUANA, ChurnOperationalBlocked, churn_settings, dependency_ready_branches,
    fresh_current_active_snapshot, verified_source_branches, fresh_monthly_snapshots, require_pilot_sources,
)
from app.services.marketing_churn_weekly_plan import evaluate_weekly_churn
from app.services.marketing_contract_pause_gate import (
    ContractPauseBlocked, pause_settings, refresh_pause_evidence, load_pause_evidence,
    assert_pause_binding,
)
from app.services.marketing_contract_pause_preview import pause_decision
from app.services.marketing_churn_template_plan import inspect_template_cohorts
from app.services.marketing_campaign_v2_dispatch_branch_service import CampaignV2DispatchBranchResolver
from app.warehouse.jobs.cobranza_iventas_auto_pilot import DISPATCH_FLAGS
from app.services.marketing_churn_source_refresh import refresh_monthly_expired_sources
from app.warehouse.services.socios_activos_sync_service import sync_socios_activos_daily

AUDIT_ACTION = "CHURN_WEEKLY_RUN"


def _audit_query(session, day, mode):
    return session.query(Audit).filter(
        Audit.action == AUDIT_ACTION,
        Audit.details["source"].as_string() == "reports_scheduler",
        Audit.details["job_key"].as_string() == JOB_KEY,
        Audit.details["business_date"].as_string() == day.isoformat(),
        Audit.details["mode"].as_string() == mode,
    )


def _audit(session, settings, day, status, **extra):
    record = Audit(action=AUDIT_ACTION, performed_by_user_id=settings.actor_id,
                   details={"source":"reports_scheduler", "job_key":JOB_KEY,
                            "business_date":day.isoformat(), "mode":settings.mode,
                            "status":status, **extra})
    session.add(record)
    session.flush()
    ident = int(record.id)
    session.commit()
    return ident


def _assert_empty_failed_pilot(session, settings, day, rows, retry_empty_run_id):
    """One explicit recovery of a fully rolled-back preparation; never retry uncertainty."""
    if not settings.pilot_limit or settings.mode != "SEND":
        raise ChurnOperationalBlocked("PILOT_RETRY_NOT_AUTHORIZED")
    starts = [r for r in rows if (r.details or {}).get("status") == "STARTED"]
    finals = [r for r in rows if (r.details or {}).get("status") == "QUEUE_PHASE_FINISHED"]
    cohorts = [r for r in rows if (r.details or {}).get("status") == "COHORT"]
    if (len(starts) != 1 or starts[0].id != retry_empty_run_id or len(finals) != 1
            or not cohorts or len(rows) != len(cohorts) + 2
            or any(r.performed_by_user_id != settings.actor_id for r in rows)):
        raise ChurnOperationalBlocked("PILOT_RETRY_EVIDENCE_INVALID")
    original = starts[0].details.get("sources") or {}
    final = finals[0].details
    if (type(original.get("pilot_limit")) is not int
            or not settings.pilot_limit <= original["pilot_limit"]
            or final.get("start_run_id") != retry_empty_run_id
            or final.get("sources") != original
            or final.get("cohort_status_counts") != {"REVIEW_REQUIRED": len(cohorts)}
            or (final.get("counts") or {}).get("cohorts") != len(cohorts)):
        raise ChurnOperationalBlocked("PILOT_RETRY_EVIDENCE_INVALID")
    keys = set()
    for row in cohorts:
        data = row.details
        cohort = data.get("cohort") or {}
        key = (cohort.get("branch"), cohort.get("stage"))
        if (data.get("start_run_id") != retry_empty_run_id
                or cohort.get("status") != "REVIEW_REQUIRED"
                or cohort.get("reason") != "IntegrityError"
                or "campaign_id" in cohort or "job_id" in cohort
                or key in keys or key[0] not in settings.branches or key[1] not in {"A1", "B1"}
                or type(cohort.get("recipients")) is not int or cohort["recipients"] <= 0):
            raise ChurnOperationalBlocked("PILOT_RETRY_EVIDENCE_INVALID")
        keys.add(key)
    if session.query(Contact.id).filter(Contact.business_date == day).first():
        raise ChurnOperationalBlocked("PILOT_RETRY_CONTACTS_EXIST")
    meta = Campaign.audience_definition_json["source_metadata"]
    if session.query(Campaign.id).filter(or_(
        Campaign.name.like(f"RECUPERACION CHURN - {day.isoformat()} - %"),
        meta["churn_sources"]["churn_run_id"].as_integer() == retry_empty_run_id,
        (meta["automation_job"].as_string() == JOB_KEY)
        & (meta["business_date"].as_string() == day.isoformat()),
    )).first():
        raise ChurnOperationalBlocked("PILOT_RETRY_CAMPAIGNS_EXIST")


def _claim_run(session, settings, day, sources, *, retry_empty_run_id=None):
    if session.get_bind().dialect.name != "postgresql":
        raise ChurnOperationalBlocked("POSTGRES_REQUIRED")
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"churn:{day.isoformat()}:{settings.mode}"})
    query = _audit_query(session, day, settings.mode)
    if retry_empty_run_id is not None:
        _assert_empty_failed_pilot(session, settings, day, query.order_by(Audit.id).all(),
                                   retry_empty_run_id)
        return _audit(session, settings, day, "STARTED", sources=sources,
                      recovered_from_run_id=retry_empty_run_id)
    if query.first():
        session.rollback()
        return None
    return _audit(session, settings, day, "STARTED", sources=sources)


def _require_actor(settings, session):
    try:
        access = resolve_marketing_access(session.get(UserORM, settings.actor_id))
    except Exception:
        raise ChurnOperationalBlocked("ACTOR_UNAUTHORIZED") from None
    if not all((access.is_global, access.can_manage_campaigns, access.can_preflight_campaigns,
                access.can_manage_dispatch_config, access.can_send_campaigns)):
        raise ChurnOperationalBlocked("ACTOR_UNAUTHORIZED")
    if settings.mode == "SEND" and not all(current_app.config.get(f) is True for f in DISPATCH_FLAGS):
        raise ChurnOperationalBlocked("CAMPAIGN_V2_SWITCHES_OFF")


def _reconcile_pending(session):
    ids = session.query(Contact.campaign_id).filter(
        Contact.status.in_(("LINKED", "REVIEW_REQUIRED")), Contact.campaign_id.isnot(None),
    ).distinct().all()
    for (campaign_id,) in ids:
        reconcile_churn_campaign(campaign_id=int(campaign_id), session=session)
        session.commit()


def _wait_for_dispatch_capacity(session, *, max_pending=20, timeout_seconds=300):
    """Backpressure BEFORE reservation/authorization; never wait in a DB transaction."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        pending = session.query(DispatchJob.id).filter(
            DispatchJob.status.in_(("QUEUED", "RUNNING", "STOP_REQUESTED")),
        ).count()
        session.rollback()
        if pending < max_pending:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(3)


def run_churn_monday(*, now: datetime | None = None, session: Any | None = None,
                     retry_empty_run_id: int | None = None) -> dict:
    """One logical run per Monday/mode. A crash after STARTED requires review.

    PREVIEW publishes aggregate evidence only (apart from source refresh and
    reconciliation). SEND requires explicit independent configuration, then uses
    standard V2 quota, approval, authorization and background jobs.
    """
    clock = (lambda: now) if now is not None else (lambda: datetime.now(timezone.utc))
    at = clock()
    day = at.astimezone(TIJUANA).date()
    settings = churn_settings(day)
    if settings is None:
        return {"status":"DISABLED_OR_NOT_DUE"}
    active = db.session if session is None else session
    _require_actor(settings, active)
    if retry_empty_run_id is not None:
        if not settings.pilot_limit or type(retry_empty_run_id) is not int or retry_empty_run_id <= 0:
            raise ChurnOperationalBlocked("PILOT_RETRY_NOT_AUTHORIZED")
        # Early read-only check; repeat under the claim lock before any freeze.
        _assert_empty_failed_pilot(active, settings, day,
            _audit_query(active, day, settings.mode).order_by(Audit.id).all(), retry_empty_run_id)
    elif _audit_query(active, day, settings.mode).first():
        return {"status":"ALREADY_OBSERVED"}
    ready = dependency_ready_branches(day=day, settings=settings, session=active)
    if not ready:
        return {"status":"COLLECTION_NO_ACCEPTED_BRANCHES"}
    if settings.pilot_limit:
        snapshot_ids, _ = fresh_monthly_snapshots(now=clock(), max_age_minutes=settings.max_age_minutes, session=active)
        if tuple(snapshot_ids) != settings.pilot_expired_ids:
            raise ChurnOperationalBlocked("PILOT_APPROVED_SOURCES_CHANGED")
    else:
        snapshot_ids = refresh_monthly_expired_sources(
            day=day, clock=clock, max_age_minutes=settings.max_age_minutes,
            session=active, requested_by="reports_scheduler",
        )
    if clock().astimezone(TIJUANA).date() != day:
        raise ChurnOperationalBlocked("MONDAY_WINDOW_CLOSED")
    try:
        fresh_current_active_snapshot(now=clock(), settings=settings, session=active)
    except ChurnOperationalBlocked:
        if settings.pilot_limit:
            raise
        active.rollback()
        sync_socios_activos_daily(business_date=day, requested_by="reports_scheduler")
        active.expire_all()
        fresh_current_active_snapshot(now=clock(), settings=settings, session=active)
    # Reconcile durable prior submissions before selecting a new contact.
    _reconcile_pending(active)
    pause_policy = pause_settings(day)
    pause_evidence = None
    if pause_policy is not None:
        if pause_policy.mode == "PREVIEW" and settings.mode != "PREVIEW":
            raise ContractPauseBlocked("CONTRACT_PAUSE_PREVIEW_CANNOT_SEND")
        if settings.pilot_limit:
            raise ContractPauseBlocked("CONTRACT_PAUSE_PILOT_REAPPROVAL_REQUIRED")
        capture_id = refresh_pause_evidence(settings=pause_policy, day=day,
                                            actor_id=settings.actor_id, session=active)
        pause_evidence = load_pause_evidence(settings=pause_policy, now=clock(),
            max_age_minutes=settings.max_age_minutes, actor_id=settings.actor_id, session=active)
        if pause_evidence.capture_id != capture_id:
            raise ContractPauseBlocked("CONTRACT_PAUSE_EVIDENCE_CHANGED")
    result, planned = evaluate_weekly_churn(
        business_date=day, date_to=day, cadence=settings.cadence,
        fresh_expired_snapshot_ids=snapshot_ids, session=active,
        pilot=bool(settings.pilot_limit),
    )
    sources = result["sources"]
    pause_counts = Counter()
    if pause_evidence is not None:
        sources = {**sources, "contract_pause": pause_evidence.binding(pause_policy)}
        remaining = []
        for entry in planned:
            reason = pause_decision(entry.candidate.member_id, pause_evidence.member_ids)
            if reason != "NOT_REPORTED":
                pause_counts[(entry.candidate.branch_key, reason)] += 1
            else:
                remaining.append(entry)
        planned = tuple(remaining)
    require_pilot_sources(settings, sources)
    if settings.pilot_limit:
        if result["potential"] > settings.pilot_limit:
            raise ChurnOperationalBlocked("PILOT_RECIPIENT_LIMIT_EXCEEDED")
        sources = {**sources, "pilot_limit": settings.pilot_limit}

    verified = verified_source_branches(now=clock(), settings=settings, session=active, sources=sources)
    resolver = CampaignV2DispatchBranchResolver(session=active)
    grouped = defaultdict(list)
    skipped = Counter()
    for item in planned:
        branch = resolver.resolve(item.candidate.branch_key)
        if not branch or branch.sucursal_canon not in ready & verified:
            skipped["BRANCH_SOURCE_OR_COLLECTION_BLOCKED"] += 1
            continue
        stage = f"{item.candidate.segment}{item.stage}"
        grouped[(branch.sucursal_canon, stage)].append(item)
    # Do not mix different raw branch identities into one frozen cohort.
    counts = defaultdict(dict)
    for (branch, stage), entries in grouped.items():
        counts[branch][stage] = len(entries)
    inspections = inspect_template_cohorts(cohorts=counts, template_ids=settings.template_ids, session=active)
    by_key = {(i["branch"],i["stage"]):i for i in inspections}
    if clock().astimezone(TIJUANA).date() != day:
        raise ChurnOperationalBlocked("MONDAY_WINDOW_CLOSED")
    run_id = (_claim_run(active, settings, day, sources, retry_empty_run_id=retry_empty_run_id)
              if retry_empty_run_id is not None else _claim_run(active, settings, day, sources))
    if run_id is None:
        return {"status":"ALREADY_OBSERVED"}
    entries = []
    pause_summary = [{"branch": branch, "reason": reason, "count": count}
                     for (branch, reason), count in sorted(pause_counts.items())]
    if pause_evidence is not None:
        _audit(active, settings, day, "CONTRACT_PAUSE_EXCLUSIONS", start_run_id=run_id,
               capture_id=pause_evidence.capture_id, exclusions=pause_summary)
    capacity_blocked = False
    for (branch, stage), items in sorted(grouped.items()):
        item = {"branch":branch, "stage":stage, "recipients":len(items)}
        raw_keys = {v.candidate.branch_key for v in items}
        check = by_key.get((branch, stage), {})
        if check.get("status") != "CATALOG_MATCH_PRECHECK_ONLY" or len(raw_keys) != 1:
            item["status"] = check.get("status", "TEMPLATE_OR_BRANCH_UNVERIFIED") if len(raw_keys)==1 else "BRANCH_ALIAS_CONFLICT"
        elif settings.mode == "PREVIEW":
            item["status"] = "PREVIEW_READY"
        else:
            try:
                if capacity_blocked or not _wait_for_dispatch_capacity(active):
                    capacity_blocked = True
                    raise ChurnOperationalBlocked("DISPATCH_QUEUE_CAPACITY_BLOCKED")
                if clock().astimezone(TIJUANA).date() != day or churn_settings(day) != settings:
                    raise ChurnOperationalBlocked("MONDAY_OR_CONFIG_CHANGED")
                if branch not in dependency_ready_branches(day=day, settings=settings, session=active):
                    raise ChurnOperationalBlocked("COLLECTION_CHANGED")
                if branch not in verified_source_branches(now=clock(), settings=settings, session=active, sources=sources):
                    raise ChurnOperationalBlocked("SOURCES_CHANGED")
                _require_actor(settings, active)
                if pause_settings(day) != pause_policy:
                    raise ContractPauseBlocked("CONTRACT_PAUSE_CONFIG_CHANGED")
                if pause_evidence is not None:
                    current_pause = load_pause_evidence(settings=pause_policy, now=clock(),
                        max_age_minutes=settings.max_age_minutes, actor_id=settings.actor_id, session=active)
                    assert_pause_binding(settings=pause_policy, evidence=current_pause,
                        binding=sources["contract_pause"],
                        member_ids=(entry.candidate.member_id for entry in items))
                frozen = _freeze_verified_cohort(
                    day=day, branch_key=next(iter(raw_keys)), canonical_branch=branch,
                    stage=stage, template_id=settings.template_ids[stage], planned=items,
                    sources={**sources, "churn_run_id":run_id}, actor_id=settings.actor_id, session=active,
                )
                campaign_id = frozen["campaign_id"]
                item["campaign_id"] = campaign_id
                quote = inspect_frozen_churn_preflight(campaign_id=campaign_id, session=active)
                if quote["status"] != "QUOTED_NOT_AUTHORIZED":
                    raise ChurnOperationalBlocked("PREFLIGHT_OR_QUOTE_BLOCKED")
                campaign = active.get(Campaign, campaign_id)
                recipients = active.query(Recipient.phone_mx10).filter(Recipient.campaign_id == campaign_id).all()
                queued = enqueue_verified_campaign(
                    campaign=campaign, campaign_id=campaign_id, actor_user_id=settings.actor_id,
                    allowed_sucursal_keys=[branch], session=active, expected_branch=branch,
                    expected_phones={r[0] for r in recipients},
                )
                item.update(status=queued["status"], job_id=queued["job_id"])
            except Exception as exc:
                active.rollback()
                item["status"] = "REVIEW_REQUIRED"
                item["reason"] = ("DISPATCH_QUEUE_CAPACITY_BLOCKED" if isinstance(exc, ChurnOperationalBlocked) and str(exc) == "DISPATCH_QUEUE_CAPACITY_BLOCKED" else type(exc).__name__)
                if isinstance(exc, IntegrityError):
                    # Only catalog identifiers / SQLSTATE, never SQL, parameters or row contents.
                    diag = getattr(exc.orig, "diag", None)
                    constraint = getattr(diag, "constraint_name", None)
                    if constraint and constraint in {
                        "ck_churn_contact_monday", "ck_churn_contact_schedule",
                        "ck_churn_contact_stage", "ck_churn_contact_status",
                        "ck_churn_contact_submitted_link", "uq_churn_contact_day_member",
                        "uq_churn_contact_recipient",
                    }:
                        item["constraint"] = constraint
                    sqlstate = getattr(exc.orig, "pgcode", None)
                    if sqlstate in {"23502", "23503", "23505", "23514"}:
                        item["sqlstate"] = sqlstate
        entries.append(item)
        # Append durable cohort evidence even if a later cohort crashes.
        _audit(active, settings, day, "COHORT", start_run_id=run_id, cohort=item)
    totals = dict(Counter(v["status"] for v in entries))
    state = "PREVIEW_COMPLETED" if settings.mode == "PREVIEW" else "QUEUE_PHASE_FINISHED"
    _audit(active, settings, day, state, start_run_id=run_id, sources=sources,
           counts={"potential":result["potential"], "sequence_potential":result["sequence_potential"],
                   **({"excluded_contract_pause_recipients":sum(pause_counts.values())}
                      if pause_evidence is not None else {}),
                   "excluded_branch_recipients":sum(skipped.values()),
                   "sequence_blocked_recipients":sum(result.get("sequence_blocked",{}).values()), "cohorts":len(entries)},
           cohort_status_counts=totals)
    return {"status":state,"cohorts":len(entries),"cohort_status_counts":totals,
            **({"contract_pause_exclusions": pause_summary,
                "excluded_contract_pause_recipients": sum(pause_counts.values())}
               if pause_evidence is not None else {})}
