"""Read-only retention audit + exact Campaign V2 evidence; no PII or sends."""
from collections import Counter, defaultdict
from datetime import date, datetime, timezone

from app.extensions import db
from app.models.marketing import (
    MarketingCampaignV2ORM as Campaign, MarketingCampaignV2RecipientORM as Recipient,
    MarketingCampaignV2ProviderCampaignORM as Child, MarketingRetentionPreviewRunORM as Run,
)
from app.models.marketing_campaign_v2_background_job import MarketingCampaignV2BackgroundJobORM as Job
from app.models.warehouse import WarehouseAuditLogORM as Audit
from app.services.marketing_retention_contact_history import classify_campaign
from app.services.marketing_retention_sequence import (
    JOB_KEY, DISPATCH_MANDATE_ACTION as ACTION, OPERATIONAL_PREVIEW_ACTION as AUDIT_ACTION,
    SCHEDULER_BLOCK_ACTION as BLOCK_ACTION,
)

_PENDING = {"QUEUED", "RUNNING", "STOP_REQUESTED"}


def _query(session):
    return session.query(Audit).filter(
        Audit.action.in_((ACTION, AUDIT_ACTION, BLOCK_ACTION)),
        Audit.details["job_key"].as_string() == JOB_KEY,
    )


def _iso(value):
    return value.astimezone(timezone.utc).isoformat() if value and value.tzinfo else None


def _group(rows, attr):
    result = defaultdict(list)
    for row in rows:
        result[getattr(row, attr)].append(row)
    return result


def _safe_counts(data, keys):
    return {k: data[k] for k in keys if type(data.get(k)) is int and data[k] >= 0}


def _read_mandate(row, session):
    data = row.details or {}
    groups = data.get("groups") or []
    meta = Campaign.audience_definition_json["source_metadata"]
    campaigns = session.query(Campaign).filter(
        meta["retention_mandate_id"].as_integer() == row.id,
        meta["automation_job"].as_string() == JOB_KEY,
    ).all()
    ids = [c.id for c in campaigns]
    recipients = _group(session.query(Recipient).filter(Recipient.campaign_id.in_(ids)).all(), "campaign_id") if ids else {}
    children = _group(session.query(Child).filter(Child.campaign_v2_id.in_(ids)).all(), "campaign_v2_id") if ids else {}
    jobs = _group(session.query(Job).filter(Job.campaign_v2_id.in_(ids)).all(), "campaign_v2_id") if ids else {}
    by_name = _group(campaigns, "name")
    counts = Counter(groups_expected=len(groups), recipients_prepared=sum(g["recipients"] for g in groups),
                     potential_recipients=data["potential_recipients"])
    branches = []
    expected_names = {g["campaign_name"] for g in groups}
    counts["groups_review"] += sum(c.name not in expected_names for c in campaigns)
    for spec in groups:
        matched = by_name[spec["campaign_name"]]
        state, reason, job_status = "REVIEW_REQUIRED", "CAMPAIGN_MISSING_OR_AMBIGUOUS", None
        if len(matched) == 1:
            c = matched[0]
            latest = max(jobs[c.id], key=lambda j: j.id, default=None)
            job_status = latest.status if latest else None
            frozen = recipients[c.id]
            events = classify_campaign(c, frozen, children[c.id])
            exact = (len(frozen) == spec["recipients"] == len(events)
                     and len({e.member_id for e in events if e.member_id}) == spec["recipients"]
                     and (c.audience_definition_json or {}).get("source_metadata", {}).get("retention_group") == spec)
            if exact and all(e.status == "SUBMITTED" and e.stage == spec["stage"] for e in events):
                state, reason = "SUBMITTED", None
                counts["recipients_submitted"] += len(events)
            elif job_status in _PENDING:
                state, reason = "PENDING", None
            elif exact and all(e.status == "NOT_SENT" for e in events):
                state, reason = "NOT_SENT", "PROVIDER_REJECTION_CONFIRMED"
            else:
                reason = "CONTACT_EVIDENCE_UNRESOLVED"
        counts[{"SUBMITTED":"groups_submitted","PENDING":"groups_pending","NOT_SENT":"groups_not_sent",
                "REVIEW_REQUIRED":"groups_review"}[state]] += 1
        branches.append({"branch": spec["branch"], "branch_id": spec["branch_id"], "stage": spec["stage"],
                         "status": state, "recipients": spec["recipients"], "reason_code": reason,
                         "job_status": job_status})
    omitted = data.get("omitted_branches") or []
    counts["branches_omitted"] = len(omitted)
    counts["recipients_omitted"] = sum(b["excluded_recipients"] for b in omitted)
    counts["recipients_held"] = max(0, counts["potential_recipients"] - counts["recipients_prepared"])
    for b in omitted:
        branches.append({"branch": str(b["branch_id"]), "branch_id": b["branch_id"],
                         "status": "SKIPPED", "recipients": b["excluded_recipients"],
                         "reason_code": "SAME_DAY_ATTENDANCE_BRANCH_COVERAGE_MISSING", "job_status": None})
    for b in data.get("held_groups") or []:
        branches.append({"branch": b.get("branch") or str(b["branch_id"]), "branch_id": b["branch_id"],
                         "stage": b["stage"], "status": "HELD", "recipients": b["potential_recipients"],
                         "reason_code": b.get("operational_status") or b["status"], "job_status": None})
    status = ("PARTIAL" if counts["groups_review"] or counts["groups_not_sent"] else
              "RUNNING" if counts["groups_pending"] else
              "PARTIAL" if omitted or counts["recipients_held"] or not groups else "COMPLETED")
    return status, dict(counts), branches, data.get("maximum_estimated_usd"), data.get("budget_limit_usd")


