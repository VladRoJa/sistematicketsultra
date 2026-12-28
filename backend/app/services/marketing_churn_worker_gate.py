"""Final churn gate: called only for the verified Campaign V2 background claim."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.models.marketing import MarketingChurnContactORM as Contact, MarketingCampaignV2RecipientORM as Recipient
from app.models.warehouse import SociosVencidosCarteraORM as Episode, WarehouseAuditLogORM as Audit
from app.services.marketing_churn_operational_gates import (
    TIJUANA, ChurnOperationalBlocked, churn_settings, dependency_ready_branches,
    fresh_monthly_snapshots, verified_source_branches, require_pilot_sources,
)
from app.services.marketing_churn_preview_service import evaluate_monthly_churn
from app.services.marketing_contract_pause_gate import (
    ContractPauseBlocked, pause_settings, load_pause_evidence, assert_pause_binding,
)
from app.services.marketing_churn_eligibility import KPI_POLICY
from app.services.marketing_churn_template_plan import inspect_template_cohorts
from app.services.marketing_campaign_v2_dispatch_branch_service import CampaignV2DispatchBranchResolver
from app.services.marketing_phone import normalize_phone
from app.services.marketing_churn_campaign_service import churn_campaign_name, RECOVERY_AUDIT_ACTION
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.marketing import MarketingCampaignV2ProviderCampaignORM as Batch


def verify_churn_worker_claim(*, campaign: Any, child: Any, actor_id: int,
                              now: datetime, session: Any) -> None:
    day = now.astimezone(TIJUANA).date()
    settings = churn_settings(day)
    meta = (campaign.audience_definition_json or {}).get("source_metadata") or {}
    frozen = meta.get("churn_sources") or {}
    branch = meta.get("isolated_branch_key")
    stage = meta.get("churn_stage")
    if (settings is None or settings.mode != "SEND" or settings.actor_id != actor_id
            or meta.get("automation_job") != "reports.churn_mensual_iventas"
            or campaign.source != "EXCEL_IMPORT" or campaign.created_by_user_id != actor_id
            or meta.get("business_date") != day.isoformat()
            or branch not in settings.branches
            or campaign.name != churn_campaign_name(meta)
            or child.sucursal_canon != branch or child.campaign_v2_id != campaign.id
            or settings.template_ids.get(stage) != child.template_id
            or meta.get("template_id_at_freeze") != child.template_id):
        raise ChurnOperationalBlocked("CHURN_WORKER_AUTHORIZATION_INVALID")
    run = session.get(Audit, frozen.get("churn_run_id"))
    data = (run.details or {}) if run is not None else {}
    recovery = meta.get("churn_recovery")
    expected_action = RECOVERY_AUDIT_ACTION if recovery else "CHURN_WEEKLY_RUN"
    expected_source = "churn_recovery" if recovery else "reports_scheduler"
    if (run is None or run.action != expected_action or run.performed_by_user_id != actor_id
            or data.get("source") != expected_source or data.get("job_key") != meta["automation_job"]
            or data.get("business_date") != day.isoformat() or data.get("mode") != "SEND"
            or data.get("status") != "STARTED" or data.get("sources") != {
                k:v for k,v in frozen.items() if k != "churn_run_id"
            }):
        raise ChurnOperationalBlocked("CHURN_RUN_EVIDENCE_INVALID")
    if recovery:
        old_job = session.get(Job, recovery["source_job_id"])
        old_batches = session.query(Batch).filter(
            Batch.campaign_v2_id == recovery["source_campaign_id"]
        ).all()
        if (settings.pilot_limit or recovery["source_campaign_id"] == campaign.id
                or data.get("recovery") != recovery
                or data.get("recovered_campaign_id") != campaign.id
                or old_job is None or old_job.campaign_v2_id != recovery["source_campaign_id"]
                or old_job.status != "STOPPED" or old_job.stop_reason_code != "NO_ATTEMPT_VERIFIED"
                or old_job.last_accepted_child_id is not None or len(old_batches) != 1
                or any(b.status != "READY" or b.submit_started_at is not None
                       or b.submitted_at is not None or b.provider_campaign_id is not None
                       for b in old_batches)):
            raise ChurnOperationalBlocked("CHURN_RECOVERY_EVIDENCE_INVALID")
    if settings.pilot_limit:
        if frozen.get("pilot_limit") != settings.pilot_limit or stage not in {"A1", "B1"}:
            raise ChurnOperationalBlocked("PILOT_AUTHORIZATION_INVALID")
        require_pilot_sources(settings, frozen)
        if session.query(Contact).filter(Contact.business_date == day).count() > settings.pilot_limit:
            raise ChurnOperationalBlocked("PILOT_RECIPIENT_LIMIT_EXCEEDED")
    elif "pilot_limit" in frozen:
        raise ChurnOperationalBlocked("PILOT_AUTHORIZATION_INVALID")
    if branch not in dependency_ready_branches(day=day, settings=settings, session=session):
        raise ChurnOperationalBlocked("COLLECTION_NOT_ACCEPTED")
    snapshot_ids, _ = fresh_monthly_snapshots(now=now, max_age_minutes=settings.max_age_minutes, session=session)
    if snapshot_ids != frozen.get("fresh_expired_snapshot_ids"):
        raise ChurnOperationalBlocked("MONTHLY_EXPIRED_SNAPSHOT_CHANGED")
    result, candidates = evaluate_monthly_churn(
        business_date=day, date_to=day, fresh_expired_snapshot_ids=snapshot_ids, session=session,
    )
    sources = result["sources"]
    require_pilot_sources(settings, sources)
    if sources.get("kpi_snapshot_id") != frozen.get("kpi_snapshot_id"):
        raise ChurnOperationalBlocked("KPI_REFERENCE_CHANGED")
    if sources.get("current_active_snapshot_id") != frozen.get("current_active_snapshot_id"):
        raise ChurnOperationalBlocked("CURRENT_ACTIVE_SNAPSHOT_CHANGED")
    classification = sources.get("kpi_classification")
    if (not isinstance(classification, dict)
            or classification.get("policy") != KPI_POLICY
            or not classification.get("classification_sha256")
            or classification != frozen.get("kpi_classification")):
        raise ChurnOperationalBlocked("KPI_CLASSIFICATION_CHANGED")
    if branch not in verified_source_branches(now=now, settings=settings, session=session, sources=sources):
        raise ChurnOperationalBlocked("BRANCH_SOURCES_UNVERIFIED")
    contacts = session.query(Contact).filter(Contact.campaign_id == campaign.id).all()
    recipients = session.query(Recipient).filter(Recipient.campaign_id == campaign.id).all()
    by_id = {r.id:r for r in recipients}
    by_episode = {c.episode_id:c for c in candidates}
    episodes = {r.id:r for r in session.query(Episode).filter(
        Episode.id.in_([c.episode_id for c in contacts])
    ).all()}
    resolver = CampaignV2DispatchBranchResolver(session=session)
    if (not contacts or len(contacts) != len(recipients) or len(contacts) != child.recipient_count
            or len(by_id) != len(contacts) or set(by_id) != {c.recipient_id for c in contacts}):
        raise ChurnOperationalBlocked("CHURN_LEDGER_MISMATCH")
    for c in contacts:
        r = by_id[c.recipient_id]
        current = by_episode.get(c.episode_id)
        episode = episodes.get(c.episode_id)
        canonical = resolver.resolve(c.branch_key)
        if (c.status != "LINKED" or c.business_date != day or c.is_pilot != bool(settings.pilot_limit)
                or f"{c.segment}{c.stage}" != stage
                or current is None or episode is None or canonical is None or canonical.sucursal_canon != branch
                or current.member_id != c.member_id or current.segment != c.segment
                or current.branch_key != c.branch_key or r.member_id != c.member_id
                or r.socios_vencidos_cartera_id != c.episode_id
                or r.phone_mx10 != normalize_phone(episode.telefono_digits)
                or r.member_name != str(episode.nombre or "").strip()
                or r.member_pin != episode.pin):
            raise ChurnOperationalBlocked("CHURN_AUDIENCE_CHANGED")
    # Protect frozen recipients using the latest fresh internal capture,
    # without altering the frozen child or doing HTTP under the contact lock.
    try:
        pause_policy = pause_settings(day)
        binding = frozen.get("contract_pause")
        if pause_policy is None:
            if binding is not None:
                raise ContractPauseBlocked("CONTRACT_PAUSE_CONFIG_CHANGED")
        else:
            if pause_policy.mode != "ENFORCE" or not isinstance(binding, dict):
                raise ContractPauseBlocked("CONTRACT_PAUSE_WORKER_BINDING_REQUIRED")
            evidence = load_pause_evidence(settings=pause_policy, now=now,
                max_age_minutes=settings.max_age_minutes, actor_id=actor_id, session=session)
            assert_pause_binding(settings=pause_policy, evidence=evidence, binding=binding,
                member_ids=(c.member_id for c in contacts))
    except ContractPauseBlocked as exc:
        raise ChurnOperationalBlocked(str(exc)) from None
    inspection = inspect_template_cohorts(
        cohorts={branch:{stage:len(contacts)}}, template_ids=settings.template_ids, session=session,
    )
    if len(inspection) != 1 or inspection[0]["status"] != "CATALOG_MATCH_PRECHECK_ONLY":
        raise ChurnOperationalBlocked("CHURN_TEMPLATE_CHANGED")
