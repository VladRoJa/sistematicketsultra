"""Read-only Control de Automatizaciones evidence for monthly churn."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Any

from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2ProviderCampaignORM as Batch,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingChurnContactORM as Contact,
)
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.warehouse import (
    WarehouseAuditLogORM as Audit, SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
)

JOB_KEY = "reports.churn_mensual_iventas"
ACTION = "CHURN_WEEKLY_RUN"


def _query(session):
    return session.query(Audit).filter(
        Audit.action == ACTION,
        Audit.details["source"].as_string() == "reports_scheduler",
        Audit.details["job_key"].as_string() == JOB_KEY,
    )


def _iso(value):
    return value.astimezone(timezone.utc).isoformat() if value and value.tzinfo else None


def _group(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[key(row)].append(row)
    return result


def _read_start(start, session) -> dict:
    from app.services.marketing_churn_contact_evidence import classify_cohort_evidence
    data = start.details or {}
    day = data.get("business_date")
    mode = data.get("mode")
    rows = _query(session).filter(
        Audit.details["start_run_id"].as_integer() == start.id,
        Audit.details["business_date"].as_string() == day,
        Audit.details["mode"].as_string() == mode,
    ).order_by(Audit.id).all()
    final = next((r for r in reversed(rows) if (r.details or {}).get("status") in
                  {"QUEUE_PHASE_FINISHED", "PREVIEW_COMPLETED"}), None)
    audit_cohorts = [r.details["cohort"] for r in rows
                     if (r.details or {}).get("status") == "COHORT"
                     and isinstance(r.details.get("cohort"), dict)]
    campaigns = session.query(Campaign).filter(
        Campaign.audience_definition_json["source_metadata"]["automation_job"].as_string() == JOB_KEY,
        Campaign.audience_definition_json["source_metadata"]["churn_sources"]["churn_run_id"].as_integer() == start.id,
    ).all() if mode == "SEND" else []
    ids = [c.id for c in campaigns]
    contacts = _group(session.query(Contact).filter(Contact.campaign_id.in_(ids)).all(), lambda r:r.campaign_id) if ids else {}
    recipients = _group(session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all(), lambda r:r.campaign_id) if ids else {}
    batches = _group(session.query(Batch).filter(Batch.campaign_v2_id.in_(ids)).all(), lambda r:r.campaign_v2_id) if ids else {}
    jobs = _group(session.query(Job).filter(Job.campaign_v2_id.in_(ids)).all(), lambda r:r.campaign_v2_id) if ids else {}
    stats = Counter()
    accepted = {}
    for campaign in campaigns:
        cid = campaign.id
        members = contacts.get(cid, [])
        evidence = classify_cohort_evidence(campaign=campaign, contacts=members,
                                            recipients=recipients.get(cid, []), batches=batches.get(cid, []))
        raw_jobs = jobs.get(cid, [])
        latest = max(raw_jobs, key=lambda j:j.id) if raw_jobs else None
        if evidence == "SUBMITTED":
            stats["cohorts_submitted"] += 1
            stats["recipients_submitted"] += len(members)
            stamp = batches[cid][0].submitted_at
            for member in members:
                accepted[member.member_id] = stamp
        elif evidence == "NOT_SENT":
            stats["cohorts_not_sent"] += 1
        elif latest and latest.status in {"QUEUED","RUNNING","STOP_REQUESTED"} and evidence == "LINKED":
            stats["cohorts_pending"] += 1
        else:
            stats["cohorts_review"] += 1
    stats["cohorts_frozen"] = len(campaigns)
    # A failed/skipped cohort without a frozen campaign remains visible.
    actual_ids = set(ids)
    stats["cohorts_blocked"] = sum(
        c.get("campaign_id") not in actual_ids and c.get("status") != "PREVIEW_READY"
        for c in audit_cohorts
    )
    stats["cohorts_preview_ready"] = sum(c.get("status") == "PREVIEW_READY" for c in audit_cohorts)
    # Current paid active status after provider acceptance, not causal attribution.
    if accepted:
        snap = session.query(ActiveSnapshot).filter(
            ActiveSnapshot.report_type_key == "socios_activos",
            ActiveSnapshot.snapshot_kind == "daily", ActiveSnapshot.is_canonical.is_(True),
            ActiveSnapshot.row_count_rejected == 0, ActiveSnapshot.row_count_valid > 0,
        ).order_by(ActiveSnapshot.cutoff_date.desc(), ActiveSnapshot.captured_at.desc(), ActiveSnapshot.id.desc()).first()
        if snap and snap.captured_at and snap.captured_at.tzinfo:
            eligible_ids = [k for k,v in accepted.items() if v and v.tzinfo and snap.captured_at > v]
            observed = set()
            for offset in range(0,len(eligible_ids),1000):
                observed.update(r[0] for r in session.query(ActiveRow.id_socio).filter(
                    ActiveRow.snapshot_id == snap.id,
                    ActiveRow.aplica_kpi.is_(True), ActiveRow.id_socio.in_(eligible_ids[offset:offset+1000]),
                ).all())
            stats["members_paid_active_after_acceptance"] = len(observed)
            stats["members_with_later_active_cut"] = len(eligible_ids)
    final_counts = (final.details or {}).get("counts", {}) if final else {}
    if mode == "PREVIEW":
        state = "COMPLETED" if final and not stats["cohorts_blocked"] and not final_counts.get("excluded_branch_recipients",0) else "PARTIAL"
    elif not final or stats["cohorts_review"] or stats["cohorts_blocked"] or stats["cohorts_not_sent"] or final_counts.get("excluded_branch_recipients",0):
        state = "PARTIAL"
    elif stats["cohorts_pending"]:
        state = "RUNNING"
    else:
        state = "COMPLETED"
    return {
        "run_id": int(start.id), "business_date": day, "status_raw": state,
        "started_at_utc": _iso(start.created_at),
        "finished_at_utc": None,
        "observed_at_utc": _iso((rows[-1] if rows else start).created_at),
        "evidence_type": "CHURN_PREVIEW_ONLY" if mode == "PREVIEW" else "CHURN_AUDIT_AND_PROVIDER_JOBS",
        "is_canonical": None, "is_current": None, "trigger_source": "reports_scheduler",
        "error_available": state == "PARTIAL",
        "counts": {**{k:v for k,v in final_counts.items() if k in {"potential","sequence_potential","excluded_branch_recipients","sequence_blocked_recipients","excluded_contract_pause_recipients","cohorts"} and type(v) is int}, **dict(stats)},
    }


def list_churn_runs(*, limit: int, offset: int) -> dict:
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise ValueError("Invalid churn run pagination")
    session = db.session
    starts = _query(session).filter(Audit.details["status"].as_string() == "STARTED").order_by(
        Audit.id.desc()).offset(offset).limit(limit+1).all()
    return {"coverage":"DOMAIN_RUNS", "rows":[_read_start(r,session) for r in starts[:limit]],
            "has_more":len(starts)>limit, "limit":limit, "offset":offset}


def churn_day_runs(day: date) -> list[dict]:
    session = db.session
    starts = _query(session).filter(Audit.details["status"].as_string() == "STARTED",
        Audit.details["business_date"].as_string() == day.isoformat()).order_by(Audit.id.desc()).all()
    return [_read_start(r,session) for r in starts]

def _diagnostic(run):
    return {"job_key":JOB_KEY,"run_id":run["run_id"],"business_date":run["business_date"],
            "status":run["status_raw"],"started_at_utc":run["started_at_utc"],
            "finished_at_utc":run["finished_at_utc"],"diagnostic_state":"STRUCTURED_COUNTERS_ONLY",
            "sanitized_message":"Churn: evidencia de cohortes, no entrega ni atribucion causal. Revisar bloqueos y Campaign V2.",
            "log_state":"LOG_NOT_AVAILABLE","log_lines":[],"truncated":False,
            "counts":run["counts"]}


def churn_run_diagnostic(run_id):
    start = _query(db.session).filter(Audit.id == run_id, Audit.details["status"].as_string() == "STARTED").first()
    return _diagnostic(_read_start(start,db.session)) if start else None


def churn_last_error(day=None):
    runs = churn_day_runs(day) if day is not None else list_churn_runs(limit=10,offset=0)["rows"]
    for run in runs:
        if run["status_raw"] == "PARTIAL":
            return {**_diagnostic(run),"failure_recency":"HISTORICAL_OR_ACTIVE_UNVERIFIED"}
    return {"job_key":JOB_KEY,"run_id":None,"business_date":day.isoformat() if day else None,
            "diagnostic_state":"LOG_NOT_AVAILABLE","sanitized_message":"No hay fallo observado en el alcance consultado.",
            "log_lines":[],"truncated":False}
