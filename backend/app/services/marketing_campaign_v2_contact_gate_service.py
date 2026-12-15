"""SEC-856-QA-01: one PostgreSQL contact gate shared by freeze and outbound.

This is a *transaction-scoped* admission lock, not a lock held during HTTP.
Every sending path obtains it before durably claiming SUBMITTING. D3c2
freezing obtains the same lock before evaluating/creating its derived cohort.
The losing transaction re-reads committed contact state while it owns the
lock; a stale preflight alone never grants permission.

Historical non-derived marketing campaigns retain their existing repeat
contact policy. A derived HELD cohort, however, is exclusive against every
other provider attempt, and all V2 sends must respect that exclusivity.
"""
from __future__ import annotations

from typing import Any
from datetime import datetime, timezone
import os

from sqlalchemy import text

from app.models.marketing import (
    MarketingCampaignV2ORM,
    MarketingCampaignV2ProviderCampaignORM,
    MarketingCampaignV2RecipientORM,
)
from app.services.marketing_campaign_v2_followup_preview_service import FOLLOWUP_DERIVED_SOURCE
from app.services.marketing_campaign_v2_derived_contact_guard import (
    DERIVED_SOURCE,
    DerivedContactConflict,
    assert_no_prior_or_pending_contact,
)
from app.services.marketing_phone import (
    format_mexico_international_phone,
    normalize_phone,
)

CONTACT_GATE_SCOPE = "mkt_v2_d3c2:freeze_all_derived"


class CampaignV2ContactGateConflict(RuntimeError):
    pass


def acquire_campaign_v2_contact_gate(session: Any) -> None:
    """Acquire BEFORE campaign/child locks; caller commits only after claim."""
    if session.get_bind().dialect.name != "postgresql":
        raise CampaignV2ContactGateConflict(
            "La protección cruzada de contactos requiere PostgreSQL."
        )
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": CONTACT_GATE_SCOPE},
    )


def _claim_phones(child: MarketingCampaignV2ProviderCampaignORM) -> tuple[str, ...]:
    snapshot = child.request_snapshot_json
    leads = snapshot.get("leads") if isinstance(snapshot, dict) else None
    if not isinstance(leads, list) or not leads or len(leads) != int(child.recipient_count):
        raise CampaignV2ContactGateConflict("Snapshot provider ausente o incompleto.")
    if snapshot.get("provider_channel_id") != child.provider_channel_id:
        raise CampaignV2ContactGateConflict("Canal del snapshot provider incompatible.")
    phones: list[str] = []
    for lead in leads:
        raw = lead.get("phone") if isinstance(lead, dict) else None
        phone = normalize_phone(raw)
        if (phone is None or not isinstance(raw, str) or
                format_mexico_international_phone(phone) != raw):
            raise CampaignV2ContactGateConflict(
                "Identidad telefónica del snapshot provider no verificable."
            )
        phones.append(phone)
    if len(set(phones)) != len(phones):
        raise CampaignV2ContactGateConflict("Teléfonos duplicados en child.")
    return tuple(phones)


