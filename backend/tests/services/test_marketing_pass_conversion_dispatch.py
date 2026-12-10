import json
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from flask import Flask
from app.services import marketing_pass_conversion_dispatch as svc
from app.services.marketing_pass_conversion_authorization import read_authorizations, VERSION
from app.services.marketing_pass_conversion_template import template_payload, expected_fingerprint
from app.services.marketing_campaign_v2_template_upload_service import validate_template
from app.services.marketing_campaign_v2_contact_gate_service import (
    verify_outbound_contact_admission, CampaignV2ContactGateConflict,
)
from app.warehouse.jobs import pass_conversion_preview_job as preview
from app.warehouse.scheduler import reports_scheduler_worker as scheduler

P="6861234567"
DAY=date(2027,1,5)
NOW=datetime(2027,1,5,18,0,tzinfo=timezone.utc)

def document():
    return dict(version=VERSION,source_ref="SYNTHETIC_AUTH",as_of="2027-01-01",valid_through="2027-01-31",
                authorizations=[dict(phone=P,evidence_ref="SYNTHETIC-1",status="AUTHORIZED",
                                     authorized_on="2026-12-01",expires_on="2027-01-31")])

def test_authorizations(tmp_path):
    path=tmp_path/"synthetic.json"
    doc=document()
    path.write_text(json.dumps(doc))
    phones,digest=read_authorizations(path,DAY)
    assert phones=={P} and len(digest)==64
    doc["authorizations"][0]["status"]="REVOKED"
    path.write_text(json.dumps(doc))
    assert read_authorizations(path,DAY)[0]==set()

@pytest.mark.parametrize("mutation",["expired","future","duplicate","invalid_phone","missing_evidence"])
def test_bad_authorizations(tmp_path,mutation):
    path=tmp_path/"synthetic.json"
    doc=document()
    if mutation=="expired":
        doc["valid_through"]="2027-01-04"
    elif mutation=="future":
        doc["as_of"]="2027-01-06"
    elif mutation=="duplicate":
        doc["authorizations"]*=2
    elif mutation=="invalid_phone":
        doc["authorizations"][0]["phone"]="123"
    else:
        doc["authorizations"][0]["evidence_ref"]=""
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError,match="AUTHORIZATION_SOURCE_INVALID"):
        read_authorizations(path,DAY)

def test_permanent_template():
    payload=template_payload()
    validated=validate_template(payload)
    assert validated["fields"][0]["example"]=="Villas del Rey"
    assert validated["buttons"]==["Quiero detalles"]
    assert validated["catalog"]["variables"]=={"1":"branch"}
    assert "diciembre" not in validated["message"].casefold()
    assert len(expected_fingerprint())==64

def test_off_default(monkeypatch):
    monkeypatch.delenv("PASS_CONVERSION_IVENTAS_MODE",raising=False)
    assert preview.run_preview(now=NOW)=={"status":"OFF","provider_requests":0}
    with pytest.raises(ValueError,match="SEND_NOT_AUTHORIZED"):
        svc._settings(NOW)

def test_send_settings_require_global_actor_and_budget(monkeypatch):
    for k,v in {
        "PASS_CONVERSION_IVENTAS_MODE":"SEND","PASS_CONVERSION_SEND_ENABLED":"true",
        "PASS_CONVERSION_HISTORY_ATTESTED":"true","PASS_CONVERSION_HISTORY_START":"2026-11-01",
        "PASS_CONVERSION_OPERATOR_ID":"47","PASS_CONVERSION_MAX_RUN_USD":"100.00",
        "PASS_CONVERSION_START_DATE":"2027-01-01",
        "PASS_CONVERSION_RUN_HOUR":"10","PASS_CONVERSION_RUN_MINUTE":"0",
    }.items():
        monkeypatch.setenv(k,v)
    app=Flask(__name__)
    app.config.update({f:True for f in svc.FLAGS})
    access=NS(is_global=True,can_manage_campaigns=True,can_preflight_campaigns=True,
              can_manage_dispatch_config=True,can_send_campaigns=True)
    monkeypatch.setattr(svc,"db",NS(session=NS(get=lambda *a:object())))
    monkeypatch.setattr(svc,"resolve_marketing_access",lambda user:access)
    with app.app_context():
        assert svc._settings(NOW)==(DAY,date(2026,11,1),47,Decimal("100.00"))
        access.can_send_campaigns=False
        with pytest.raises(ValueError,match="ACTOR_UNAUTHORIZED"):
            svc._settings(NOW)
        access.can_send_campaigns=True
        monkeypatch.setenv("PASS_CONVERSION_MAX_RUN_USD","NaN")
        with pytest.raises(ValueError,match="SEND_CONFIG_INVALID"):
            svc._settings(NOW)

def test_manual_worker_claim_rejected():
    campaign=NS(id=1,name="CONVERSION_PASES_AUTO_2027-01-05_A",source="EXCEL_IMPORT",
        audience_definition_json={"source_metadata":{"automation_job":svc.JOB_KEY}})
    session=NS(get=lambda *a:campaign)
    child=NS(campaign_v2_id=1,template_name="conversion_pases_v1")
    with pytest.raises(CampaignV2ContactGateConflict,match="mandato del worker"):
        verify_outbound_contact_admission(child=child,session=session)

def test_missing_worker_mandate():
    campaign=NS(name="CONVERSION_PASES_AUTO_2027-01-05_A",
                audience_definition_json={"source_metadata":{"automation_job":svc.JOB_KEY}})
    with pytest.raises(ValueError,match="MANDATE_MISSING"):
        svc.verify_worker_claim(campaign=campaign,child=object(),actor_id=47,now=NOW,
                                session=NS(get=lambda *a:None))

