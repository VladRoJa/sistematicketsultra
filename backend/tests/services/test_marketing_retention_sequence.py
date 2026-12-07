from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from dataclasses import replace

import pytest

from app.services.marketing_retention_sequence import ContactEvidence, next_contact, TEMPLATE_NAMES
from app.services.marketing_retention_contact_history import classify_campaign, load_history
from app.services.marketing_campaign_v2_contact_gate_service import (
    CampaignV2ContactGateConflict, verify_outbound_contact_admission,
)

NOW=datetime(2026,12,1,20,tzinfo=timezone.utc)
PHONE="6861234567"
OTHER="6861234568"


def event(stage=1, days=30, member="100", phone=PHONE, status="SUBMITTED", batch_id=1):
    return ContactEvidence(batch_id,member,phone,stage,status,NOW-timedelta(days=days),str(batch_id))


def decision(*history, member="100", phone=PHONE, now=NOW):
    return next_contact(member_id=member,phone=phone,history=history,now=now)


def test_cycle_acceptance_and_exact_thirty_day_boundary():
    assert decision().stage==1
    assert decision(event(days=29)).reason=="CONTACT_COOLDOWN_30D"
    assert decision(event()).stage==2
    assert decision(replace(event(),accepted_at=NOW-timedelta(days=30)+timedelta(seconds=1))).stage is None
    assert decision(event(status="NOT_SENT")).stage==1
    for state in ("RESERVED","SUBMITTING","UNRESOLVED","REVIEW_REQUIRED"):
        assert decision(event(status=state)).reason=="PREVIOUS_CONTACT_UNRESOLVED"
    history=[event(i,30*(5-i),batch_id=i) for i in range(1,5)]
    assert decision(*history).stage==1
    assert decision(*history[:3]).stage==4
    assert decision(event(stage=3)).reason=="ROTATION_HISTORY_MISMATCH"


def test_member_and_phone_cross_scope():
    assert decision(event(days=1,phone=OTHER)).reason=="CONTACT_COOLDOWN_30D"
    assert decision(event(days=1,member="200")).reason=="CONTACT_COOLDOWN_30D"
    assert decision(event(member="200")).stage==1
    assert decision(event(phone=OTHER)).stage==2
    assert decision(event(status="UNRESOLVED",member="200")).stage is None
    assert decision(event(days=-1)).stage is None
    assert decision(event(),replace(event(batch_id=2),provider_id="1")).reason=="DUPLICATE_PROVIDER_EVIDENCE"


def fixture():
    c=NS(id=7,name="PREVENCION DESERCION - 2026-10-31 - A - 1",source="EXCEL_IMPORT",audience_definition_json={})
    r=NS(member_id="100",phone_mx10=PHONE)
    b=NS(id=8,template_name=TEMPLATE_NAMES[1],provider="IVENTAS",campaign_v2_id=7,
        recipient_count=1,provider_channel_id="CH1",status="SUBMITTED",
        provider_campaign_id="PROV",submitted_at=NOW-timedelta(days=30),scheduled_for=None,
        request_snapshot_json={"template_name":TEMPLATE_NAMES[1],"provider_channel_id":"CH1","leads":[{"phone":"521"+PHONE}]})
    return c,[r],[b]


def test_history_acceptance_only_from_exact_provider_evidence():
    c,r,b=fixture()
    assert decision(*classify_campaign(c,r,b)).stage==2
    b[0].scheduled_for=NOW-timedelta(days=29)
    assert decision(*classify_campaign(c,r,b)).reason=="CONTACT_COOLDOWN_30D"
    for field,value in (("provider_campaign_id",None),("status","PROVIDER_ERROR"),("status","SUBMITTING"),
                        ("submitted_at",None),("recipient_count",2),("provider_channel_id","CH2")):
        c,r,b=fixture()
        setattr(b[0],field,value)
        assert decision(*classify_campaign(c,r,b)).reason=="PREVIOUS_CONTACT_UNRESOLVED"
    c,r,b=fixture()
    b[0].request_snapshot_json["leads"]=[{"phone":"521"+OTHER}]
    events=classify_campaign(c,r,b)
    assert decision(*events).stage is None
    assert decision(*events,member="200",phone=OTHER).stage is None
    assert decision(*classify_campaign(c,r,[])).stage is None


def test_confirmed_rejection_does_not_advance():
    c,r,b=fixture()
    b=b[0]
    b.status="PROVIDER_ERROR"
    b.provider_campaign_id=None
    b.submitted_at=None
    b.submit_started_at=NOW
    b.submitted_by_user_id=47
    b.error_code="TEMPLATE_NOT_FOUND"
    b.support_ref="REF"
    b.provider_response_json={"http_status":400}
    assert decision(*classify_campaign(c,r,[b])).stage==1
    b.error_code="TRANSPORT_READTIMEOUT"
    assert decision(*classify_campaign(c,r,[b])).stage is None


