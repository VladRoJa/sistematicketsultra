"""Tuesday campaign preparation and live worker admission; OFF unless explicitly configured."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from types import SimpleNamespace
import csv
import io
import json
import os

from flask import current_app
from sqlalchemy import text
from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2TemplateORM as Template,
)
from app.models.iventas_template_upload import IventasTemplateUploadORM as Upload
from app.models.user_model import UserORM
from app.models.warehouse import WarehouseAuditLogORM as Audit
from app.services.marketing_access import resolve_marketing_access
from app.services.marketing_campaign_v2_background_worker_service import FLAGS
from app.services.marketing_campaign_v2_blacklist_service import get_blacklisted_phones
from app.services.marketing_campaign_v2_cobranza_send_service import enqueue_verified_campaign
from app.services.marketing_campaign_v2_contact_gate_service import acquire_campaign_v2_contact_gate
from app.services.marketing_campaign_v2_excel_import_service import rehearse_excel_dispatch, freeze_excel_campaign
from app.services.marketing_campaign_v2_quota_service import assess_preflight_capacity
from app.services.marketing_campaign_v2_usd_pricing_service import USD_PER_DELIVERED, USD_RATE_VERSION
from app.services.marketing_pass_conversion_authorization import authorization_policy, FILE_POLICY, CONTRACT_POLICY
from app.services.marketing_pass_conversion_history import JOB_KEY, TEMPLATES, load_history
from app.services.marketing_pass_conversion_policy import select_candidates, contact_exclusion
from app.services.marketing_pass_conversion_template import TEMPLATE_NAME, expected_fingerprint
from app.warehouse.jobs.pass_conversion_preview_job import load_sources, TZ
from app.services.marketing_sales_funnel_service import _select_venta_total_snapshot, _select_new_sales_detail_snapshot
from app.warehouse.services.socios_activos_snapshot_resolver import resolve_latest_canonical_socios_activos_snapshot

ACTION = "PASS_CONVERSION_MANDATE"
VERSION = "PASS_CONVERSION_SEND_V1"
AUTO_PREFIX = "CONVERSION_PASES_AUTO_"
PERMANENT = TEMPLATE_NAME

def _utcnow():
    return datetime.now(timezone.utc)

def _settings(now):
    if (now.tzinfo is None or now.utcoffset() is None
            or os.getenv("PASS_CONVERSION_IVENTAS_MODE","OFF").strip().upper() != "SEND"
            or os.getenv("PASS_CONVERSION_SEND_ENABLED","false").strip().lower() != "true"
            or os.getenv("PASS_CONVERSION_HISTORY_ATTESTED","false").strip().lower() != "true"):
        raise ValueError("PASS_CONVERSION_SEND_NOT_AUTHORIZED")
    local = now.astimezone(TZ)
    day = local.date()
    try:
        hour=int(os.getenv("PASS_CONVERSION_RUN_HOUR","10"))
        minute=int(os.getenv("PASS_CONVERSION_RUN_MINUTE","0"))
        scheduled=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
    except ValueError:
        raise ValueError("PASS_CONVERSION_SCHEDULE_INVALID") from None
    if local<scheduled or day.weekday() != 1 or not all(current_app.config.get(f) is True for f in FLAGS):
        raise ValueError("PASS_CONVERSION_WINDOW_OR_SWITCH_CLOSED")
    try:
        start = date.fromisoformat(os.environ["PASS_CONVERSION_HISTORY_START"])
        actor = int(os.environ["PASS_CONVERSION_OPERATOR_ID"])
        limit = Decimal(os.environ["PASS_CONVERSION_MAX_RUN_USD"])
        activation = date.fromisoformat(os.environ["PASS_CONVERSION_START_DATE"])
        if (start.day != 1 or start >= day or day < activation or actor <= 0
                or not limit.is_finite() or not Decimal("0") < limit <= Decimal("1000000")
                or limit != limit.quantize(Decimal("0.0001"))):
            raise ValueError()
    except (KeyError, ValueError, InvalidOperation):
        raise ValueError("PASS_CONVERSION_SEND_CONFIG_INVALID") from None
    access = resolve_marketing_access(db.session.get(UserORM, actor))
    if not (access.is_global and access.can_manage_campaigns and access.can_preflight_campaigns
            and access.can_manage_dispatch_config and access.can_send_campaigns):
        raise ValueError("PASS_CONVERSION_ACTOR_UNAUTHORIZED")
    return day, start, actor, limit

def _digest(phones):
    return sha256(json.dumps(sorted(phones), separators=(",",":")).encode()).hexdigest()

def _authorization(day):
    return authorization_policy(day)

def _template(session):
    template = session.query(Template).filter_by(provider="IVENTAS",template_name=PERMANENT,is_active=True).one_or_none()
    if (template is None or template.upload_fingerprint!=expected_fingerprint()
            or dict(template.variables_json or {}) != {"1":"branch"}
            or "NEW_SALE" not in (template.purposes_json or [])
            or (template.metadata_json or {}).get("file_url")
            or not template.compatible_channel_ids_json):
        raise ValueError("PASS_CONVERSION_PERMANENT_TEMPLATE_MISSING")
    uploads = session.query(Upload).filter(Upload.template["name"].as_string()==PERMANENT).all()
    approved=set()
    for upload in uploads:
        body=upload.template
        catalog=body.get("catalog") or {}
        if (catalog.get("fingerprint")!=template.upload_fingerprint
                or catalog.get("variables")!={"1":"branch"} or catalog.get("purpose")!="NEW_SALE"
                or catalog.get("file_url") or body.get("category")!="MARKETING"
                or body.get("buttons")!=["Quiero detalles"] or len(body.get("fields",[]))!=1
                or "diciembre" in body.get("message","").casefold()):
            continue
        approved.update(str(b["provider_channel_id"]) for b in upload.branches if b["status"]=="APPROVED")
    channels=approved & set(map(str,template.compatible_channel_ids_json))
    if not channels:
        raise ValueError("PASS_CONVERSION_TEMPLATE_APPROVAL_MISSING")
    return template, channels

def _source_contract(loaded):
    return {"months":loaded["sources"],"active_snapshot":loaded["active_snapshot"],
            "active_cutoff":loaded["active_cutoff"],"branches":sorted(loaded["branches"])}

def _verify_sources(contract, day, session, now):
    # Source IDs are immutable canonical evidence. A changed source requires
    # review rather than rewriting a frozen audience or auto-resending.
    for month in contract["months"]:
        start=date.fromisoformat(month["month"])
        venta=_select_venta_total_snapshot(start)
        new=_select_new_sales_detail_snapshot(start)
        if (venta is None or new is None or int(venta.id)!=month["venta_snapshot"]
                or int(new.id)!=month["new_sales_snapshot"]):
            raise ValueError("PASS_CONVERSION_SOURCE_CHANGED")
    snap=resolve_latest_canonical_socios_activos_snapshot(minimum_cutoff_date=day,session=session)
    if (snap is None or snap.cutoff_date!=day or int(snap.id)!=contract["active_snapshot"]
            or snap.captured_at.tzinfo is None or not timedelta(0)<=now-snap.captured_at<=timedelta(hours=4)):
        raise ValueError("PASS_CONVERSION_ACTIVE_SNAPSHOT_STALE")
    from app.models.warehouse import TrackBranchCatalogORM
    branches=session.query(TrackBranchCatalogORM.sucursal_canon).filter(
        TrackBranchCatalogORM.is_track_active.is_(True),TrackBranchCatalogORM.sucursal_id.isnot(None)).all()
    if sorted(b[0] for b in branches)!=contract["branches"]:
        raise ValueError("PASS_CONVERSION_SCOPE_CHANGED")

def _check_contacts(*, phones, day, authorization_digest, contact_policy, session, exclude_campaign_id=None):
    authorized,digest,policy=_authorization(day)
    if (digest!=authorization_digest or policy!=contact_policy
            or (authorized is None and policy!=CONTRACT_POLICY)
            or (authorized is not None and not phones.issubset(authorized))):
        raise ValueError("PASS_CONVERSION_AUTHORIZATION_CHANGED")
    if get_blacklisted_phones(phones=phones,session=session):
        raise ValueError("PASS_CONVERSION_BLACKLIST_CHANGED")
    history=defaultdict(list)
    for event in load_history(session=session,exclude_campaign_id=exclude_campaign_id):
        if event.phone in phones:
            history[event.phone].append(event)
    if any(contact_exclusion(day,history[p]) for p in phones):
        raise ValueError("PASS_CONVERSION_HISTORY_CHANGED")

def _csv(branch, phones):
    out=io.StringIO(newline="")
    writer=csv.writer(out)
    writer.writerow(["sucursal","telefono"])
    writer.writerows((branch,p) for p in sorted(phones))
    return out.getvalue().encode("utf-8")

def _review_mandate(data, now, session):
    day,start,actor,limit=_settings(now)
    if (data.get("version")!=VERSION or data.get("job_key")!=JOB_KEY
            or data.get("business_date")!=day.isoformat()
            or data.get("history_start")!=start.isoformat()
            or data.get("operator_id")!=actor or data.get("status")!="AUTHORIZED_PREPARATION"
            or data.get("contact_policy") not in {FILE_POLICY,CONTRACT_POLICY}
            or data.get("individual_consent_verified") is not (data.get("contact_policy")==FILE_POLICY)
            or Decimal(data["budget_limit_usd"])!=limit or data.get("rate_version")!=USD_RATE_VERSION
            or Decimal(data["maximum_estimated_usd"])!=USD_PER_DELIVERED*sum(g["count"] for g in data["groups"])
            or Decimal(data["maximum_estimated_usd"])>limit
            or len({g["name"] for g in data["groups"]})!=len(data["groups"])):
        raise ValueError("PASS_CONVERSION_MANDATE_INVALID")
    _verify_sources(data["sources"],day,session,now)
    return day,actor

def _validate_frozen(*,campaign,group,data,session,now):
    day,actor=_review_mandate(data,now,session)
    phones=[r.phone_mx10 for r in campaign.recipients]
    if (campaign.name!=group["name"] or campaign.source!="EXCEL_IMPORT" or campaign.purpose!="NEW_SALE"
            or campaign.created_by_user_id!=actor or len(phones)!=group["count"] or len(set(phones))!=len(phones)
            or _digest(phones)!=group["phones_sha256"]
            or (campaign.audience_definition_json.get("preview") or {}).get("fingerprint")!=group["fingerprint"]):
        raise ValueError("PASS_CONVERSION_FROZEN_AUDIENCE_CHANGED")
    _check_contacts(phones=set(phones),day=day,authorization_digest=data["authorization_sha256"],
                    contact_policy=data["contact_policy"],session=session,exclude_campaign_id=campaign.id)

def verify_worker_claim(*,campaign,child,actor_id,now,session):
    meta=(campaign.audience_definition_json or {}).get("source_metadata") or {}
    mandate_id=meta.get("pass_conversion_mandate_id")
    mandate=session.get(Audit,mandate_id) if type(mandate_id) is int else None
    if (mandate is None or mandate.action!=ACTION or mandate.performed_by_user_id!=actor_id
            or meta.get("automation_job")!=JOB_KEY or not campaign.name.startswith(AUTO_PREFIX)):
        raise ValueError("PASS_CONVERSION_MANDATE_MISSING")
    data=mandate.details
    day,actor=_review_mandate(data,now,session)
    groups=[g for g in data["groups"] if g["name"]==campaign.name]
    if actor_id!=actor or len(groups)!=1:
        raise ValueError("PASS_CONVERSION_MANDATE_GROUP_INVALID")
    group=groups[0]
    template,channels=_template(session)
    from app.services.marketing_campaign_v2_contact_gate_service import _claim_phones
    if (meta.get("template_id_at_freeze")!=group["template_id"]
            or meta.get("template_name_at_freeze")!=PERMANENT
            or template.id!=group["template_id"] or template.upload_fingerprint!=data["template_fingerprint"]
            or child.campaign_v2_id!=campaign.id or child.provider!="IVENTAS"
            or child.template_id!=template.id or child.template_name!=PERMANENT
            or child.sucursal_canon!=group["branch"] or child.provider_channel_id!=group["channel"]
            or str(child.provider_channel_id) not in channels or child.recipient_count!=group["count"]
            or _digest(_claim_phones(child))!=group["phones_sha256"]):
        raise ValueError("PASS_CONVERSION_CHILD_MANDATE_MISMATCH")
    if session.query(Campaign).filter(Campaign.name==campaign.name).count()!=1:
        raise ValueError("PASS_CONVERSION_DUPLICATE_CAMPAIGN")
    _validate_frozen(campaign=campaign,group=group,data=data,session=session,now=_utcnow())
    # The governed caller already verifies the real background claim and
    # holds the common contact gate. Recheck day and switches immediately.
    if _settings(_utcnow())[0]!=day:
        raise ValueError("PASS_CONVERSION_WINDOW_CLOSED")

def run_send():
    now=_utcnow()
    day,start,actor,limit=_settings(now)
    session=db.session
    if session.get_bind().dialect.name!="postgresql":
        raise ValueError("PASS_CONVERSION_REQUIRES_POSTGRESQL")
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                    {"key":f"{JOB_KEY}:SEND:{day.isoformat()}"})
    prior=session.query(Audit).filter(Audit.action==ACTION,Audit.details["business_date"].as_string()==day.isoformat()).first()
    if prior:
        mandate_id=int(prior.id)
        session.rollback()
        return {"status":"MANDATE_EXISTS_REVIEW","mandate_id":mandate_id}
    loaded=load_sources(start=start,cutoff=day-timedelta(days=1),session=session)
    if loaded["missing_sale_phones"]:
        raise ValueError("PASS_CONVERSION_PURCHASE_IDENTITY_INCOMPLETE")
    sources=_source_contract(loaded)
    _verify_sources(sources,day,session,_utcnow())
    authorized,auth_digest,contact_policy=_authorization(day)
    phones={v.phone for v in loaded["visits"]}
    if authorized is None:
        if contact_policy!=CONTRACT_POLICY:
            raise ValueError("PASS_CONVERSION_CONTACT_POLICY_INVALID")
        authorized=phones
    selection=select_candidates(run_day=day,visits=loaded["visits"],purchases=loaded["purchases"],
        active_phones=loaded["active"],blacklisted_phones=get_blacklisted_phones(phones=phones,session=session),
        authorized_phones=authorized,contacts=load_history(session=session),allowed_branches=loaded["branches"],
        sources_complete=True,history_complete=True)
    grouped=defaultdict(set)
    for item in selection.candidates:
        grouped[item.branch].add(item.phone)
    cost=USD_PER_DELIVERED*len(selection.candidates)
    if cost>limit:
        raise ValueError("PASS_CONVERSION_BUDGET_EXCEEDED")
    template,channels=_template(session)
    tid=int(template.id)
    template_fingerprint=template.upload_fingerprint
    entries=[]
    batches=[]
    for branch,items in sorted(grouped.items()):
        name=f"{AUTO_PREFIX}{day.isoformat()}_{branch}"
        args=dict(file_bytes=_csv(branch,items),filename="pass_conversion.csv",name=name,purpose="NEW_SALE",
                  template_id=tid,allowed_sucursal_keys=[branch],session=session)
        preview,plan=rehearse_excel_dispatch(**args,now=now)
        if (preview["unique_recipient_count"]!=len(items) or preview["blacklist_excluded_count"]
                or not plan.ready or plan.mode!="IMMEDIATE" or len(plan.batches)!=1
                or set(plan.sendable_phones)!=items or len(plan.sendable_phones)!=len(items)
                or plan.batches[0].sucursal_canon!=branch
                or str(plan.batches[0].provider_channel_id) not in channels):
            raise ValueError("PASS_CONVERSION_PREFLIGHT_BLOCKED")
        batch=plan.batches[0]
        batches.append(batch)
        entries.append((dict(name=name,branch=branch,count=len(items),template_id=tid,
            channel=str(batch.provider_channel_id),phones_sha256=_digest(items),
            fingerprint=preview["preview_fingerprint"]),args,items))
    if batches:
        cap=assess_preflight_capacity(plan=SimpleNamespace(batches=tuple(batches)),session=session,now=_utcnow())
        if cap["hold_recommended_recipients"] or cap["reviewed_recipients"]!=len(selection.candidates):
            raise ValueError("PASS_CONVERSION_CAPACITY_BLOCKED")
    data=dict(version=VERSION,job_key=JOB_KEY,status="AUTHORIZED_PREPARATION",mode="SEND",
        source="reports_scheduler",business_date=day.isoformat(),history_start=start.isoformat(),
        operator_id=actor,sources=sources,authorization_sha256=auth_digest,rate_version=USD_RATE_VERSION,
        contact_policy=contact_policy,individual_consent_verified=contact_policy==FILE_POLICY,
        contract_reference=os.getenv("PASS_CONVERSION_CONTRACT_REFERENCE","").strip() if contact_policy==CONTRACT_POLICY else None,
        budget_limit_usd=str(limit),maximum_estimated_usd=str(cost),template_fingerprint=template_fingerprint,
        groups=[g for g,_,_ in entries],excluded=selection.excluded)
    acquire_campaign_v2_contact_gate(session)
    _review_mandate(data,_utcnow(),session)
    _check_contacts(phones={p for items in grouped.values() for p in items},day=day,
                    authorization_digest=auth_digest,contact_policy=contact_policy,session=session)
    mandate=Audit(action=ACTION,performed_by_user_id=actor,details=data)
    session.add(mandate)
    session.flush()
    mandate_id=int(mandate.id)
    session.commit()
    jobs=[]
    failure=False
    for group,args,items in entries:
        try:
            acquire_campaign_v2_contact_gate(session)
            def link(active,campaign):
                _validate_frozen(campaign=campaign,group=group,data=data,session=active,now=_utcnow())
            result=freeze_excel_campaign(**args,expected_preview_fingerprint=group["fingerprint"],
                created_by_user_id=actor,source_metadata_extra={"automation_job":JOB_KEY,
                "pass_conversion_mandate_id":mandate_id,"business_date":day.isoformat()},before_commit=link)
            cid=result["campaign_id"]
            campaign=session.get(Campaign,cid)
            _validate_frozen(campaign=campaign,group=group,data=data,session=session,now=_utcnow())
            queued=enqueue_verified_campaign(campaign=campaign,campaign_id=cid,actor_user_id=actor,
                allowed_sucursal_keys=[group["branch"]],expected_branch=group["branch"],
                expected_phones=items,session=session)
            jobs.append({"campaign_id":cid,"job_id":queued["job_id"],"count":group["count"],"branch":group["branch"]})
        except Exception:
            session.rollback()
            failure=True
            break
    status="PARTIAL_REVIEW" if failure else "QUEUE_PHASE_FINISHED"
    audit=Audit(action="PASS_CONVERSION_QUEUE_RESULT",performed_by_user_id=actor,details={
        "job_key":JOB_KEY,"source":"reports_scheduler","mode":"SEND","business_date":day.isoformat(),
        "status":status,"mandate_id":mandate_id,"jobs":jobs,"potential_recipients":len(selection.candidates),
        "enqueued_recipients":sum(j["count"] for j in jobs),"provider_requests":0})
    session.add(audit)
    session.commit()
    return {"status":status,"mandate_id":mandate_id,"jobs_enqueued":len(jobs),"provider_requests":0}