def test_scheduler_only_tuesday_and_once(monkeypatch):
    monkeypatch.setenv("PASS_CONVERSION_IVENTAS_MODE","PREVIEW")
    monkeypatch.setenv("PASS_CONVERSION_RUN_HOUR","10")
    monkeypatch.setenv("PASS_CONVERSION_RUN_MINUTE","0")
    monkeypatch.setattr(scheduler,"_COMPLETED_BY_JOB_AND_DATE",set())
    monkeypatch.setattr(scheduler,"_NEXT_RETRY_BY_JOB_AND_DATE",{})
    monkeypatch.setattr(scheduler,"get_secondary_job_block_reason",lambda now:None)
    monkeypatch.setattr(scheduler,"db",NS(session=NS(remove=lambda:None)))
    calls=[]
    monkeypatch.setattr(preview,"run_preview",lambda **kw:calls.append(kw) or {"status":"PREVIEW_COMPLETED"})
    scheduler._run_pass_conversion_preview_if_due(datetime(2027,1,4,18,tzinfo=timezone.utc))
    scheduler._run_pass_conversion_preview_if_due(datetime(2027,1,5,17,tzinfo=timezone.utc))
    assert calls==[]
    scheduler._run_pass_conversion_preview_if_due(NOW)
    scheduler._run_pass_conversion_preview_if_due(NOW)
    assert len(calls)==1

def test_restart_prior_mandate_never_refreezes(monkeypatch):
    monkeypatch.setattr(svc,"_settings",lambda now:(DAY,date(2026,11,1),47,Decimal("100")))
    session=MagicMock()
    session.get_bind.return_value.dialect.name="postgresql"
    session.query.return_value.filter.return_value.first.return_value=NS(id=123)
    monkeypatch.setattr(svc,"db",NS(session=session))
    monkeypatch.setattr(svc,"load_sources",lambda **kw:pytest.fail("Must not re-freeze"))
    assert svc.run_send()=={"status":"MANDATE_EXISTS_REVIEW","mandate_id":123}
    session.rollback.assert_called_once()

def test_prepares_exact_groups_without_provider_calls(monkeypatch):
    from app.services.marketing_pass_conversion_policy import Visit
    monkeypatch.setattr(svc,"_utcnow",lambda:NOW)
    monkeypatch.setattr(svc,"_settings",lambda now:(DAY,date(2026,11,1),47,Decimal("100")))
    session=MagicMock()
    session.get_bind.return_value.dialect.name="postgresql"
    session.query.return_value.filter.return_value.first.return_value=None
    monkeypatch.setattr(svc,"db",NS(session=session))
    monkeypatch.setattr(svc,"load_sources",lambda **kw:dict(
        visits=[Visit(P,"A",date(2026,12,20))],purchases=[],active=set(),branches={"A"},
        sources=[],active_snapshot=1,active_cutoff=DAY.isoformat(),missing_sale_phones=0))
    monkeypatch.setattr(svc,"_verify_sources",lambda *a:None)
    monkeypatch.setattr(svc,"_authorization",lambda day:({P},"a"*64))
    monkeypatch.setattr(svc,"get_blacklisted_phones",lambda **kw:set())
    monkeypatch.setattr(svc,"load_history",lambda **kw:[])
    monkeypatch.setattr(svc,"_template",lambda s:(NS(id=92,upload_fingerprint="b"*64),{"channel"}))
    monkeypatch.setattr(svc,"acquire_campaign_v2_contact_gate",lambda s:None)
    plan=NS(ready=True,mode="IMMEDIATE",batches=[NS(sucursal_canon="A",provider_channel_id="channel")],sendable_phones=[P])
    monkeypatch.setattr(svc,"rehearse_excel_dispatch",lambda **kw:(
        dict(unique_recipient_count=1,blacklist_excluded_count=0,preview_fingerprint="preview"),plan))
    monkeypatch.setattr(svc,"assess_preflight_capacity",lambda **kw:dict(hold_recommended_recipients=0,reviewed_recipients=1))
    audits=[]
    def audit(**kw):
        row=NS(id=len(audits)+1,**kw)
        audits.append(row)
        return row
    monkeypatch.setattr(svc,"Audit",MagicMock(side_effect=audit))
    svc.Audit.details=MagicMock()
    svc.Audit.action=MagicMock()
    frozen=[]
    def freeze(**kw):
        assert kw["source_metadata_extra"]["automation_job"]==svc.JOB_KEY
        assert kw["source_metadata_extra"]["pass_conversion_mandate_id"]==1
        assert kw["expected_preview_fingerprint"]=="preview"
        campaign=NS(id=7,name=kw["name"],purpose="NEW_SALE",source="EXCEL_IMPORT",created_by_user_id=47,
                    recipients=[NS(phone_mx10=P)],audience_definition_json={"preview":{"fingerprint":"preview"}})
        kw["before_commit"](session,campaign)
        frozen.append(campaign)
        session.get.return_value=campaign
        return {"campaign_id":7}
    monkeypatch.setattr(svc,"freeze_excel_campaign",freeze)
    enqueues=[]
    def enqueue(**kw):
        enqueues.append(kw)
        return {"job_id":8}
    monkeypatch.setattr(svc,"enqueue_verified_campaign",enqueue)
    result=svc.run_send()
    assert result["status"]=="QUEUE_PHASE_FINISHED" and result["jobs_enqueued"]==1
    assert result["provider_requests"]==0
    assert len(frozen)==len(enqueues)==1 and enqueues[0]["expected_phones"]=={P}
    assert audits[0].action==svc.ACTION and audits[0].details["maximum_estimated_usd"]=="0.0542"
    assert P not in json.dumps(audits[0].details)
