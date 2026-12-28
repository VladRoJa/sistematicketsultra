"""Explicit same-Monday recovery of expired, provably unattempted churn cohorts.

Preview is read-only. Recovery creates fresh immutable campaign/audit evidence,
moves the existing weekly reservation (never duplicates it), and uses the normal
governed worker. No direct provider call. Fail closed on changes or uncertainty.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import time

from app import create_app
from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2ProviderCampaignORM as Batch,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingChurnContactORM as Contact,
)
from app.models.marketing_campaign_v2_background_job import (
    MarketingCampaignV2BackgroundJobORM as Job,
    MarketingCampaignV2BackgroundJobEventORM as Event,
)
from app.models.warehouse import SociosVencidosCarteraORM as Episode, WarehouseAuditLogORM as Audit
from app.services.marketing_campaign_v2_background_job_service import resolve_unattempted_review
from app.services.marketing_campaign_v2_contact_gate_service import acquire_campaign_v2_contact_gate
from app.services.marketing_campaign_v2_cobranza_send_service import enqueue_verified_campaign
from app.services.marketing_campaign_v2_excel_import_service import freeze_excel_campaign, preview_excel_campaign
from app.services.marketing_churn_campaign_service import (
    JOB_KEY, RECOVERY_AUDIT_ACTION, build_churn_import, churn_campaign_name,
    inspect_frozen_churn_preflight,
)
from app.services.marketing_churn_contact_evidence import classify_cohort_evidence, reconcile_churn_campaign
from app.services.marketing_churn_operational_gates import (
    TIJUANA, churn_settings, dependency_ready_branches, fresh_monthly_snapshots,
    verified_source_branches,
)
from app.services.marketing_churn_preview_service import evaluate_monthly_churn
from app.services.marketing_churn_sequence import ContactHistory, next_contact
from app.services.marketing_churn_weekly_plan import PlannedContact
from app.services.marketing_contract_pause_gate import pause_settings, load_pause_evidence
from app.services.marketing_contract_pause_preview import pause_decision
from app.services.marketing_phone import normalize_phone
from app.warehouse.jobs.churn_monthly_iventas_job import _require_actor


class RecoveryBlocked(RuntimeError):
    pass


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _now():
    return datetime.now(timezone.utc)


def _context(session):
    now = _now()
    day = now.astimezone(TIJUANA).date()
    settings = churn_settings(day)
    if settings is None or settings.mode != "SEND" or settings.pilot_limit:
        raise RecoveryBlocked("CHURN_RECOVERY_NOT_AUTHORIZED")
    _require_actor(settings, session)
    ids, _ = fresh_monthly_snapshots(now=now, max_age_minutes=settings.max_age_minutes, session=session)
    result, candidates = evaluate_monthly_churn(
        business_date=day, date_to=day, fresh_expired_snapshot_ids=ids, session=session,
    )
    sources = result["sources"]
    branches = verified_source_branches(now=now, settings=settings, session=session, sources=sources)
    branches &= dependency_ready_branches(day=day, settings=settings, session=session)
    policy = pause_settings(day)
    if policy is None or policy.mode != "ENFORCE":
        raise RecoveryBlocked("CHURN_RECOVERY_PAUSE_POLICY_REQUIRED")
    pause = load_pause_evidence(settings=policy, now=now, max_age_minutes=settings.max_age_minutes,
                                actor_id=settings.actor_id, session=session)
    sources = {**sources, "contract_pause": pause.binding(policy)}
    return day, settings, sources, branches, pause, {c.member_id: c for c in candidates}


def _selection_reason(*, contact, recipient, candidate, episode, pause, prior, day, settings):
    if contact.status != "LINKED" or contact.business_date != day:
        raise RecoveryBlocked("CHURN_RECOVERY_RESERVATION_CHANGED")
    if pause_decision(contact.member_id, pause.member_ids) != "NOT_REPORTED":
        return "PAUSE_EXCLUDED"
    if candidate is None:
        return "NO_LONGER_ELIGIBLE"
    if (candidate.episode_id != contact.episode_id or candidate.segment != contact.segment
            or candidate.branch_key != contact.branch_key):
        return "COHORT_CHANGED"
    if episode is None or normalize_phone(episode.telefono_digits) != recipient.phone_mx10:
        return "PHONE_CHANGED"
    decision = next_contact(day=day, episode_id=candidate.episode_id, segment=candidate.segment,
                            history=prior, cadence=settings.cadence)
    if decision.stage != contact.stage:
        return "SEQUENCE_CHANGED"
    return "ELIGIBLE"


def _plan(campaign_id, *, context, session):
    day, settings, sources, branches, pause, candidates = context
    campaign = session.get(Campaign, campaign_id)
    if campaign is None:
        raise RecoveryBlocked("CHURN_RECOVERY_SOURCE_MISSING")
    meta = (campaign.audience_definition_json or {}).get("source_metadata") or {}
    branch, stage = meta.get("isolated_branch_key"), meta.get("churn_stage")
    if (campaign.source != "EXCEL_IMPORT" or campaign.created_by_user_id != settings.actor_id
            or meta.get("automation_job") != JOB_KEY or meta.get("business_date") != day.isoformat()
            or meta.get("churn_recovery") is not None or branch not in branches
            or campaign.name != churn_campaign_name(meta)
            or settings.template_ids.get(stage) != meta.get("template_id_at_freeze")):
        raise RecoveryBlocked("CHURN_RECOVERY_SOURCE_INVALID")
    frozen = meta.get("churn_sources") or {}
    original_run = session.get(Audit, frozen.get("churn_run_id"))
    original_data = (original_run.details or {}) if original_run else {}
    if (original_run is None or original_run.action != "CHURN_WEEKLY_RUN"
            or original_run.performed_by_user_id != settings.actor_id
            or original_data.get("source") != "reports_scheduler"
            or original_data.get("status") != "STARTED"
            or original_data.get("job_key") != JOB_KEY
            or original_data.get("mode") != "SEND"
            or original_data.get("business_date") != day.isoformat()
            or original_data.get("sources") != {k: v for k, v in frozen.items() if k != "churn_run_id"}):
        raise RecoveryBlocked("CHURN_RECOVERY_ORIGINAL_AUDIT_INVALID")
    batches = session.query(Batch).filter(Batch.campaign_v2_id == campaign_id).all()
    jobs = session.query(Job).filter(Job.campaign_v2_id == campaign_id).order_by(Job.id).all()
    if len(batches) != 1 or not jobs:
        raise RecoveryBlocked("CHURN_RECOVERY_NO_EXPIRED_JOB")
    child = batches[0]
    expired_seen = False
    for job in jobs:
        events = session.query(Event.event_kind, Event.reason_code).filter(Event.job_id == job.id).order_by(Event.event_no).all()
        kinds = [e[0] for e in events]
        expired_seen |= any(e[1] == "START_DEADLINE_EXPIRED" for e in events)
        if (job.last_accepted_child_id is not None or job.status not in {"REVIEW_REQUIRED", "STOPPED"}
                or kinds not in (["ENQUEUED", "REVIEW_REQUIRED"], ["ENQUEUED", "STARTED", "REVIEW_REQUIRED"],
                                 ["ENQUEUED", "REVIEW_REQUIRED", "STOPPED"],
                                 ["ENQUEUED", "STARTED", "REVIEW_REQUIRED", "STOPPED"])
                or not any(e[1] == "START_DEADLINE_EXPIRED" for e in events)
                and job.stop_reason_code not in {"NO_ATTEMPT_VERIFIED", "UNEXPECTED_WORKER_FAILURE",
                                                "MONTHLY_EXPIRED_SNAPSHOT_CHANGED"}):
            raise RecoveryBlocked("CHURN_RECOVERY_JOB_HISTORY_UNSAFE")
    if not expired_seen:
        raise RecoveryBlocked("CHURN_RECOVERY_NO_EXPIRED_JOB")
    latest = jobs[-1]
    if latest.status == "STOPPED" and latest.stop_reason_code != "NO_ATTEMPT_VERIFIED":
        raise RecoveryBlocked("CHURN_RECOVERY_STOP_UNVERIFIED")
    if (child.status != "READY" or child.submit_started_at is not None or child.submitted_at is not None
            or child.provider_campaign_id is not None or child.submitted_by_user_id is not None
            or child.error_code is not None or child.support_ref is not None
            or bool(child.provider_response_json) or bool(child.retry_history_json)
            or int(child.retry_attempt_count or 0)):
        raise RecoveryBlocked("CHURN_RECOVERY_PROVIDER_EVIDENCE")
    contacts = session.query(Contact).filter(Contact.campaign_id == campaign_id).order_by(Contact.id).all()
    recipients = session.query(Recipient).filter(Recipient.campaign_id == campaign_id).all()
    if classify_cohort_evidence(campaign=campaign, contacts=contacts, recipients=recipients, batches=batches) != "LINKED":
        raise RecoveryBlocked("CHURN_RECOVERY_LEDGER_MISMATCH")
    by_id = {r.id: r for r in recipients}
    selected, excluded, episodes = [], [], []
    for c in contacts:
        r = by_id[c.recipient_id]
        candidate = candidates.get(c.member_id)
        episode = session.get(Episode, candidate.episode_id) if candidate else None
        prior = [ContactHistory(h.business_date, h.episode_id, h.segment, h.stage, h.status)
                 for h in session.query(Contact).filter(Contact.member_id == c.member_id,
                                                        Contact.id != c.id).all()]
        reason = _selection_reason(contact=c, recipient=r, candidate=candidate, episode=episode,
                                   pause=pause, prior=prior, day=day, settings=settings)
        if reason == "ELIGIBLE":
            selected.append((c, PlannedContact(candidate, c.stage)))
            episodes.append(episode)
        else:
            excluded.append((c, reason))
    identity = {"source_campaign_id": campaign_id, "source_job_id": int(latest.id)}
    evidence = {"identity": identity, "sources": sources,
                "selected": [int(c.id) for c, _ in selected],
                "excluded": [[int(c.id), reason] for c, reason in excluded]}
    return {"identity": identity, "branch": branch, "stage": stage,
            "template": meta["template_id_at_freeze"], "selected": selected,
            "excluded": excluded, "episodes": episodes, "fingerprint": _digest(evidence),
            "sources": sources}


def _summary(plan):
    return {**plan["identity"], "branch": plan["branch"], "stage": plan["stage"],
            "eligible": len(plan["selected"]), "excluded": len(plan["excluded"]),
            "exclusions": dict(Counter(reason for _, reason in plan["excluded"])),
            "fingerprint": plan["fingerprint"]}


def _transfer_reservations(*, selected, excluded, expected_rows, recovered):
    rows = {r.member_id: r for r in recovered.recipients}
    if len(rows) != len(selected) or set(rows) != set(expected_rows):
        raise RecoveryBlocked("CHURN_RECOVERY_IMPORT_CHANGED")
    # Validate every row before any mutation; caller's transaction is atomic.
    for c, _ in selected:
        r = rows[c.member_id]
        if r.phone_mx10 != expected_rows[c.member_id][1] or not r.id:
            raise RecoveryBlocked("CHURN_RECOVERY_IDENTITY_CHANGED")
    links = []
    for c, entry in selected:
        r = rows[c.member_id]
        links.append({"contact_id": int(c.id), "original_recipient_id": int(c.recipient_id),
                      "recovered_recipient_id": int(r.id)})
        r.socios_vencidos_cartera_id = entry.candidate.episode_id
        c.campaign_id, c.recipient_id = recovered.id, r.id
    for c, _ in excluded:
        c.status = "NOT_SENT"
    return links


def _freeze(campaign_id, expected, session):
    context = _context(session)
    day, settings, sources, _, _, _ = context
    pre = _plan(campaign_id, context=context, session=session)
    if pre["fingerprint"] != expected:
        raise RecoveryBlocked("CHURN_RECOVERY_PREVIEW_CHANGED")
    old_job_id = pre["identity"]["source_job_id"]
    # This service commits the audited no-attempt close; never replays HTTP.
    resolve_unattempted_review(campaign_id=campaign_id, job_id=old_job_id, actor_user_id=settings.actor_id,
                               confirmation=f"CONFIRMAR SIN ENVIO {campaign_id} {old_job_id}", session=session)
    try:
        acquire_campaign_v2_contact_gate(session)
        session.query(Campaign).filter(Campaign.id == campaign_id).with_for_update().one()
        context = _context(session)
        day, settings, sources, _, _, _ = context
        plan = _plan(campaign_id, context=context, session=session)
        if plan["fingerprint"] != expected:
            raise RecoveryBlocked("CHURN_RECOVERY_PREVIEW_CHANGED")
        selected, excluded = plan["selected"], plan["excluded"]
        identity = plan["identity"]
        branch, stage = plan["branch"], plan["stage"]
        details = {"source": "churn_recovery", "job_key": JOB_KEY, "business_date": day.isoformat(),
                   "mode": "SEND", "status": "STARTED" if selected else "NO_ELIGIBLE",
                   "sources": sources, "recovery": identity, "fingerprint": expected}
        audit = Audit(action=RECOVERY_AUDIT_ACTION, performed_by_user_id=settings.actor_id, details=details)
        session.add(audit)
        session.flush()
        audit_id = int(audit.id)
        def exclude():
            for c, _ in excluded:
                c.status = "NOT_SENT"
        exclusions = [{"contact_id": int(c.id), "recipient_id": int(c.recipient_id), "reason": reason}
                      for c, reason in excluded]
        if not selected:
            exclude()
            audit.details = {**details, "excluded": exclusions}
            session.commit()
            return None
        payload, expected_rows = build_churn_import(
            day=day, branch_key=selected[0][1].candidate.branch_key, stage=stage,
            planned=[entry for _, entry in selected], episodes=plan["episodes"],
        )
        meta = {"automation_job": JOB_KEY, "business_date": day.isoformat(),
                "isolated_branch_key": branch, "churn_stage": stage,
                "churn_recovery": identity, "churn_sources": {**sources, "churn_run_id": audit_id}}
        args = dict(file_bytes=payload, filename=f"churn_recovery_{campaign_id}.csv",
                    name=churn_campaign_name(meta), purpose="REACTIVATION", template_id=plan["template"],
                    allowed_sucursal_keys=[branch], session=session)
        preview = preview_excel_campaign(**args)
        if preview["unique_recipient_count"] != len(selected) or preview["blacklist_excluded_count"]:
            raise RecoveryBlocked("CHURN_RECOVERY_IMPORT_CHANGED")
        def transfer(active, recovered):
            links = _transfer_reservations(selected=selected, excluded=excluded,
                                           expected_rows=expected_rows, recovered=recovered)
            audit.details = {**details, "recovered_campaign_id": int(recovered.id),
                             "transferred": links, "excluded": exclusions}
        frozen = freeze_excel_campaign(**args, expected_preview_fingerprint=preview["preview_fingerprint"],
                                       created_by_user_id=settings.actor_id, source_metadata_extra=meta,
                                       before_commit=transfer)
        return int(frozen["campaign_id"])
    except Exception:
        session.rollback()
        raise


def _submit_and_wait(campaign_id, session):
    _, settings, _, _, _, _ = _context(session)
    campaign = session.get(Campaign, campaign_id)
    meta = campaign.audience_definition_json["source_metadata"]
    branch = meta["isolated_branch_key"]
    quote = inspect_frozen_churn_preflight(campaign_id=campaign_id, session=session)
    if quote["status"] != "QUOTED_NOT_AUTHORIZED":
        raise RecoveryBlocked("CHURN_RECOVERY_PREFLIGHT_BLOCKED")
    phones = {r[0] for r in session.query(Recipient.phone_mx10).filter(Recipient.campaign_id == campaign_id).all()}
    if len(phones) != quote["recipient_count"]:
        raise RecoveryBlocked("CHURN_RECOVERY_RECIPIENTS_CHANGED")
    queued = enqueue_verified_campaign(campaign=campaign, campaign_id=campaign_id, actor_user_id=settings.actor_id,
                                       allowed_sucursal_keys=[branch], session=session,
                                       expected_branch=branch, expected_phones=phones)
    ident = queued["job_id"]
    print(json.dumps({"recovered_campaign_id": campaign_id, "job_id": ident, "status": queued["status"]}), flush=True)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        session.rollback()
        job = session.get(Job, ident)
        if job.status == "COMPLETED":
            result = reconcile_churn_campaign(campaign_id=campaign_id, session=session)
            if result["status"] != "SUBMITTED":
                session.rollback()
                raise RecoveryBlocked("CHURN_RECOVERY_ACCEPTANCE_UNVERIFIED")
            session.commit()
            return result["contacts"]
        if job.status in {"REVIEW_REQUIRED", "STOPPED"}:
            raise RecoveryBlocked("CHURN_RECOVERY_JOB_BLOCKED")
        session.rollback()
        time.sleep(3)
    raise RecoveryBlocked("CHURN_RECOVERY_WAIT_TIMEOUT")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-ids", nargs="+", type=int, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--expected-digest")
    args = parser.parse_args()
    if len(set(args.campaign_ids)) != len(args.campaign_ids) or any(i <= 0 for i in args.campaign_ids):
        parser.error("Campaign IDs must be unique positive integers")
    app = create_app()
    with app.app_context():
        s = db.session
        context = _context(s)
        summaries = [_summary(_plan(i, context=context, session=s)) for i in sorted(args.campaign_ids)]
        digest = _digest(summaries)
        print(json.dumps({"campaigns": summaries, "digest": digest, "send_authorized": args.execute and digest == args.expected_digest}), flush=True)
        s.rollback()
        if not args.execute:
            return
        if digest != args.expected_digest:
            raise RecoveryBlocked("CHURN_RECOVERY_PREVIEW_CHANGED")
        for item in summaries:
            if s.query(Job.id).filter(Job.status.in_(("QUEUED", "RUNNING", "STOP_REQUESTED"))).first():
                raise RecoveryBlocked("CHURN_RECOVERY_QUEUE_BUSY")
            s.rollback()
            cid = _freeze(item["source_campaign_id"], item["fingerprint"], s)
            if cid is not None:
                print(json.dumps({"source_campaign_id": item["source_campaign_id"], "recovered_campaign_id": cid}), flush=True)
                accepted = _submit_and_wait(cid, s)
                print(json.dumps({"recovered_campaign_id": cid, "accepted": accepted}), flush=True)


if __name__ == "__main__":
    main()
