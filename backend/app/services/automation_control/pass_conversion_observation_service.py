"""Aggregate pass conversion run evidence: no phone, message or provider payloads."""
from collections import Counter, defaultdict
from datetime import date, timezone
from sqlalchemy import or_
from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign, MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Batch,
)
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.warehouse import WarehouseAuditLogORM as Audit
from app.services.marketing_pass_conversion_history import JOB_KEY, classify_campaign

_PENDING={"QUEUED","RUNNING","STOP_REQUESTED"}

def _iso(value):
    return value.astimezone(timezone.utc).isoformat() if value and value.tzinfo else None

def _mandate_counts(row,session):
    data=row.details or {}
    groups=data.get("groups") or []
    meta=Campaign.audience_definition_json["source_metadata"]
    campaigns=session.query(Campaign).filter(
        meta["automation_job"].as_string()==JOB_KEY,
        meta["pass_conversion_mandate_id"].as_integer()==row.id).all()
    ids=[c.id for c in campaigns]
    recipients,batches,jobs=defaultdict(list),defaultdict(list),defaultdict(list)
    if ids:
        for r in session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all():
            recipients[r.campaign_id].append(r)
        for b in session.query(Batch).filter(Batch.campaign_v2_id.in_(ids)).all():
            batches[b.campaign_v2_id].append(b)
        for j in session.query(Job).filter(Job.campaign_v2_id.in_(ids)).all():
            jobs[j.campaign_v2_id].append(j)
    by_name=defaultdict(list)
    for c in campaigns:
        by_name[c.name].append(c)
    counts=Counter(groups_expected=len(groups),potential_recipients=sum(g["count"] for g in groups))
    for group in groups:
        candidates=by_name[group["name"]]
        if len(candidates)!=1:
            counts["groups_review"]+=1
            continue
        c=candidates[0]
        frozen=recipients[c.id]
        if len(frozen)!=group["count"]:
            counts["groups_review"]+=1
            continue
        counts["recipients_frozen"]+=len(frozen)
        last=max(jobs[c.id],key=lambda j:j.id,default=None)
        if last:
            counts["recipients_enqueued"]+=len(frozen)
        try:
            events=classify_campaign(c,frozen,batches[c.id])
            if len(events)==len(frozen) and all(e.status=="SUBMITTED" for e in events):
                counts["groups_submitted"]+=1
                counts["recipients_submitted"]+=len(frozen)
            elif last and last.status in _PENDING:
                counts["groups_pending"]+=1
            else:
                counts["groups_review"]+=1
        except ValueError:
            counts["groups_review"]+=1
    counts["groups_review"]+=sum(c.name not in {g["name"] for g in groups} for c in campaigns)
    status="PARTIAL" if counts["groups_review"] else "RUNNING" if counts["groups_pending"] else "COMPLETED"
    return status,dict(counts)

def _run_query(session):
    return session.query(Audit).filter(
        Audit.details["job_key"].as_string()==JOB_KEY,
        Audit.details["source"].as_string()=="reports_scheduler",
        or_(Audit.action=="PASS_CONVERSION_MANDATE",
            Audit.action=="PASS_CONVERSION_BLOCKED",
            (Audit.action=="JOB_COMPLETED") & (Audit.details["mode"].as_string()=="PREVIEW")),
    )

def _serialize_run(row,session):
    data=row.details or {}
    if row.action=="PASS_CONVERSION_MANDATE":
        status,counts=_mandate_counts(row,session)
    elif row.action=="PASS_CONVERSION_BLOCKED":
        status,counts="BLOCKED",{}
    else:
        status,counts="COMPLETED",{"potential_recipients":int(data.get("potential_recipients",0))}
    return {"run_id":int(row.id),"business_date":date.fromisoformat(data["business_date"]).isoformat(),
        "started_at_utc":None,"finished_at_utc":None,"observed_at_utc":_iso(row.created_at),
        "status_raw":status,"evidence_type":"PASS_CONVERSION_AUDIT_AND_PROVIDER_JOBS",
        "is_canonical":None,"is_current":None,"trigger_source":"reports_scheduler",
        "error_available":status in {"BLOCKED","PARTIAL"},"counts":counts}

def pass_conversion_day_runs(day,session=None):
    session=session if session is not None else db.session
    rows=_run_query(session).filter(Audit.details["business_date"].as_string()==day.isoformat()).order_by(
        Audit.created_at.desc(),Audit.id.desc()).limit(500).all()
    return [_serialize_run(row,session) for row in rows]

def list_pass_conversion_runs(*,limit,offset,session=None):
    session=session if session is not None else db.session
    rows=_run_query(session).order_by(Audit.created_at.desc(),Audit.id.desc()).offset(offset).limit(limit+1).all()
    return {"coverage":"DOMAIN_RUNS","rows":[_serialize_run(row,session) for row in rows[:limit]],
            "has_more":len(rows)>limit,"limit":limit,"offset":offset}