def verify_outbound_contact_admission(
    *, child: MarketingCampaignV2ProviderCampaignORM, session: Any,
    churn_background_actor_id: int | None = None,
    retention_background_actor_id: int | None = None,
    pass_conversion_background_actor_id: int | None = None,
) -> None:
    """Must run under acquire_campaign_v2_contact_gate, before SUBMITTING commit.

    Caller holds the common lock. We require a verified child snapshot rather
    than trusting the request body or a preflight captured before waiting.
    """
    campaign = session.get(MarketingCampaignV2ORM, int(child.campaign_v2_id))
    if campaign is None:
        raise CampaignV2ContactGateConflict("Campaña del child inexistente.")
    metadata = (getattr(campaign, "audience_definition_json", None) or {}).get("source_metadata") or {}
    # Only the governed path, after validating a real background claim, may
    # provide the actor. Every manual, legacy and retry entry point stays closed.
    if (metadata.get("automation_job") == "reports.churn_mensual_iventas"
            or str(getattr(campaign, "name", "")).startswith("RECUPERACION CHURN - ")):
        if type(churn_background_actor_id) is not int or churn_background_actor_id <= 0:
            raise CampaignV2ContactGateConflict("Churn mensual: requiere mandato del worker.")
        from app.services.marketing_churn_worker_gate import verify_churn_worker_claim
        from app.services.marketing_churn_operational_gates import TIJUANA
        checked_at = datetime.now(timezone.utc)
        try:
            verify_churn_worker_claim(campaign=campaign, child=child,
                                      actor_id=churn_background_actor_id,
                                      now=checked_at, session=session)
            if datetime.now(timezone.utc).astimezone(TIJUANA).date() != checked_at.astimezone(TIJUANA).date():
                raise ValueError("Monday window closed")
        except Exception as exc:
            raise CampaignV2ContactGateConflict("Churn mensual: validacion operativa bloqueada.") from exc
    from app.services.marketing_retention_sequence import is_retention_campaign
    if is_retention_campaign(campaign, child):
        if type(retention_background_actor_id) is not int or retention_background_actor_id <= 0:
            raise CampaignV2ContactGateConflict("Retencion: requiere mandato del worker.")
        from app.services.marketing_retention_dispatch_service import verify_retention_worker_claim
        try:
            verify_retention_worker_claim(
                campaign=campaign, child=child, actor_id=retention_background_actor_id,
                now=datetime.now(timezone.utc), session=session,
            )
        except Exception as exc:
            raise CampaignV2ContactGateConflict("Retencion: validacion operativa bloqueada.") from exc
    if (metadata.get("automation_job") == "reports.pass_conversion_iventas"
            or str(getattr(campaign, "name", "")).startswith("CONVERSION_PASES_AUTO_")):
        if type(pass_conversion_background_actor_id) is not int or pass_conversion_background_actor_id <= 0:
            raise CampaignV2ContactGateConflict("Conversion de pases: requiere mandato del worker.")
        from app.services.marketing_pass_conversion_dispatch import verify_worker_claim
        try:
            verify_worker_claim(campaign=campaign, child=child, actor_id=pass_conversion_background_actor_id,
                                now=datetime.now(timezone.utc), session=session)
        except Exception as exc:
            raise CampaignV2ContactGateConflict("Conversion de pases: validacion operativa bloqueada.") from exc
    if campaign.source == FOLLOWUP_DERIVED_SOURCE:
        raise CampaignV2ContactGateConflict(
            "El seguimiento congelado no tiene autorización de recontacto ni envío."
        )
    phones = _claim_phones(child)
    from app.services.marketing_contract_pause_shared import verify_protected_child
    from app.services.marketing_contract_pause_gate import ContractPauseBlocked
    try:
        verify_protected_child(campaign=campaign, child=child, phones=phones,
                               session=session, now=datetime.now(timezone.utc))
    except ContractPauseBlocked as exc:
        raise CampaignV2ContactGateConflict(str(exc)) from None
    # Count manual conversion sends too once the automation is enabled.
    # Other campaigns and the existing OFF behavior are unchanged.
    if (os.getenv("PASS_CONVERSION_IVENTAS_MODE","OFF").strip().upper()=="SEND"
            and os.getenv("PASS_CONVERSION_SEND_ENABLED","false").strip().lower()=="true"
            and metadata.get("automation_job")!="reports.pass_conversion_iventas"
            and not str(getattr(campaign,"name","")).startswith("CONVERSION_PASES_AUTO_")):
        from app.services.marketing_pass_conversion_history import TEMPLATES, TZ, load_history
        if child.template_name in TEMPLATES:
            from app.services.marketing_pass_conversion_policy import contact_exclusion
            from collections import defaultdict
            try:
                day=datetime.now(timezone.utc).astimezone(TZ).date()
                history=defaultdict(list)
                for event in load_history(session=session,exclude_campaign_id=campaign.id):
                    if event.phone in phones:
                        history[event.phone].append(event)
                if any(contact_exclusion(day,history[phone]) for phone in phones):
                    raise ValueError("PASS_CONVERSION_CONTACT_LIMIT")
            except Exception as exc:
                raise CampaignV2ContactGateConflict("Conversion de pases: historial o limite de contacto bloqueado.") from exc
    from app.services.marketing_campaign_v2_template_probe_service import (
        probe_spec, validate_probe_claim, TemplateProbeValidation,
    )
    try:
        validate_probe_claim(campaign=campaign, child=child, session=session)
        spec = probe_spec(campaign)
        if spec is not None and phones != (spec["phone_mx10"],):
            raise TemplateProbeValidation("Snapshot de prueba contiene otro destinatario.")
    except TemplateProbeValidation as exc:
        raise CampaignV2ContactGateConflict(str(exc)) from exc
    desired = set(phones)
    if campaign.source == DERIVED_SOURCE:
        try:
            assert_no_prior_or_pending_contact(
                phones=phones, session=session,
                exclude_campaign_id=int(child.campaign_v2_id),
            )
        except DerivedContactConflict as exc:
            raise CampaignV2ContactGateConflict(str(exc)) from exc
        return

    # Non-derived sends remain compatible with their previous repeat-contact
    # policy, but cannot race a HELD-derived freeze or resend its contacts.
    derived = session.query(MarketingCampaignV2RecipientORM).join(
        MarketingCampaignV2ORM,
        MarketingCampaignV2ORM.id == MarketingCampaignV2RecipientORM.campaign_id,
    ).filter(
        MarketingCampaignV2ORM.source == DERIVED_SOURCE,
        MarketingCampaignV2ORM.id != int(child.campaign_v2_id),
    ).all()
    if any(str(r.phone_mx10) in desired for r in derived):
        raise CampaignV2ContactGateConflict(
            "Destinatario reservado por una cohorte HELD derivada."
        )
