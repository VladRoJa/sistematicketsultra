"""Internal Campaign V2 integration for churn. No public route calls this.

The weekly governed orchestrator calls the freeze primitive after verifying
source, dependency, operator and rollout gates.
No provider or queue calls live in this module.
"""
from __future__ import annotations

import csv
import io
from datetime import date
from typing import Any, Iterable

from app.models.marketing import MarketingChurnContactORM as Contact
from app.models.warehouse import SociosVencidosCarteraORM as Episode
from app.services.marketing_campaign_v2_excel_import_service import (
    freeze_excel_campaign, preview_excel_campaign,
)
from app.services.marketing_churn_eligibility import debt_segment, normalize_member_id
from app.services.marketing_churn_weekly_plan import PlannedContact
from app.services.marketing_phone import normalize_phone

JOB_KEY = "reports.churn_mensual_iventas"
CAMPAIGN_PREFIX = "RECUPERACION CHURN"


RECOVERY_AUDIT_ACTION = "CHURN_RECOVERY_RUN"


def churn_campaign_name(meta: dict) -> str:
    base = f"{CAMPAIGN_PREFIX} - {meta.get('business_date')} - {meta.get('isolated_branch_key')} - {meta.get('churn_stage')}"
    recovery = meta.get("churn_recovery")
    if recovery is None:
        return base
    if (not isinstance(recovery, dict)
            or type(recovery.get("source_campaign_id")) is not int
            or recovery["source_campaign_id"] <= 0
            or type(recovery.get("source_job_id")) is not int
            or recovery["source_job_id"] <= 0):
        raise ChurnCampaignConflict("Invalid recovery identity")
    return f"{base} - RECOVERY {recovery['source_campaign_id']}"


class ChurnCampaignConflict(ValueError):
    pass


def build_churn_import(*, day: date, branch_key: str, stage: str,
                       planned: Iterable[PlannedContact], episodes: Iterable[Any],
                       pilot: bool = False) -> tuple[bytes, dict]:
    """Revalidate identity/segment against exact episode rows, in memory only."""
    if ((day.weekday() != 0 and not pilot) or (pilot and (day.weekday() == 0 or stage not in {"A1", "B1"}))
            or stage not in {f"{s}{n}" for s in "AB" for n in range(1,5)}):
        raise ChurnCampaignConflict("Invalid weekly cohort")
    selected = tuple(planned)
    by_id = {row.id: row for row in episodes}
    if not selected or len(by_id) != len(selected):
        raise ChurnCampaignConflict("Incomplete churn cohort")
    expected = {}
    seen_phones = set()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["sucursal", "telefono", "nombre", "pin", "id_socio", "tarifa_actual", "fecha_vencimiento"])
    for entry in sorted(selected, key=lambda x: x.candidate.member_id):
        c = entry.candidate
        row = by_id.get(c.episode_id)
        if (row is None or c.branch_key != branch_key or f"{c.segment}{entry.stage}" != stage
                or row.sucursal_key != branch_key
                or not day.replace(day=1) <= row.fecha_vencimiento_date <= day
                or normalize_member_id(row.id_socio) != c.member_id
                or debt_segment(row.adeudo) != c.segment):
            raise ChurnCampaignConflict("Churn cohort changed")
        phone = normalize_phone(row.telefono_digits)
        if (not phone or not str(row.nombre or "").strip() or not row.pin
                or c.member_id in expected or phone in seen_phones):
            raise ChurnCampaignConflict("Ambiguous churn identity")
        expected[c.member_id] = (entry, phone)
        seen_phones.add(phone)
        writer.writerow([row.sucursal_raw, phone, row.nombre, row.pin, c.member_id,
                         row.tarifa, row.fecha_vencimiento_date.isoformat()])
    return output.getvalue().encode("utf-8"), expected


def _link_frozen_contacts(session: Any, campaign: Any, *, day: date, expected: dict,
                          pilot: bool = False) -> None:
    """Called before the existing importer commits; unique conflict rolls back all."""
    by_member = {r.member_id: r for r in campaign.recipients}
    if len(by_member) != len(campaign.recipients) or set(by_member) != set(expected):
        raise ChurnCampaignConflict("Frozen audience differs from weekly reservation")
    for member, (entry, phone) in expected.items():
        recipient = by_member[member]
        c = entry.candidate
        if recipient.phone_mx10 != phone or not recipient.id or not campaign.id:
            raise ChurnCampaignConflict("Frozen identity differs from weekly reservation")
        recipient.socios_vencidos_cartera_id = c.episode_id
        session.add(Contact(
            business_date=day, is_pilot=pilot, episode_id=c.episode_id, member_id=member,
            branch_key=c.branch_key, segment=c.segment, stage=entry.stage,
            status="LINKED", campaign_id=campaign.id, recipient_id=recipient.id,
        ))


