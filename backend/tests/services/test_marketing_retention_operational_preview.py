from datetime import date, datetime, timezone, timedelta
from types import SimpleNamespace as NS
from pathlib import Path
import json
import os
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session, declarative_base
from sqlalchemy.engine import make_url

from app.services import marketing_retention_operational_preview as svc
from app.services import marketing_retention_preview_service as retention
from app.warehouse.jobs import retention_preview_job as job

NOW=datetime(2026,12,16,18,tzinfo=timezone.utc)
CUT=date(2026,12,15)


def group(branch,stage,channel,count,base):
    phones=tuple(f"686{base+i:07d}" for i in range(count))
    b=NS(sucursal_canon=branch,provider_channel_id=channel,recipients=phones)
    plan=NS(batches=(b,),sendable_phones=phones,ready=True,campaign_id=0,dispatch_fingerprint="synthetic")
    report=dict(branch=branch,stage=stage,potential_recipients=count)
    return report,plan


def test_budget_and_capacity_combined_without_reservations(monkeypatch):
    monkeypatch.setenv("RETENTION_IVENTAS_MAX_RUN_USD","20")
    first=group("INSURGENTES",1,"restricted",100,1000000)
    second=group("INSURGENTES",2,"restricted",160,2000000)
    third=group("TEC_MXL",1,"normal",10,3000000)
    plans=[first,second,third]
    extra={"branch":"OTHER","stage":1,"potential_recipients":130,
           "status":"CHANNEL_APPROVAL_NOT_VERIFIED"}
    reports=[r for r,_ in plans]+[extra]
    def quota(*,plan,session,now):
        assert len(plan.batches)==3
        assert sum(len(b.recipients) for b in plan.batches if b.provider_channel_id=="restricted")==260
        return {"basis":"TEST","batches":[
            {"sucursal_canon":b.sucursal_canon,"provider_channel_id":b.provider_channel_id,
             "recipients":len(b.recipients),
             "recommendation":"CAPACITY_REVIEWED" if b.provider_channel_id=="normal" else "REVIEW_HOLD",
             "blocking_reason":None if b.provider_channel_id=="normal" else "CHANNEL_EXCEPTION_250_EXCEEDED"}
            for b in plan.batches]}
    monkeypatch.setattr(svc,"assess_preflight_capacity",quota)
    result=svc.operational_summary(reports=reports,plans=plans,session=object(),now=NOW)
    assert result["preflight_matched_recipients"]==270
    assert result["capacity_reviewed_recipients"]==10
    assert result["capacity_held_recipients"]==260
    assert result["maximum_potential_estimated_usd"]=="21.6800"
    assert result["maximum_preflight_estimated_usd"]=="14.6340"
    assert result["maximum_capacity_reviewed_estimated_usd"]=="0.5420"
    assert result["budget_status"]=="BUDGET_EXCEEDED"
    assert "SAME_DAY_ATTENDANCE_NOT_VERIFIED" in result["blockers"]
    assert result["send_authorized"] is False
    assert result["jobs_enqueued"]==result["reservations_created"]==result["provider_requests"]==0
    assert first[0]["operational_status"]=="CAPACITY_REVIEW_HOLD"
    assert third[0]["operational_status"]=="TECHNICAL_PREVIEW_MATCH"
    assert extra["status"]=="CHANNEL_APPROVAL_NOT_VERIFIED"
    assert "6861000000" not in json.dumps(result)


@pytest.mark.parametrize("value,status",[
    (None,"BUDGET_NOT_CONFIGURED"),("0","BUDGET_INVALID"),
    ("NaN","BUDGET_INVALID"),("-1","BUDGET_INVALID"),("Infinity","BUDGET_INVALID"),
    ("1.00001","BUDGET_INVALID"),("100.0000","BUDGET_WITHIN_LIMIT")])
