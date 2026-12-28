"""Operator-authorized no-send decision for an unfrozen template-blocked churn cohort."""
from __future__ import annotations

import argparse
from datetime import date
import json

from app.extensions import db
from app.models.marketing import MarketingCampaignV2ORM as Campaign
from app.models.warehouse import WarehouseAuditLogORM as Audit

JOB_KEY = "reports.churn_mensual_iventas"
OMISSION_STATUS = "COHORT_OMISSION_AUTHORIZED"
OMISSION_REASON = "OPERATOR_DECLINED_LATE_SEND"


def omittable_cohort(cohort: dict) -> bool:
    return (
        isinstance(cohort, dict)
        and cohort.get("status") == "TEMPLATE_APPROVAL_UNVERIFIED"
        and cohort.get("campaign_id") is None and cohort.get("job_id") is None
        and isinstance(cohort.get("branch"), str) and bool(cohort["branch"])
        and isinstance(cohort.get("stage"), str) and cohort["stage"] in
            {f"{segment}{stage}" for segment in "AB" for stage in range(1, 5)}
        and type(cohort.get("recipients")) is int and cohort["recipients"] > 0
    )


def matches_cohort_campaign(campaign, cohort: dict) -> bool:
    meta = (campaign.audience_definition_json or {}).get("source_metadata") or {}
    return (meta.get("isolated_branch_key") == cohort.get("branch")
            and meta.get("churn_stage") == cohort.get("stage"))


def omission_details(start, cohort_row) -> dict:
    return {
        "source": "reports_scheduler", "job_key": JOB_KEY,
        "business_date": start.details["business_date"], "mode": "SEND",
        "status": OMISSION_STATUS, "start_run_id": int(start.id),
        "cohort_audit_id": int(cohort_row.id),
        "cohort": dict(cohort_row.details["cohort"]),
        "decision_source": "operator", "reason_code": OMISSION_REASON,
        "send_authorized": False,
    }


def valid_omission(start, cohort_row, rows, campaigns) -> bool:
    data = cohort_row.details or {}
    cohort = data.get("cohort") or {}
    if (start.details.get("mode") != "SEND" or data.get("status") != "COHORT"
            or not omittable_cohort(cohort)
            or any(matches_cohort_campaign(c, cohort) for c in campaigns)):
        return False
    decisions = [r for r in rows if (r.details or {}).get("status") == OMISSION_STATUS
                 and r.details.get("cohort_audit_id") == cohort_row.id]
    return (len(decisions) == 1
            and decisions[0].performed_by_user_id == start.performed_by_user_id
            and decisions[0].details == omission_details(start, cohort_row))


def authorize_omission(*, day: date, branch: str, stage: str, expected_recipients: int,
                       actor_id: int, execute: bool, session) -> dict:
    # Reuse the domain's lineage and authorization, but do not touch dispatch or sources.
    from app.services.automation_control.churn_observation_service import _query, ACTION
    from app.services.marketing_campaign_v2_contact_gate_service import acquire_campaign_v2_contact_gate
    from app.services.marketing_churn_operational_gates import churn_settings
    from app.services.marketing_access import resolve_marketing_access
    from app.models.user_model import UserORM

    settings = churn_settings(day)
    if not settings or settings.mode != "SEND" or actor_id != settings.actor_id:
        raise ValueError("CHURN_OMISSION_ACTOR_OR_CONFIGURATION_INVALID")
    access = resolve_marketing_access(session.get(UserORM, actor_id))
    if not all((access.is_global, access.can_manage_campaigns, access.can_manage_dispatch_config)):
        raise ValueError("CHURN_OMISSION_ACTOR_UNAUTHORIZED")
    if expected_recipients <= 0:
        raise ValueError("CHURN_OMISSION_COUNT_INVALID")
    if execute:
        acquire_campaign_v2_contact_gate(session)
    query = _query(session).filter(
        Audit.details["business_date"].as_string() == day.isoformat(),
        Audit.details["mode"].as_string() == "SEND",
        Audit.details["status"].as_string() == "STARTED",
    )
    starts = (query.with_for_update() if execute else query).all()
    if len(starts) != 1 or starts[0].performed_by_user_id != actor_id:
        raise ValueError("CHURN_OMISSION_RUN_NOT_UNIQUE_OR_UNAUTHORIZED")
    start = starts[0]
    rows = _query(session).filter(
        Audit.details["start_run_id"].as_integer() == start.id,
        Audit.details["business_date"].as_string() == day.isoformat(),
        Audit.details["mode"].as_string() == "SEND",
    ).order_by(Audit.id).all()
    if not any(r.details.get("status") == "QUEUE_PHASE_FINISHED" for r in rows):
        raise ValueError("CHURN_OMISSION_QUEUE_NOT_FINISHED")
    cohorts = [r for r in rows if r.details.get("status") == "COHORT"
               and (r.details.get("cohort") or {}).get("branch") == branch
               and (r.details.get("cohort") or {}).get("stage") == stage]
    if len(cohorts) != 1:
        raise ValueError("CHURN_OMISSION_COHORT_NOT_UNIQUE")
    cohort_row = cohorts[0]
    cohort = cohort_row.details["cohort"]
    if not omittable_cohort(cohort) or cohort["recipients"] != expected_recipients:
        raise ValueError("CHURN_OMISSION_COHORT_CHANGED_OR_NOT_ELIGIBLE")
    campaigns = session.query(Campaign).filter(
        Campaign.audience_definition_json["source_metadata"]["automation_job"].as_string() == JOB_KEY,
        Campaign.audience_definition_json["source_metadata"]["business_date"].as_string() == day.isoformat(),
        Campaign.audience_definition_json["source_metadata"]["isolated_branch_key"].as_string() == branch,
        Campaign.audience_definition_json["source_metadata"]["churn_stage"].as_string() == stage,
    ).all()
    if campaigns:
        raise ValueError("CHURN_OMISSION_CAMPAIGN_EXISTS")
    previous = [r for r in rows if r.details.get("status") == OMISSION_STATUS
                and r.details.get("cohort_audit_id") == cohort_row.id]
    if previous and not valid_omission(start, cohort_row, rows, campaigns):
        raise ValueError("CHURN_OMISSION_CONFLICTING_DECISION")
    status = "ALREADY_AUTHORIZED" if previous else "PREVIEW"
    if execute and not previous:
        session.add(Audit(action=ACTION, performed_by_user_id=actor_id,
                          details=omission_details(start, cohort_row)))
        session.commit()
        status = "OMISSION_AUTHORIZED"
    return {"status": status, "run_id": int(start.id), "cohort_audit_id": int(cohort_row.id),
            "branch": branch, "stage": stage, "recipients_omitted": expected_recipients,
            "send_authorized": False, "messages_generated": 0}


def main():
    from app import create_app
    from sqlalchemy import text

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", required=True, type=date.fromisoformat)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--expected-recipients", required=True, type=int)
    parser.add_argument("--actor-id", required=True, type=int)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    with create_app().app_context():
        try:
            if not args.execute:
                db.session.execute(text("SET TRANSACTION READ ONLY"))
            print(json.dumps(authorize_omission(**vars(args), session=db.session), indent=2))
        finally:
            db.session.rollback()


if __name__ == "__main__":
    main()
