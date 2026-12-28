"""Read-only Control de Automatizaciones evidence for monthly churn."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Any

from app.extensions import db
from app.services.marketing_churn_cohort_omission import valid_omission
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign,
    MarketingCampaignV2ProviderCampaignORM as Batch,
    MarketingCampaignV2RecipientORM as Recipient,
    MarketingChurnContactORM as Contact,
)
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.warehouse import (
    WarehouseAuditLogORM as Audit, SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
)

JOB_KEY = "reports.churn_mensual_iventas"
ACTION = "CHURN_WEEKLY_RUN"


def _query(session):
    return session.query(Audit).filter(
        Audit.action == ACTION,
        Audit.details["source"].as_string() == "reports_scheduler",
        Audit.details["job_key"].as_string() == JOB_KEY,
    )


def _iso(value):
    return value.astimezone(timezone.utc).isoformat() if value and value.tzinfo else None


def _group(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[key(row)].append(row)
    return result


def _linked_recovery(*, original, audit, recovered, contacts, recipients, batches, jobs):
    """Return a recovery only when the persisted transfer covers the original audience.

    An unfinished or rejected replacement still requires review. Never count both
    the original and the replacement as accepted, or infer acceptance from a job.
    """
    data = audit.details or {}
    src = (original.audience_definition_json or {}).get("source_metadata") or {}
    identity = data.get("recovery") or {}
    cid = original.id
    old_jobs = jobs.get(cid, [])
    old_batches = batches.get(cid, [])
    latest = max(old_jobs, key=lambda j: j.id) if old_jobs else None
    if (identity.get("source_campaign_id") != cid or not latest
            or identity.get("source_job_id") != latest.id
            or latest.status != "STOPPED" or latest.stop_reason_code != "NO_ATTEMPT_VERIFIED"
            or any(j.last_accepted_child_id is not None or j.status != "STOPPED" for j in old_jobs)
            or len(old_batches) != 1):
        return None
    child = old_batches[0]
    if (child.status != "READY" or child.submit_started_at is not None
            or child.submitted_at is not None or child.provider_campaign_id is not None
            or child.submitted_by_user_id is not None or child.error_code is not None
            or child.support_ref is not None or child.provider_response_json
            or child.retry_history_json or int(child.retry_attempt_count or 0)):
        return None
    original_rows = {r.id: r for r in recipients.get(cid, [])}
    excluded = data.get("excluded") or []
    transferred = data.get("transferred") or []
    if (not isinstance(excluded, list) or not isinstance(transferred, list)
            or any(not isinstance(x, dict) for x in excluded + transferred)):
        return None
    original_ids = [x.get("recipient_id") for x in excluded] + [x.get("original_recipient_id") for x in transferred]
    contact_ids = [x.get("contact_id") for x in excluded + transferred]
    if (not original_rows or len(original_ids) != len(original_rows)
            or set(original_ids) != set(original_rows) or len(set(contact_ids)) != len(contact_ids)
            or any(type(i) is not int for i in contact_ids)
            or len(original_rows) != child.recipient_count):
        return None
    excluded_contacts = {c.id: c for c in contacts.get(cid, [])}
    if set(excluded_contacts) != {x.get("contact_id") for x in excluded}:
        return None
    for x in excluded:
        c = excluded_contacts[x["contact_id"]]
        if (not x.get("reason") or c.status != "NOT_SENT" or c.recipient_id != x["recipient_id"]
                or c.member_id != original_rows[c.recipient_id].member_id):
            return None
    if not transferred:
        if data.get("status") == "NO_ELIGIBLE" and not recovered and not data.get("recovered_campaign_id"):
            return ("EXCLUDED", [], len(excluded))
        return None
    if not recovered or data.get("status") != "STARTED" or recovered.id != data.get("recovered_campaign_id"):
        return None
    meta = (recovered.audience_definition_json or {}).get("source_metadata") or {}
    if (meta.get("churn_recovery") != identity
            or (meta.get("churn_sources") or {}).get("churn_run_id") != audit.id
            or any(meta.get(k) != src.get(k) for k in
                   ("automation_job", "business_date", "isolated_branch_key", "churn_stage"))):
        return None
    new_contacts = {c.id: c for c in contacts.get(recovered.id, [])}
    new_rows = {r.id: r for r in recipients.get(recovered.id, [])}
    if (set(new_contacts) != {x.get("contact_id") for x in transferred}
            or len(new_rows) != len(transferred)
            or set(new_rows) != {x.get("recovered_recipient_id") for x in transferred}):
        return None
    for x in transferred:
        c = new_contacts[x["contact_id"]]
        if (c.recipient_id != x["recovered_recipient_id"]
                or c.member_id != original_rows[x["original_recipient_id"]].member_id
                or c.member_id != new_rows[c.recipient_id].member_id):
            return None
    return ("REPLACED", list(new_contacts.values()), len(excluded))


def _read_start(start, session) -> dict:
    from app.services.marketing_churn_contact_evidence import classify_cohort_evidence
    data = start.details or {}
    day = data.get("business_date")
    mode = data.get("mode")
    rows = _query(session).filter(
        Audit.details["start_run_id"].as_integer() == start.id,
        Audit.details["business_date"].as_string() == day,
        Audit.details["mode"].as_string() == mode,
    ).order_by(Audit.id).all()
    final = next((r for r in reversed(rows) if (r.details or {}).get("status") in
                  {"QUEUE_PHASE_FINISHED", "PREVIEW_COMPLETED"}), None)
    cohort_rows = [r for r in rows if (r.details or {}).get("status") == "COHORT"
                   and isinstance(r.details.get("cohort"), dict)]
    audit_cohorts = [r.details["cohort"] for r in cohort_rows]
    campaigns = session.query(Campaign).filter(
        Campaign.audience_definition_json["source_metadata"]["automation_job"].as_string() == JOB_KEY,
        Campaign.audience_definition_json["source_metadata"]["churn_sources"]["churn_run_id"].as_integer() == start.id,
    ).all() if mode == "SEND" else []
    original_ids = [c.id for c in campaigns]
    recoveries = session.query(Audit).filter(
        Audit.action == "CHURN_RECOVERY_RUN",
        Audit.details["source"].as_string() == "churn_recovery",
        Audit.details["job_key"].as_string() == JOB_KEY,
        Audit.details["business_date"].as_string() == day,
        Audit.details["mode"].as_string() == "SEND",
        Audit.details["recovery"]["source_campaign_id"].as_integer().in_(original_ids),
    ).all() if original_ids else []
    recovery_by_source = _group(recoveries, lambda r: r.details["recovery"]["source_campaign_id"])
    replacement_ids = {r.details.get("recovered_campaign_id") for r in recoveries
                       if type(r.details.get("recovered_campaign_id")) is int}
    replacements = {c.id: c for c in session.query(Campaign).filter(
        Campaign.id.in_(replacement_ids)).all()} if replacement_ids else {}
    ids = original_ids + list(replacement_ids)
    contacts = _group(session.query(Contact).filter(Contact.campaign_id.in_(ids)).all(), lambda r:r.campaign_id) if ids else {}
    recipients = _group(session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all(), lambda r:r.campaign_id) if ids else {}
    batches = _group(session.query(Batch).filter(Batch.campaign_v2_id.in_(ids)).all(), lambda r:r.campaign_v2_id) if ids else {}
    jobs = _group(session.query(Job).filter(Job.campaign_v2_id.in_(ids)).all(), lambda r:r.campaign_v2_id) if ids else {}
    stats = Counter()
    accepted = {}
    for campaign in campaigns:
        cid = campaign.id
        members = contacts.get(cid, [])
        recovery_rows = recovery_by_source.get(cid, [])
        recovered = False
        if recovery_rows:
            audit = recovery_rows[0]
            replacement = replacements.get(audit.details.get("recovered_campaign_id"))
            link = _linked_recovery(original=campaign, audit=audit, recovered=replacement,
                                    contacts=contacts, recipients=recipients, batches=batches, jobs=jobs) if len(recovery_rows) == 1 else None
            if link is None:
                stats["cohorts_review"] += 1
                continue
            kind, members, excluded = link
            stats["recipients_recovery_excluded"] += excluded
            if kind == "EXCLUDED":
                stats["cohorts_recovered"] += 1
                continue
            campaign = replacement
            cid = campaign.id
            recovered = True
        evidence = classify_cohort_evidence(campaign=campaign, contacts=members,
                                            recipients=recipients.get(cid, []), batches=batches.get(cid, []))
        raw_jobs = jobs.get(cid, [])
        latest = max(raw_jobs, key=lambda j:j.id) if raw_jobs else None
        if evidence == "SUBMITTED":
            stats["cohorts_submitted"] += 1
            stats["recipients_submitted"] += len(members)
            if recovered:
                stats["cohorts_recovered"] += 1
                stats["recipients_recovered"] += len(members)
            stamp = batches[cid][0].submitted_at
            for member in members:
                accepted[member.member_id] = stamp
        elif evidence == "NOT_SENT":
            stats["cohorts_not_sent"] += 1
        elif latest and latest.status in {"QUEUED","RUNNING","STOP_REQUESTED"} and evidence == "LINKED":
            stats["cohorts_pending"] += 1
        else:
            stats["cohorts_review"] += 1
    stats["cohorts_frozen"] = len(campaigns)
    # A failed/skipped cohort without a frozen campaign remains visible.
    actual_ids = set(original_ids)
    stats["cohorts_blocked"] = 0
    for cohort_row in cohort_rows:
        c = cohort_row.details["cohort"]
        if c.get("campaign_id") in actual_ids or c.get("status") == "PREVIEW_READY":
            continue
        if valid_omission(start, cohort_row, rows, campaigns):
            stats["cohorts_omitted_authorized"] += 1
            stats["recipients_omitted_authorized"] += c["recipients"]
        else:
            stats["cohorts_blocked"] += 1
    stats["cohorts_preview_ready"] = sum(c.get("status") == "PREVIEW_READY" for c in audit_cohorts)
    # Current paid active status after provider acceptance, not causal attribution.
    if accepted:
        snap = session.query(ActiveSnapshot).filter(
            ActiveSnapshot.report_type_key == "socios_activos",
            ActiveSnapshot.snapshot_kind == "daily", ActiveSnapshot.is_canonical.is_(True),
            ActiveSnapshot.row_count_rejected == 0, ActiveSnapshot.row_count_valid > 0,
        ).order_by(ActiveSnapshot.cutoff_date.desc(), ActiveSnapshot.captured_at.desc(), ActiveSnapshot.id.desc()).first()
        if snap and snap.captured_at and snap.captured_at.tzinfo:
            eligible_ids = [k for k,v in accepted.items() if v and v.tzinfo and snap.captured_at > v]
            observed = set()
            for offset in range(0,len(eligible_ids),1000):
                observed.update(r[0] for r in session.query(ActiveRow.id_socio).filter(
                    ActiveRow.snapshot_id == snap.id,
                    ActiveRow.aplica_kpi.is_(True), ActiveRow.id_socio.in_(eligible_ids[offset:offset+1000]),
                ).all())
            stats["members_paid_active_after_acceptance"] = len(observed)
            stats["members_with_later_active_cut"] = len(eligible_ids)
    final_counts = (final.details or {}).get("counts", {}) if final else {}
    if mode == "PREVIEW":
        state = "COMPLETED" if final and not stats["cohorts_blocked"] and not final_counts.get("excluded_branch_recipients",0) else "PARTIAL"
    elif not final or stats["cohorts_review"] or stats["cohorts_blocked"] or stats["cohorts_not_sent"] or final_counts.get("excluded_branch_recipients",0):
        state = "PARTIAL"
    elif stats["cohorts_pending"]:
        state = "RUNNING"
    else:
        state = "COMPLETED"
    return {
        "run_id": int(start.id), "business_date": day, "status_raw": state,
        "started_at_utc": _iso(start.created_at),
        "finished_at_utc": None,
        "observed_at_utc": _iso((rows[-1] if rows else start).created_at),
        "evidence_type": "CHURN_PREVIEW_ONLY" if mode == "PREVIEW" else "CHURN_AUDIT_AND_PROVIDER_JOBS",
        "is_canonical": None, "is_current": None, "trigger_source": "reports_scheduler",
        "error_available": state == "PARTIAL",
        "counts": {**{k:v for k,v in final_counts.items() if k in {"potential","sequence_potential","excluded_branch_recipients","sequence_blocked_recipients","excluded_contract_pause_recipients","cohorts"} and type(v) is int}, **dict(stats)},
    }


def list_churn_runs(*, limit: int, offset: int) -> dict:
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise ValueError("Invalid churn run pagination")
    session = db.session
    starts = _query(session).filter(Audit.details["status"].as_string() == "STARTED").order_by(
        Audit.id.desc()).offset(offset).limit(limit+1).all()
    return {"coverage":"DOMAIN_RUNS", "rows":[_read_start(r,session) for r in starts[:limit]],
            "has_more":len(starts)>limit, "limit":limit, "offset":offset}


def churn_day_runs(day: date) -> list[dict]:
    session = db.session
    starts = _query(session).filter(Audit.details["status"].as_string() == "STARTED",
        Audit.details["business_date"].as_string() == day.isoformat()).order_by(Audit.id.desc()).all()
    return [_read_start(r,session) for r in starts]

def _diagnostic(run):
    return {"job_key":JOB_KEY,"run_id":run["run_id"],"business_date":run["business_date"],
            "status":run["status_raw"],"started_at_utc":run["started_at_utc"],
            "finished_at_utc":run["finished_at_utc"],"diagnostic_state":"STRUCTURED_COUNTERS_ONLY",
            "sanitized_message":"Churn: evidencia de cohortes, no entrega ni atribucion causal. Revisar bloqueos y Campaign V2.",
            "log_state":"LOG_NOT_AVAILABLE","log_lines":[],"truncated":False,
            "counts":run["counts"]}


def churn_run_diagnostic(run_id):
    start = _query(db.session).filter(Audit.id == run_id, Audit.details["status"].as_string() == "STARTED").first()
    return _diagnostic(_read_start(start,db.session)) if start else None


def churn_last_error(day=None):
    runs = churn_day_runs(day) if day is not None else list_churn_runs(limit=10,offset=0)["rows"]
    for run in runs:
        if run["status_raw"] == "PARTIAL":
            return {**_diagnostic(run),"failure_recency":"HISTORICAL_OR_ACTIVE_UNVERIFIED"}
    return {"job_key":JOB_KEY,"run_id":None,"business_date":day.isoformat() if day else None,
            "diagnostic_state":"LOG_NOT_AVAILABLE","sanitized_message":"No hay fallo observado en el alcance consultado.",
            "log_lines":[],"truncated":False}