def test_budget_fail_closed_without_mandate(monkeypatch,value,status):
    if value is None:
        monkeypatch.delenv("RETENTION_IVENTAS_MAX_RUN_USD",raising=False)
    else:
        monkeypatch.setenv("RETENTION_IVENTAS_MAX_RUN_USD",value)
    result=svc.operational_summary(reports=[],plans=[],session=object(),now=NOW)
    assert result["budget_status"]==status
    assert not result["send_authorized"]
    assert "WORKER_MANDATE_NOT_AUTHORIZED" in result["blockers"]


def test_cross_cohort_phone_conflict_blocks_all_quota_requests(monkeypatch):
    a=group("A",1,"a",2,1000000)
    b=group("B",2,"b",2,1000000)
    monkeypatch.setattr(svc,"assess_preflight_capacity",lambda **kw:pytest.fail("invalid cohort"))
    result=svc.operational_summary(reports=[a[0],b[0]],plans=[a,b],session=object(),now=NOW)
    assert result["preflight_matched_recipients"]==0
    assert result["maximum_potential_estimated_usd"]=="0.2168"
    assert a[0]["operational_status"]==b[0]["operational_status"]=="CROSS_COHORT_PHONE_CONFLICT"


def test_operational_preview_audit_idempotence_postgres(monkeypatch):
    url=os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires isolated PostgreSQL CI")
    parsed=make_url(url)
    assert parsed.host in {"localhost","127.0.0.1"} and parsed.database=="churn_preview_ci"
    Base=declarative_base()
    class Run(Base):
        __tablename__="retention_test_run"
        id=sa.Column(sa.Integer,primary_key=True)
        cutoff_date=sa.Column(sa.Date,nullable=False)
        evidence=sa.Column(sa.JSON,nullable=False)
    class Audit(Base):
        __tablename__="retention_test_audit"
        id=sa.Column(sa.Integer,primary_key=True,autoincrement=True)
        action=sa.Column(sa.String(30),nullable=False)
        performed_by_user_id=sa.Column(sa.Integer,nullable=False)
        details=sa.Column(sa.JSON,nullable=False)
    engine=sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                schema="ret_op_"+uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                Base.metadata.create_all(conn)
                with Session(bind=conn,join_transaction_mode="create_savepoint") as session:
                    session.add(Run(id=7,cutoff_date=CUT,evidence={"branch_ids":[1]}))
                    session.commit()
                    monkeypatch.setattr(job,"Run",Run)
                    monkeypatch.setattr(job,"Audit",Audit)
                    monkeypatch.setattr(job,"db",NS(session=session))
                    monkeypatch.setattr(retention,"db",NS(session=session))
                    monkeypatch.setattr(job,"_scope",lambda actor:NS(allowed_branch_ids=(1,)))
                    calls=[]
                    summary=svc.operational_summary(reports=[],plans=[],session=session,now=NOW)
                    def planner(**kw):
                        calls.append(kw)
                        return dict(run_id=7,campaigns_created=0,provider_requests=0,send_authorized=False,
                                    operational=summary,current_sources={"current_active_snapshot_id":123},
                                    branches=[],candidate_count=0,potential_recipients=0,excluded={})
                    monkeypatch.setattr(job,"campaign_plan",planner)
                    result=job.run_operational_preview(cutoff=CUT,actor=47,now=NOW)
                    assert result["status"]=="OPERATIONAL_PREVIEW_COMPLETED"
                    assert calls==[dict(cutoff=CUT,actor_id=47,live=True,operational=True,now=NOW)]
                    again=job.run_operational_preview(cutoff=CUT,actor=47,now=NOW+timedelta(days=1))
                    assert again["status"]=="ALREADY_OBSERVED" and again["audit_id"]==result["audit_id"]
                    assert len(calls)==1 and session.query(Audit).count()==1
                    assert not session.query(Audit).one().details["send_authorized"]
                    with pytest.raises(retention.RetentionPreviewBlocked,match="LIVE_PREVIEW_WINDOW_EXPIRED"):
                        job.run_operational_preview(cutoff=CUT,actor=47,now=NOW+timedelta(days=2))
            finally:
                tx.rollback()
    finally:
        engine.dispose()