def _freeze_verified_cohort(*, day: date, branch_key: str, canonical_branch: str,
                            stage: str, template_id: int, planned: Iterable[PlannedContact],
                            sources: dict, actor_id: int, session: Any) -> dict:
    """Internal primitive. Never expose this directly as an operator endpoint.

    The eventual orchestrator must re-evaluate eligibility and authorization
    immediately before this call. The frozen cohort and contact rows commit
    together. Any uncertain failure must be resolved, not auto-retried.
    """
    selected = tuple(planned)
    ids = {entry.candidate.episode_id for entry in selected}
    try:
        episodes = session.query(Episode).filter(Episode.id.in_(ids)).order_by(Episode.id).with_for_update().all()
        payload, expected = build_churn_import(day=day, branch_key=branch_key, stage=stage,
                                               planned=selected, episodes=episodes,
                                               pilot=bool(sources.get("pilot_limit")))
    except Exception:
        session.rollback()
        raise
    name = f"{CAMPAIGN_PREFIX} - {day.isoformat()} - {canonical_branch} - {stage}"
    args = dict(file_bytes=payload, filename=f"churn_{day.isoformat()}.csv",
                name=name, purpose="REACTIVATION", template_id=template_id,
                allowed_sucursal_keys=[canonical_branch], session=session)
    try:
        preview = preview_excel_campaign(**args)
        if (preview["unique_recipient_count"] != len(expected)
                or preview["blacklist_excluded_count"] != 0):
            raise ChurnCampaignConflict("Churn cohort no longer matches preview")
        result = freeze_excel_campaign(
            **args, expected_preview_fingerprint=preview["preview_fingerprint"],
            created_by_user_id=actor_id,
            source_metadata_extra={
                "automation_job": JOB_KEY, "business_date": day.isoformat(),
                "isolated_branch_key": canonical_branch, "churn_stage": stage,
                "churn_sources": sources,
            },
            before_commit=lambda active, campaign: _link_frozen_contacts(
                active, campaign, day=day, expected=expected, pilot=bool(sources.get("pilot_limit")),
            ),
        )
        return {**result, "send_authorized": False}
    except Exception:
        session.rollback()
        raise

def inspect_frozen_churn_preflight(*, campaign_id: int, session: Any) -> dict:
    """Read-only Campaign V2 preflight and real USD quote for linked cohorts.

    This is intentionally not approval, materialization, authorization or
    enqueue. The common outbound contact gate requires the independent worker.
    """
    from app.models.marketing import MarketingCampaignV2ORM as Campaign
    from app.models.marketing import MarketingCampaignV2RecipientORM as Recipient
    from app.services.marketing_campaign_v2_preflight_service import build_campaign_v2_preflight
    from app.services.marketing_campaign_v2_usd_pricing_service import estimate_automatic_usd_maximum

    campaign = session.get(Campaign, campaign_id)
    meta = ((campaign.audience_definition_json or {}).get("source_metadata") or {}) if campaign else {}
    if not campaign or meta.get("automation_job") != JOB_KEY:
        raise ChurnCampaignConflict("Not a frozen churn campaign")
    branch = meta.get("isolated_branch_key")
    template_id = meta.get("template_id_at_freeze")
    if not branch or type(template_id) is not int or template_id <= 0:
        raise ChurnCampaignConflict("Missing churn binding")
    contacts = session.query(Contact).filter(Contact.campaign_id == campaign_id).all()
    recipients = session.query(Recipient).filter(Recipient.campaign_id == campaign_id).all()
    by_id = {r.id: r for r in recipients}
    if (not contacts or len(contacts) != len(by_id)
            or set(by_id) != {c.recipient_id for c in contacts}
            or any(c.status != "LINKED" or c.member_id != by_id[c.recipient_id].member_id
                   or c.episode_id != by_id[c.recipient_id].socios_vencidos_cartera_id
                   for c in contacts)):
        raise ChurnCampaignConflict("Churn ledger and frozen audience do not match")
    expected = {r.phone_mx10 for r in recipients}
    plan = build_campaign_v2_preflight(
        campaign_id=campaign_id, template_id=template_id,
        allowed_sucursal_keys=[branch], session=session,
    )
    if (not plan.ready or len(plan.batches) != 1 or plan.mode != "IMMEDIATE"
            or plan.batches[0].sucursal_canon != branch
            or len(expected) != len(contacts)
            or set(plan.sendable_phones) != expected):
        return {"campaign_id": campaign_id, "status": "PREFLIGHT_BLOCKED", "send_authorized": False}
    quote = estimate_automatic_usd_maximum(plan=plan)
    return {
        "campaign_id": campaign_id,
        "status": "QUOTED_NOT_AUTHORIZED" if quote["status"] == "COMPLETE" else "QUOTE_BLOCKED",
        "recipient_count": len(contacts),
        "maximum_estimated_usd": quote.get("maximum_estimated_usd"),
        "send_authorized": False,
    }