def _read(row, session):
    data = row.details or {}
    mode = data.get("mode")
    branches = []
    maximum = limit = None
    if row.action == ACTION:
        status, counts, branches, maximum, limit = _read_mandate(row, session)
        evidence = "RETENTION_MANDATE_AND_PROVIDER_JOBS"
    elif row.action == AUDIT_ACTION:
        summary = data.get("summary") or {}
        counts = _safe_counts(data, ("candidate_count", "potential_recipients"))
        counts.update(_safe_counts(summary, ("groups", "capacity_reviewed_recipients", "capacity_held_recipients")))
        maximum, limit = summary.get("maximum_potential_estimated_usd"), summary.get("budget_limit_usd")
        status = ("COMPLETED" if summary.get("budget_status") == "BUDGET_WITHIN_LIMIT"
                  and counts.get("potential_recipients") == counts.get("capacity_reviewed_recipients")
                  else "PARTIAL")
        evidence = "RETENTION_PREVIEW_ONLY"
    else:
        counts, status, evidence = {}, "PARTIAL", "RETENTION_BLOCKED_ATTEMPT"
    run_id = data.get("run_id")
    cohort = session.get(Run, run_id) if type(run_id) is int else None
    counts["followups_completed"] = len(set((cohort.followups or {}).keys()) & {"7", "15", "30"}) if cohort else 0
    return {"run_id": int(row.id), "business_date": data.get("business_date"),
            "started_at_utc": _iso(row.created_at), "finished_at_utc": None,
            "observed_at_utc": _iso(row.created_at), "status_raw": status,
            "is_current": None, "is_canonical": None, "trigger_source": data.get("source"),
            "error_available": status == "PARTIAL", "counts": counts, "evidence_type": evidence,
            "retention": {"mode": mode, "cutoff_date": data.get("cutoff_date"),
                          "maximum_estimated_usd": maximum, "budget_limit_usd": limit,
                          "reason_code": data.get("reason") if row.action == BLOCK_ACTION else None,
                          "branches": branches}}


def list_retention_runs(*, limit, offset):
    if not 1 <= limit <= 100 or not 0 <= offset <= 10000:
        raise ValueError("Invalid retention run pagination")
    session = db.session
    rows = _query(session).order_by(Audit.id.desc()).offset(offset).limit(limit+1).all()
    return {"coverage":"DOMAIN_RUNS", "rows":[_read(r,session) for r in rows[:limit]],
            "has_more":len(rows)>limit, "limit":limit, "offset":offset}


def retention_day_runs(day: date):
    session = db.session
    rows = _query(session).filter(Audit.details["business_date"].as_string()==day.isoformat()).order_by(Audit.id.desc()).all()
    return [_read(r,session) for r in rows]


def _diagnostic(run):
    return {"job_key":JOB_KEY, "run_id":run["run_id"], "business_date":run["business_date"],
            "status":run["status_raw"], "diagnostic_state":"STRUCTURED_COUNTERS_ONLY",
            "sanitized_message":"Retencion: aceptacion por proveedor, no entrega ni atribucion causal. Revisar omisiones y Campaign V2.",
            "log_state":"LOG_NOT_AVAILABLE", "log_lines":[], "truncated":False,
            "counts":run["counts"], "retention":run["retention"]}


def retention_run_diagnostic(run_id):
    row = _query(db.session).filter(Audit.id==run_id).first()
    return _diagnostic(_read(row,db.session)) if row else None


def retention_last_error(day=None):
    runs = retention_day_runs(day) if day else list_retention_runs(limit=10,offset=0)["rows"]
    for run in runs:
        if run["status_raw"] == "PARTIAL":
            return {**_diagnostic(run), "failure_recency":"HISTORICAL_OR_ACTIVE_UNVERIFIED"}
    return {"job_key":JOB_KEY, "run_id":None, "business_date":day.isoformat() if day else None,
            "diagnostic_state":"LOG_NOT_AVAILABLE", "sanitized_message":"Sin fallo observado.",
            "log_lines":[], "truncated":False}
