"""Shared suppression for recurring collections, retention and reactivation."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import os

from app.services.marketing_contract_pause_gate import (
    TZ, ContractPauseBlocked, pause_settings, load_pause_evidence, refresh_pause_evidence,
)
from app.services.marketing_contract_pause_preview import pause_decision

MODE_ENV = "MARKETING_CONTRACT_PAUSE_MODE"
MAX_AGE_MINUTES = 120


def marketing_pause_settings(day):
    settings = pause_settings(day, mode_env=MODE_ENV)
    if settings is not None and settings.mode != "ENFORCE":
        raise ContractPauseBlocked("MARKETING_PAUSE_MODE_INVALID")
    return settings


def _actor():
    try:
        actor = int(os.environ["WAREHOUSE_AUTOMATION_USER_ID"])
    except (KeyError, ValueError):
        raise ContractPauseBlocked("CONTRACT_PAUSE_ACTOR_UNCONFIGURED") from None
    if actor <= 0:
        raise ContractPauseBlocked("CONTRACT_PAUSE_ACTOR_UNCONFIGURED")
    return actor


def pause_block_message(exc):
    """Operator text for a request blocked by missing or invalid pause evidence."""
    code = str(exc)
    if code in {"CONTRACT_PAUSE_CAPTURE_MISSING", "CONTRACT_PAUSE_CAPTURE_STALE_OR_SCOPE_CHANGED"}:
        return ("No hay un listado válido de contratos en pausa de hoy o de ayer. "
                "Pide a Sistemas que lo actualice y vuelve a validar.")
    return f"No se pudo comprobar el listado de contratos en pausa. Avisa a Sistemas ({code})."


def current_marketing_pause(*, session, now=None, allow_previous_day=False):
    """Manual reactivation accepts yesterday's report; automated jobs keep the strict window."""
    at = now or datetime.now(timezone.utc)
    settings = marketing_pause_settings(at.astimezone(TZ).date())
    if settings is None:
        return None
    return load_pause_evidence(settings=settings, now=at,
                               max_age_minutes=None if allow_previous_day else MAX_AGE_MINUTES,
                               actor_id=_actor(), session=session,
                               allow_previous_day=allow_previous_day)


def refresh_marketing_pause(*, day, session, page=None, reportes_url=None):
    """Trusted existing job boundary only, never an HTTP route or dispatch lock."""
    settings = marketing_pause_settings(day)
    if settings is None:
        return None
    if datetime.now(timezone.utc).astimezone(TZ).date() != day:
        raise ContractPauseBlocked("CONTRACT_PAUSE_BUSINESS_DATE_CHANGED")
    actor = _actor()
    if page is None:
        capture_id = refresh_pause_evidence(settings=settings, day=day, actor_id=actor, session=session)
    else:
        from app.warehouse.services.contratos_pausados_extractor import fetch_contract_pauses
        from app.warehouse.services.contratos_pausados_storage import persist_contract_pause_capture
        session.rollback()
        try:
            capture = fetch_contract_pauses(page=page, reportes_url=reportes_url,
                date_from=settings.history_start, date_to=day)
            capture_id = persist_contract_pause_capture(capture, actor_id=actor)["capture_id"]
            session.expire_all()
        except Exception:
            session.rollback()
            raise ContractPauseBlocked("CONTRACT_PAUSE_REFRESH_FAILED") from None
    evidence = current_marketing_pause(session=session)
    if evidence is None or evidence.capture_id != capture_id:
        raise ContractPauseBlocked("CONTRACT_PAUSE_EVIDENCE_CHANGED")
    return evidence


def reactivation_scope(*, name, purpose, source=None):
    """Explicitly excludes dedicated churn/pass-conversion jobs from this path."""
    name = str(name or "").upper()
    if name.startswith(("RECUPERACION CHURN - ", "CONVERSION_PASES_AUTO_")):
        return False
    return (source == "EXPIRED_MEMBERS" or purpose == "REACTIVATION"
            or name.startswith(("WINBACK", "COBRANZA VENCIDA")))


def filter_rows(rows, *, evidence, member_id, phone, branch):
    """Suppress whole phone if any of its source identities is unsafe."""
    rows = tuple(rows)
    if evidence is None:
        return rows, []
    blocked = {}
    for row in rows:
        reason = pause_decision(member_id(row), evidence.member_ids)
        if reason != "NOT_REPORTED":
            p = phone(row)
            # A known pause dominates missing identity.
            if p not in blocked or reason == "CONTRACT_PAUSED_REPORTED":
                blocked[p] = reason
    counts = Counter()
    kept = []
    seen = set()
    for row in rows:
        p = phone(row)
        if p in blocked:
            key = (branch(row), p)
            if key not in seen:
                counts[(str(branch(row)), blocked[p])] += 1
                seen.add(key)
        else:
            kept.append(row)
    return tuple(kept), [
        {"branch": b, "reason": reason, "count": n}
        for (b, reason), n in sorted(counts.items())
    ]


def assert_current_members(*, evidence, member_ids):
    if evidence is not None and any(
        pause_decision(member, evidence.member_ids) != "NOT_REPORTED" for member in member_ids
    ):
        raise ContractPauseBlocked("CONTRACT_PAUSE_AUDIENCE_CHANGED")


def verify_protected_child(*, campaign, child, phones, session, now):
    """Final veto, using exact provider phones and the latest fresh report."""
    from app.models.marketing import MarketingCampaignV2RecipientORM as Recipient
    from app.services.marketing_retention_sequence import is_retention_campaign
    from app.services.marketing_phone import normalize_phone

    meta = (getattr(campaign, "audience_definition_json", None) or {}).get("source_metadata") or {}
    job = meta.get("automation_job")
    name = str(getattr(campaign, "name", "") or "")
    if job in {"reports.churn_mensual_iventas", "reports.pass_conversion_iventas"}:
        return
    automated = (
        job == "cobranza_recurrente_rechazados"
        or name.startswith("COBRANZA RECURRENTE RECHAZADOS - ")
        or is_retention_campaign(campaign, child)
    )
    if not automated and not reactivation_scope(
            name=name, purpose=getattr(campaign, "purpose", None),
            source=getattr(campaign, "source", None)):
        return
    evidence = current_marketing_pause(session=session, now=now, allow_previous_day=not automated)
    if evidence is None:
        return
    rows = session.query(Recipient).filter(
        Recipient.campaign_id == campaign.id, Recipient.phone_mx10.in_(phones),
    ).all()
    if len(rows) != len(phones) or {normalize_phone(r.phone_mx10) for r in rows} != set(phones):
        raise ContractPauseBlocked("CONTRACT_PAUSE_CHILD_IDENTITY_MISMATCH")
    # An older frozen audience can contain multiple source identities per phone.
    # Require every recorded identity to agree and be eligible.
    from app.services.marketing_contract_pause_preview import normalize_pause_identity
    for row in rows:
        ident = normalize_pause_identity(row.member_id)
        source_ids = {normalize_pause_identity(v.member_id) for v in row.evidence_rows}
        if source_ids != {ident} or ident is None:
            raise ContractPauseBlocked("CONTRACT_PAUSE_CHILD_IDENTITY_MISMATCH")
    assert_current_members(evidence=evidence, member_ids=(r.member_id for r in rows))