def test_manual_template_and_automation_name_both_fail_closed():
    c,r,b=fixture()
    session=NS(get=lambda *a:c)
    with pytest.raises(CampaignV2ContactGateConflict,match="Retencion"):
        verify_outbound_contact_admission(child=b[0],session=session)
    c.name="MANUAL"
    with pytest.raises(CampaignV2ContactGateConflict,match="Retencion"):
        verify_outbound_contact_admission(child=b[0],session=session)
    b[0].template_name="another_template"
    c.audience_definition_json={"source_metadata":{"automation_job":"reports.retention_iventas"}}
    with pytest.raises(CampaignV2ContactGateConflict,match="Retencion"):
        verify_outbound_contact_admission(child=b[0],session=session)


def test_history_query_postgres(monkeypatch):
    import os
    import uuid
    import sqlalchemy as sa
    from sqlalchemy.orm import declarative_base, Session
    from sqlalchemy.engine import make_url
    from app.services import marketing_retention_contact_history as svc
    url=os.environ.get("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires isolated PostgreSQL CI")
    parsed=make_url(url)
    assert parsed.host in {"localhost","127.0.0.1"} and parsed.database=="churn_preview_ci"
    Base=declarative_base()
    class C(Base):
        __tablename__="c"
        id=sa.Column(sa.Integer,primary_key=True)
        name=sa.Column(sa.String)
        audience_definition_json=sa.Column(sa.JSON)
    class R(Base):
        __tablename__="r"
        id=sa.Column(sa.Integer,primary_key=True)
        campaign_id=sa.Column(sa.Integer)
        member_id=sa.Column(sa.String)
        phone_mx10=sa.Column(sa.String)
    class B(Base):
        __tablename__="b"
        id=sa.Column(sa.Integer,primary_key=True)
        campaign_v2_id=sa.Column(sa.Integer)
        template_name=sa.Column(sa.String)
        provider=sa.Column(sa.String)
        recipient_count=sa.Column(sa.Integer)
        provider_channel_id=sa.Column(sa.String)
        status=sa.Column(sa.String)
        provider_campaign_id=sa.Column(sa.String)
        submitted_at=sa.Column(sa.DateTime(timezone=True))
        scheduled_for=sa.Column(sa.DateTime(timezone=True))
        request_snapshot_json=sa.Column(sa.JSON)
    engine=sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                schema="ret_hist_"+uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                Base.metadata.create_all(conn)
                monkeypatch.setattr(svc,"Campaign",C)
                monkeypatch.setattr(svc,"Recipient",R)
                monkeypatch.setattr(svc,"Batch",B)
                with Session(bind=conn) as session:
                    session.add_all([
                        C(id=7,name="MANUAL",audience_definition_json={}),
                        C(id=9,name="OTHER",audience_definition_json={}),
                        C(id=10,name="FROZEN",audience_definition_json={"source_metadata":{"automation_job":"reports.retention_iventas"}}),
                        R(id=1,campaign_id=7,member_id="100",phone_mx10=PHONE),
                        R(id=2,campaign_id=9,member_id="100",phone_mx10=PHONE),
                        R(id=3,campaign_id=10,member_id="200",phone_mx10=OTHER),
                        B(**{**vars(fixture()[2][0]), "template_name":"prevencion_desercion_v1",
                             "request_snapshot_json":{**fixture()[2][0].request_snapshot_json,
                                                      "template_name":"prevencion_desercion_v1"}}),
                    ])
                    session.flush()
                    events=load_history(session=session)
                    assert len(events)==2
                    assert len(load_history(session=session,exclude_campaign_id=7))==1
                    assert load_history(session=session,exclude_campaign_id=10)[0].status=="SUBMITTED"
                    assert decision(*events).stage==2
                    assert decision(*events,member="200",phone=OTHER).reason=="PREVIOUS_CONTACT_UNRESOLVED"
            finally:
                tx.rollback()
    finally:
        engine.dispose()


@pytest.mark.parametrize("version", [1, 5])
def test_legacy_and_new_templates_share_stage_and_cooldown(version):
    c,r,b=fixture()
    c.name="MANUAL"
    name=f"prevencion_desercion_v{version}"
    b[0].template_name=name
    b[0].request_snapshot_json["template_name"]=name
    assert decision(*classify_campaign(c,r,b)).stage==2
    b[0].submitted_at=NOW-timedelta(days=29)
    assert decision(*classify_campaign(c,r,b)).reason=="CONTACT_COOLDOWN_30D"
    with pytest.raises(CampaignV2ContactGateConflict,match="Retencion"):
        verify_outbound_contact_admission(child=b[0],session=NS(get=lambda *a:c))


def test_mixed_versions_preserve_sequence():
    events=[]
    for version,stage in [(1,1),(6,2),(7,3),(8,4)]:
        c,r,b=fixture()
        name=f"prevencion_desercion_v{version}"
        b[0].template_name=name
        b[0].request_snapshot_json["template_name"]=name
        b[0].id=stage
        b[0].provider_campaign_id=str(stage)
        b[0].submitted_at=NOW-timedelta(days=30*(5-stage))
        events.extend(classify_campaign(c,r,b))
    assert [e.stage for e in events]==[1,2,3,4]
    assert decision(*events).stage==1
