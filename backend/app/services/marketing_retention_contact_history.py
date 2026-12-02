"""Read Campaign V2 evidence. No inferred delivery, no new contact records."""
from collections import defaultdict
from sqlalchemy import or_
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign, MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Batch,
)
from app.services.marketing_campaign_v2_confirmed_rejection import confirmed_rejected_child
from app.services.marketing_phone import normalize_phone, format_mexico_international_phone
from app.services.marketing_retention_sequence import (
    ContactEvidence, TEMPLATE_NAMES, CAMPAIGN_PREFIX, JOB_KEY, is_retention_campaign,
)


def classify_campaign(campaign, recipients, batches):
    """A verified child maps its precise request phones to frozen identities.
    Ambiguous evidence blocks rather than guessing which recipients were sent.
    """
    by_phone = defaultdict(list)
    for recipient in recipients:
        by_phone[normalize_phone(recipient.phone_mx10)].append(recipient)
    stage_by_name = {v:k for k,v in TEMPLATE_NAMES.items()}
    marked = is_retention_campaign(campaign)
    events = []

    def add(rows, batch_id, stage, status, accepted_at=None, provider_id=None):
        for r in rows:
            events.append(ContactEvidence(batch_id, str(r.member_id or "").strip(),
                normalize_phone(r.phone_mx10) or "", stage, status, accepted_at, provider_id))

    if marked and not batches:
        add(recipients, -int(campaign.id), 0, "UNRESOLVED")
    for batch in batches:
        stage = stage_by_name.get(batch.template_name)
        if stage is None and not marked:
            continue
        snapshot = batch.request_snapshot_json or {}
        leads = snapshot.get("leads") if isinstance(snapshot, dict) else None
        phones = [normalize_phone(x.get("phone")) if isinstance(x, dict) else None
                  for x in leads] if isinstance(leads, list) else []
        exact = (bool(stage) and batch.provider == "IVENTAS"
                 and batch.campaign_v2_id == campaign.id and batch.recipient_count > 0
                 and len(phones) == batch.recipient_count and None not in phones
                 and len(set(phones)) == len(phones)
                 and all(lead.get("phone") == format_mexico_international_phone(phone)
                         for lead, phone in zip(leads, phones))
                 and snapshot.get("template_name") == batch.template_name
                 and snapshot.get("provider_channel_id") == batch.provider_channel_id
                 and all(len(by_phone.get(p, ())) == 1 for p in phones))
        if not exact:
            add(recipients, batch.id, stage or 0, "UNRESOLVED")
            for phone in set(phones) - {None} - set(by_phone):
                events.append(ContactEvidence(batch.id, "", phone, stage or 0, "UNRESOLVED"))
            continue
        rows = [by_phone[p][0] for p in phones]
        if any(not str(r.member_id or "").strip() for r in rows):
            add(rows, batch.id, stage, "UNRESOLVED")
            continue
        if confirmed_rejected_child(batch):
            add(rows, batch.id, stage, "NOT_SENT")
        elif (batch.status == "SUBMITTED" and str(batch.provider_campaign_id or "").strip()
              and batch.submitted_at):
            # A future scheduled dispatch must not start a cooldown early.
            timestamps = [batch.submitted_at]
            if batch.scheduled_for is not None:
                timestamps.append(batch.scheduled_for)
            if any(t.tzinfo is None or t.utcoffset() is None for t in timestamps):
                add(rows, batch.id, stage, "UNRESOLVED")
            else:
                add(rows, batch.id, stage, "SUBMITTED", max(timestamps), str(batch.provider_campaign_id))
        else:
            add(rows, batch.id, stage, "UNRESOLVED")
    return events


def load_history(*, session, exclude_campaign_id=None):
    # Include manual uses of the exact templates; prefix/metadata also catch
    # frozen automation campaigns before they have a child. No date truncation.
    metadata = Campaign.audience_definition_json["source_metadata"]
    child_campaigns = session.query(Batch.campaign_v2_id).filter(Batch.template_name.in_(list(TEMPLATE_NAMES.values())))
    query = session.query(Campaign).filter(or_(
        Campaign.name.startswith(CAMPAIGN_PREFIX),
        metadata["automation_job"].as_string() == JOB_KEY,
        metadata["template_name_at_freeze"].as_string().in_(list(TEMPLATE_NAMES.values())),
        Campaign.id.in_(child_campaigns),
    ))
    if exclude_campaign_id is not None:
        query = query.filter(Campaign.id != exclude_campaign_id)
    campaigns = query.all()
    if not campaigns:
        return []
    ids = [c.id for c in campaigns]
    recipients, batches = defaultdict(list), defaultdict(list)
    for r in session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all():
        recipients[r.campaign_id].append(r)
    for b in session.query(Batch).filter(Batch.campaign_v2_id.in_(ids)).all():
        batches[b.campaign_v2_id].append(b)
    return [e for c in campaigns for e in classify_campaign(c, recipients[c.id], batches[c.id])]
