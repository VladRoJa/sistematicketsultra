"""Monday churn orchestration. No direct provider HTTP, opt-in only."""
from __future__ import annotations

from collections import defaultdict, Counter
from datetime import datetime, timezone
from typing import Any

from flask import current_app
from sqlalchemy import text

from app.extensions import db
from app.models.marketing import (
    MarketingChurnContactORM as Contact, MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
)
from app.models.user_model import UserORM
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


def _claim_run(session, settings, day, sources):
    if session.get_bind().dialect.name != "postgresql":
        raise ChurnOperationalBlocked("POSTGRES_REQUIRED")
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"churn:{day.isoformat()}:{settings.mode}"})
    if _audit_query(session, day, settings.mode).first():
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


def run_churn_monday(*, now: datetime | None = None, session: Any | None = None) -> dict:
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
    if _audit_query(active, day, settings.mode).first():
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
    result, planned = evaluate_weekly_churn(
        business_date=day, date_to=day, cadence=settings.cadence,
        fresh_expired_snapshot_ids=snapshot_ids, session=active,
        pilot=bool(settings.pilot_limit),
    )
    sources = result["sources"]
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
    run_id = _claim_run(active, settings, day, sources)
    if run_id is None:
        return {"status":"ALREADY_OBSERVED"}
    entries = []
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
                if clock().astimezone(TIJUANA).date() != day or churn_settings(day) != settings:
                    raise ChurnOperationalBlocked("MONDAY_OR_CONFIG_CHANGED")
                if branch not in dependency_ready_branches(day=day, settings=settings, session=active):
                    raise ChurnOperationalBlocked("COLLECTION_CHANGED")
                if branch not in verified_source_branches(now=clock(), settings=settings, session=active, sources=sources):
                    raise ChurnOperationalBlocked("SOURCES_CHANGED")
                _require_actor(settings, active)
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
                item["reason"] = type(exc).__name__
        entries.append(item)
        # Append durable cohort evidence even if a later cohort crashes.
        _audit(active, settings, day, "COHORT", start_run_id=run_id, cohort=item)
    totals = dict(Counter(v["status"] for v in entries))
    state = "PREVIEW_COMPLETED" if settings.mode == "PREVIEW" else "QUEUE_PHASE_FINISHED"
    _audit(active, settings, day, state, start_run_id=run_id, sources=sources,
           counts={"potential":result["potential"], "sequence_potential":result["sequence_potential"],
                   "excluded_branch_recipients":sum(skipped.values()),
                   "sequence_blocked_recipients":sum(result.get("sequence_blocked",{}).values()), "cohorts":len(entries)},
           cohort_status_counts=totals)
    return {"status":state,"cohorts":len(entries),"cohort_status_counts":totals}
