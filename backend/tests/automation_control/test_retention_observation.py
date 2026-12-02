from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from app.services.automation_control import retention_observation_service as obs
from app.services.automation_control import job_read_service, timeline_service, diagnostic_service
from app.services.automation_control.effective_schedule_service import validate_schedule_snapshot
from app.warehouse.scheduler import reports_scheduler_worker as scheduler

NOW = datetime(2026,12,2,18,50,tzinfo=timezone.utc)


def _fixture(status="SUBMITTED"):
    spec = {"branch":"A", "branch_id":1, "stage":1, "campaign_name":"PREVENCION DESERCION - 2026-11-30 - A - 1",
            "recipients":1}
    c = NS(id=730,name=spec["campaign_name"],audience_definition_json={"source_metadata":{
        "automation_job":obs.JOB_KEY,"retention_mandate_id":29360,"retention_group":spec}})
    r = NS(campaign_id=730,member_id="SENSITIVE_MEMBER",phone_mx10="6861234567")
    child = NS(id=1127,campaign_v2_id=730,provider="IVENTAS",recipient_count=1,
               template_name="prevencion_desercion_v1",provider_channel_id="channel",
               request_snapshot_json={"template_name":"prevencion_desercion_v1","provider_channel_id":"channel",
                                      "leads":[{"phone":"5216861234567"}]},
               status=status,provider_campaign_id="provider" if status=="SUBMITTED" else None,
               submitted_at=NOW if status=="SUBMITTED" else None,scheduled_for=None)
    job = NS(id=577,campaign_v2_id=730,status="COMPLETED" if status=="SUBMITTED" else "QUEUED")
    row = NS(id=29360,action=obs.ACTION,created_at=NOW,details={
        "groups":[spec],"potential_recipients":2,"business_date":"2026-12-02","cutoff_date":"2026-11-30",
        "mode":"SEND","run_id":2,"maximum_estimated_usd":"0.1084","budget_limit_usd":"150.0000",
        "omitted_branches":[{"branch_id":7,"excluded_recipients":46}],
        "held_groups":[{"branch_id":22,"branch":"INSURGENTES","stage":1,"potential_recipients":1,
                        "status":"CHANNEL_APPROVAL_NOT_VERIFIED"}]})
    session=MagicMock()
    session.get.return_value=NS(followups={"7":{}, "15":{}})
    def query(model):
        q=MagicMock()
        q.filter.return_value.all.return_value={obs.Campaign:[c],obs.Recipient:[r],obs.Child:[child],obs.Job:[job]}[model]
        return q
    session.query.side_effect=query
    return row,session,child,job


def test_pilot_mandate_reports_accepted_not_delivered_and_omissions():
    row,session,child,job=_fixture()
    result=obs._read(row,session)
    assert result["status_raw"]=="PARTIAL"
    assert result["counts"]["groups_submitted"]==1
    assert result["counts"]["recipients_submitted"]==1
    assert result["counts"]["recipients_held"]==1
    assert result["counts"]["recipients_omitted"]==46
    assert result["counts"]["followups_completed"]==2
    assert result["retention"]["branches"][2]["reason_code"]=="CHANNEL_APPROVAL_NOT_VERIFIED"
    assert "SENSITIVE_MEMBER" not in str(result) and "6861234567" not in str(result)
    assert result["finished_at_utc"] is None
    child.provider_campaign_id=None
    assert obs._read(row,session)["counts"].get("recipients_submitted",0)==0


def test_pending_or_unresolved_are_never_accepted():
    row,session,child,job=_fixture("READY")
    result=obs._read(row,session)
    assert result["status_raw"]=="RUNNING"
    assert result["counts"]["groups_pending"]==1
    assert not result["counts"].get("recipients_submitted",0)
    job.status="REVIEW_REQUIRED"
    assert obs._read(row,session)["status_raw"]=="PARTIAL"


def test_preview_and_block_are_not_send_evidence():
    row,session,*_=_fixture()
    row.action=obs.AUDIT_ACTION
    row.details={"mode":"PREVIEW","summary":{"budget_status":"BUDGET_WITHIN_LIMIT","capacity_reviewed_recipients":4},
                 "potential_recipients":5}
    result=obs._read(row,session)
    assert result["status_raw"]=="PARTIAL" and result["evidence_type"]=="RETENTION_PREVIEW_ONLY"
    row.action=obs.BLOCK_ACTION
    row.details={"mode":"SEND","reason":"DETECTION_NOT_READY"}
    assert obs._read(row,session)["retention"]["reason_code"]=="DETECTION_NOT_READY"


def test_routing_to_existing_read_endpoints(monkeypatch):
    row={"run_id":29360,"observed_at_utc":NOW.isoformat(),"status_raw":"PARTIAL"}
    monkeypatch.setattr(job_read_service,"list_retention_runs",lambda **kw:{"rows":[row]})
    assert job_read_service.has_run_source(obs.JOB_KEY)
    assert not job_read_service.has_completion_marker_source(obs.JOB_KEY)
    assert job_read_service.list_job_runs(obs.JOB_KEY)["rows"]==[row]
    monkeypatch.setattr(timeline_service,"retention_day_runs",lambda day:[row])
    assert timeline_service._observations(obs.JOB_KEY,date(2026,12,2))[0]["observed_time"]=="10:50"
    monkeypatch.setattr(diagnostic_service,"retention_run_diagnostic",lambda ident:{"run_id":ident})
    assert diagnostic_service.run_diagnostic(obs.JOB_KEY,29360)=={"run_id":29360}


@pytest.mark.parametrize("mode,auto,dispatch,kind,enabled",[
    ("OFF","false","false","RETENTION_PREVIEW",False),
    ("PREVIEW","false","false","RETENTION_PREVIEW",True),
    ("SEND","false","true","RETENTION_PREVIEW",True),
    ("SEND","true","false","RETENTION_PREVIEW",True),
    ("SEND","true","true","RETENTION_AUTO_SEND",True),
])
def test_retention_reported_schedule(monkeypatch,mode,auto,dispatch,kind,enabled):
    monkeypatch.setenv("RETENTION_IVENTAS_MODE",mode)
    monkeypatch.setenv("RETENTION_IVENTAS_AUTO_SEND_ENABLED",auto)
    monkeypatch.setenv("RETENTION_IVENTAS_DISPATCH_ENABLED",dispatch)
    monkeypatch.setenv("RETENTION_IVENTAS_RUN_HOUR","10")
    monkeypatch.setenv("RETENTION_IVENTAS_RUN_MINUTE","0")
    reported=validate_schedule_snapshot("reports-scheduler",scheduler._resolved_schedule_snapshot())
    spec=reported[obs.JOB_KEY]
    assert spec["enabled"] is enabled and spec["kind"]==kind and spec["slots"]==["10:00"]
    with pytest.raises(ValueError):
        validate_schedule_snapshot("reports-scheduler",{"reports.attendance_daily_capture":spec})
