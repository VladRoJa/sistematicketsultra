"""Reconcile churn progress only from exact, accepted Campaign V2 evidence."""
from __future__ import annotations

from typing import Any

from app.models.marketing import (
    MarketingChurnContactORM as Contact,
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Batch,
)
from app.services.marketing_churn_campaign_service import JOB_KEY, churn_campaign_name, ChurnCampaignConflict
from app.services.marketing_phone import normalize_phone
from app.services.marketing_campaign_v2_confirmed_rejection import confirmed_rejected_child


def classify_cohort_evidence(*, campaign: Any, contacts: list, recipients: list, batches: list) -> str:
    """No automatic negative inference from errors, absence, timeouts or delivery."""
    meta = ((campaign.audience_definition_json or {}).get("source_metadata") or {}) if campaign else {}
    if (not campaign or getattr(campaign, "source", None) != "EXCEL_IMPORT"
            or not contacts or meta.get("automation_job") != JOB_KEY):
        return "REVIEW_REQUIRED"
    branch = meta.get("isolated_branch_key")
    stage = meta.get("churn_stage")
    day = meta.get("business_date")
    try:
        expected_name = churn_campaign_name(meta)
    except ChurnCampaignConflict:
        return "REVIEW_REQUIRED"
    if (not branch or not stage or not day
            or campaign.name != expected_name
            or any(c.business_date.isoformat() != day or f"{c.segment}{c.stage}" != stage
                   or c.campaign_id != campaign.id for c in contacts)):
        return "REVIEW_REQUIRED"
    by_id = {r.id: r for r in recipients}
    if (len(by_id) != len(contacts) or set(by_id) != {c.recipient_id for c in contacts}
            or any(by_id[c.recipient_id].member_id != c.member_id
                   or by_id[c.recipient_id].socios_vencidos_cartera_id != c.episode_id
                   or by_id[c.recipient_id].campaign_id != campaign.id for c in contacts)):
        return "REVIEW_REQUIRED"
    if not batches:
        return "LINKED"
    if len(batches) != 1:
        return "REVIEW_REQUIRED"
    batch = batches[0]
    if (batch.campaign_v2_id != campaign.id or batch.sucursal_canon != branch
            or batch.template_id != meta.get("template_id_at_freeze")
            or batch.template_name != meta.get("template_name_at_freeze")
            or batch.recipient_count != len(recipients)):
        return "REVIEW_REQUIRED"
    if batch.status in {"PREPARED", "READY", "HELD", "SUBMITTING"}:
        return "LINKED"
    rejected = confirmed_rejected_child(batch)
    if not rejected and (batch.status != "SUBMITTED" or not str(batch.provider_campaign_id or "").strip() or not batch.submitted_at):
        return "REVIEW_REQUIRED"
    snapshot = batch.request_snapshot_json or {}
    leads = snapshot.get("leads")
    if not isinstance(leads, list) or any(not isinstance(lead, dict) for lead in leads):
        return "REVIEW_REQUIRED"
    phones = [normalize_phone(lead.get("phone")) for lead in leads]
    expected = {normalize_phone(row.phone_mx10) for row in recipients}
    if (None in expected or None in phones or len(phones) != len(expected)
            or len(expected) != len(recipients) or set(phones) != expected
            or snapshot.get("template_name") != batch.template_name
            or snapshot.get("provider_channel_id") != batch.provider_channel_id):
        return "REVIEW_REQUIRED"
    return "NOT_SENT" if rejected else "SUBMITTED"


def reconcile_churn_campaign(*, campaign_id: int, session: Any) -> dict:
    """One transaction, no provider interaction; caller controls commit/rollback.

    Never regress accepted history. Uncertain cohorts remain blocked until
    authoritative evidence appears; NOT_SENT needs separate governed proof.
    """
    contacts = session.query(Contact).filter(Contact.campaign_id == campaign_id).with_for_update().all()
    if not contacts:
        return {"status": "NOT_CHURN", "contacts": 0}
    campaign = session.get(Campaign, campaign_id)
    recipients = session.query(Recipient).filter(Recipient.campaign_id == campaign_id).all()
    batches = session.query(Batch).filter(Batch.campaign_v2_id == campaign_id).all()
    status = classify_cohort_evidence(campaign=campaign, contacts=contacts, recipients=recipients, batches=batches)
    changed = 0
    for contact in contacts:
        if contact.status in {"SUBMITTED", "NOT_SENT"}:
            continue
        if contact.status == "REVIEW_REQUIRED" and status == "LINKED":
            continue
        if contact.status != status:
            contact.status = status
            changed += 1
    session.flush()
    return {"status": status, "contacts": len(contacts), "changed": changed}
