"""Campaign V2 contact evidence for manual and scheduled courtesy/tour messages."""
from collections import defaultdict
from zoneinfo import ZoneInfo
from sqlalchemy import or_
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Batch,
)
from app.services.marketing_campaign_v2_confirmed_rejection import confirmed_rejected_child
from app.services.marketing_phone import normalize_phone, format_mexico_international_phone
from app.services.marketing_pass_conversion_policy import Contact

JOB_KEY = "reports.pass_conversion_iventas"
PREFIX = "CONVERSION_PASES_"
TEMPLATES = ("conversion_pases_dic_2026", "conversion_pases_v1")
TZ = ZoneInfo("America/Tijuana")

def classify_campaign(campaign, recipients, batches):
    phones={normalize_phone(r.phone_mx10) for r in recipients}
    if None in phones or len(phones)!=len(recipients):
        raise ValueError("PASS_CONVERSION_HISTORY_INVALID_RECIPIENTS")
    if not batches:
        return [Contact(p,f"campaign:{campaign.id}",None,"UNKNOWN") for p in sorted(phones)]
    events=[]
    covered=set()
    for batch in batches:
        snap=batch.request_snapshot_json or {}
        leads=snap.get("leads") if isinstance(snap,dict) else None
        requested=[normalize_phone(x.get("phone")) if isinstance(x,dict) else None
                   for x in leads] if isinstance(leads,list) else []
        exact=(batch.provider=="IVENTAS" and batch.template_name in TEMPLATES
               and batch.campaign_v2_id==campaign.id and len(requested)==batch.recipient_count
               and bool(requested) and None not in requested and len(set(requested))==len(requested)
               and all(lead.get('phone') == format_mexico_international_phone(phone)
                       for lead, phone in zip(leads, requested))
               and set(requested).issubset(phones) and snap.get("template_name")==batch.template_name
               and snap.get("provider_channel_id")==batch.provider_channel_id)
        if not exact:
            for p in sorted(phones | (set(requested)-{None})):
                events.append(Contact(p,f"batch:{batch.id}",None,"UNKNOWN"))
            covered.update(phones)
            continue
        covered.update(requested)
        status="UNKNOWN"
        day=None
        if confirmed_rejected_child(batch):
            status="NOT_SENT"
        elif batch.status=="SUBMITTED" and batch.provider_campaign_id and batch.submitted_at:
            stamps=[batch.submitted_at]
            if batch.scheduled_for is not None:
                stamps.append(batch.scheduled_for)
            if all(t.tzinfo is not None and t.utcoffset() is not None for t in stamps):
                day=max(stamps).astimezone(TZ).date()
                status="SUBMITTED"
        for phone in requested:
            events.append(Contact(phone,f"batch:{batch.id}",day,status))
    for phone in sorted(phones-covered):
        events.append(Contact(phone,f"campaign:{campaign.id}",None,"UNKNOWN"))
    return events

def load_history(*,session,exclude_campaign_id=None):
    metadata=Campaign.audience_definition_json["source_metadata"]
    children=session.query(Batch.campaign_v2_id).filter(Batch.template_name.in_(TEMPLATES))
    query=session.query(Campaign).filter(or_(
        Campaign.name.startswith(PREFIX),
        metadata["automation_job"].as_string()==JOB_KEY,
        metadata["template_name_at_freeze"].as_string().in_(TEMPLATES),
        Campaign.id.in_(children),
    ))
    if exclude_campaign_id is not None:
        query=query.filter(Campaign.id!=exclude_campaign_id)
    campaigns=query.all()
    ids=[c.id for c in campaigns]
    if not ids:
        return []
    recipients,batches=defaultdict(list),defaultdict(list)
    for r in session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all():
        recipients[r.campaign_id].append(r)
    for b in session.query(Batch).filter(Batch.campaign_v2_id.in_(ids)).all():
        batches[b.campaign_v2_id].append(b)
    return [e for c in campaigns for e in classify_campaign(c,recipients[c.id],batches[c.id])]
