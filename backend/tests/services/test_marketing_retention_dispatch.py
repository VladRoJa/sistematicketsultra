"""Synthetic evidence and worker admission; no provider or real contacts."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from app.services import marketing_retention_dispatch_evidence as evidence
from app.services import marketing_retention_dispatch_service as svc
from app.services.marketing_campaign_v2_contact_gate_service import (
    verify_outbound_contact_admission, CampaignV2ContactGateConflict,
)
from app.warehouse.jobs import retention_preview_job as job

NOW = datetime(2026,12,2,18,tzinfo=timezone.utc)
CUT = date(2026,11,30)
DAY = NOW.astimezone(evidence.TIJUANA).date()
PHONE = "6861000001"
OTHER = "6861000002"


def consent_document():
    return {"version":1,"source":"SYNTHETIC_TEST_ONLY","channel":"WHATSAPP",
            "purpose":"MARKETING","observed_at":NOW.isoformat(),
            "records":[
                {"member_id":"100","phone":PHONE,"status":"GRANTED",
                 "status_at":(NOW-timedelta(days=10)).isoformat(),"evidence_ref":"TEST-1"},
                {"member_id":"200","phone":OTHER,"status":"REVOKED",
                 "status_at":(NOW-timedelta(days=1)).isoformat(),"evidence_ref":"TEST-2"},
            ]}


def parse(doc, now=NOW):
    return evidence.parse_consent(json.dumps(doc).encode(),source="SYNTHETIC_TEST_ONLY",now=now)


def test_consent_exact_identity_and_latest_state_only():
    doc=consent_document()
    parsed=parse(doc)
    assert parsed.permits("100",PHONE)
    assert not parsed.permits("100",OTHER)
    assert not parsed.permits("200",OTHER)
    assert not parsed.permits("201",PHONE)
    assert "granted" not in parsed.summary()
    assert not parsed.permits("999",PHONE)
    assert parsed.summary()["source"]=="SYNTHETIC_TEST_ONLY"
    doc["records"][0]["status"]="REVOKED"
    assert not parse(doc).permits("100",PHONE)
    assert parsed.digest!=parse(doc).digest


@pytest.mark.parametrize("mutation",[
    lambda d:d.update(source="OTHER"),
    lambda d:d.update(channel="SMS"),
    lambda d:d.update(purpose="TRANSACTIONAL"),
    lambda d:d.update(observed_at=(NOW-timedelta(minutes=121)).isoformat()),
    lambda d:d.update(observed_at=(NOW+timedelta(seconds=1)).isoformat()),
    lambda d:d.update(observed_at="2026-12-02T10:00:00"),
    lambda d:d["records"].append(deepcopy(d["records"][0])),
    lambda d:d["records"][0].update(evidence_ref=""),
    lambda d:d["records"][0].update(status="UNKNOWN"),
    lambda d:d["records"][0].update(status_at=(NOW+timedelta(seconds=1)).isoformat()),
    lambda d:d["records"][0].update(phone="521"+PHONE),
])
def test_consent_rejects_invalid_ambiguous_or_stale_export(mutation):
    doc=consent_document()
    mutation(doc)
    with pytest.raises(svc.Blocked):
        parse(doc)


def test_consent_missing_source_and_duplicate_json_keys(monkeypatch):
    monkeypatch.delenv("RETENTION_IVENTAS_CONSENT_SOURCE",raising=False)
    monkeypatch.delenv("RETENTION_IVENTAS_CONSENT_FILE",raising=False)
    with pytest.raises(svc.Blocked,match="CONSENT_SOURCE_NOT_CONFIGURED"):
        evidence.load_consent(now=NOW)
    raw=json.dumps(consent_document()).replace('"version": 1','"version": 1, "version": 1').encode()
    with pytest.raises(svc.Blocked,match="CONSENT_EXPORT_INVALID"):
        evidence.parse_consent(raw,source="SYNTHETIC_TEST_ONLY",now=NOW)


def test_same_day_positive_pins_and_scope_coverage(monkeypatch):
    from app.routine_control.pipeline import branch_resolver
    monkeypatch.setattr(branch_resolver,"resolve_gasca_branch_id",
                        lambda raw,**kw:{"A":1,"B":2}.get(raw))
    def visit(branch,pin):
        return NS(business_date=DAY,entered_at_utc=NOW-timedelta(minutes=5),
                  attendance_type="SOCIO",source_branch_name=branch,member_pin=pin)
    parsed=NS(visits=(visit("A","001"),visit("B","002")),rejections=[],source_rows=2)
    args=dict(day=DAY,captured_at=NOW,source_sha256="a"*64,
              scope=NS(allowed_branch_ids=(1,2)),session=object())
    pins,summary=evidence.evaluate_attendance_capture(parsed,**args)
    assert pins=={"001","002"} and summary["covered_branch_ids"]==[1,2]
    assert "001" not in json.dumps(summary)
    assert evidence.fresh(NOW,NOW+timedelta(minutes=15),evidence.ATTENDANCE_MAX_AGE)
    assert not evidence.fresh(NOW,NOW+timedelta(minutes=15,seconds=1),evidence.ATTENDANCE_MAX_AGE)
    with pytest.raises(svc.Blocked,match="BRANCH_COVERAGE"):
        evidence.evaluate_attendance_capture(NS(visits=(visit("A","001"),),rejections=[],source_rows=1),**args)
    with pytest.raises(svc.Blocked,match="ATTENDANCE_INVALID"):
        evidence.evaluate_attendance_capture(NS(visits=parsed.visits,rejections=[1],source_rows=3),**args)
    with pytest.raises(svc.Blocked,match="IDENTITY_UNVERIFIED"):
        evidence.evaluate_attendance_capture(NS(visits=(visit("A","001"),visit("B",None)),rejections=[],source_rows=2),**args)


def test_identity_digest_and_global_budget():
    first=("100",PHONE,"001","Ana","Mensual","2026-12-31")
    second=("200",OTHER,"002","Beto","Mensual","2026-12-31")
    assert svc._identity_hash([first,second])==svc._identity_hash([second,first])
    assert svc._identity_hash([first])!=svc._identity_hash([first[:3]+("Other",)+first[4:]])
    with pytest.raises(svc.Blocked,match="IDENTITY_INVALID"):
        svc._identity_hash([first,second[:1]+(PHONE,)+second[2:]])
    data={"potential_recipients":2,"groups":[{"branch_id":1,"stage":1,"recipients":1},
          {"branch_id":2,"stage":1,"recipients":1}],"rate_version":svc.USD_RATE_VERSION,
          "budget_limit_usd":"1.0000","maximum_estimated_usd":"0.1084"}
    svc._budget_contract(data,Decimal("1"))
    with pytest.raises(svc.Blocked,match="BUDGET_MISMATCH"):
        svc._budget_contract(data,Decimal("0.10"))
    data["groups"][1]["recipients"]=2
    with pytest.raises(svc.Blocked,match="BUDGET_MISMATCH"):
        svc._budget_contract(data,Decimal("1"))


def test_send_and_automatic_flags_default_off(monkeypatch):
    monkeypatch.setenv("RETENTION_IVENTAS_MODE","SEND")
    monkeypatch.delenv("RETENTION_IVENTAS_DISPATCH_ENABLED",raising=False)
    monkeypatch.delenv("RETENTION_IVENTAS_AUTO_SEND_ENABLED",raising=False)
    with pytest.raises(svc.Blocked,match="SEND_SWITCH_OFF"):
        svc._require_send_settings(CUT,47,NOW)
    monkeypatch.setenv("RETENTION_IVENTAS_START_CUTOFF",CUT.isoformat())
    monkeypatch.setenv("RETENTION_IVENTAS_OPERATOR_ID","47")
    monkeypatch.setattr(job,"_run_day",lambda **kw:kw)
    assert not job.run_retention_send_day(now=NOW)["execute"]
    monkeypatch.setenv("RETENTION_IVENTAS_DISPATCH_ENABLED","true")
    assert not job.run_retention_send_day(now=NOW)["execute"]
    monkeypatch.setenv("RETENTION_IVENTAS_AUTO_SEND_ENABLED","true")
    assert job.run_retention_send_day(now=NOW)["execute"]
    with pytest.raises(svc.Blocked,match="WINDOW_CLOSED"):
        svc._window(CUT,NOW+timedelta(days=1))


def test_read_only_source_preview_filters_without_freeze_or_queue(monkeypatch):
    import app.services.marketing_retention_dispatch_service as svc
    class FixedClock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW
    monkeypatch.setattr(svc,"datetime",FixedClock)
    session=MagicMock()
    monkeypatch.setattr(svc,"db",NS(session=session))
    monkeypatch.setattr(svc,"_require_actor",lambda actor:NS(allowed_branch_ids=(1,)))
    consent=parse(consent_document())
    monkeypatch.setattr(svc,"load_consent",lambda **kw:consent)
    attendance={"capture_started_at":NOW.isoformat(),"source_sha256":"a"*64}
    monkeypatch.setattr(svc,"capture_attendance",lambda **kw:(frozenset({"002"}),attendance))
    monkeypatch.setenv("RETENTION_IVENTAS_MAX_RUN_USD","150")
    allowed=NS(id_socio="100",telefono_digits=PHONE,pin="001",nombre="Ana",
               tarifa="Mensual",fecha_vencimiento_date=date(2026,12,31))
    def planner(**kw):
        assert kw["live"] and kw["operational"]
        f=kw["_contact_filter"]
        assert f(allowed) is None
        assert f(NS(id_socio="200",telefono_digits=OTHER,pin="002"))=="SAME_DAY_VISIT_OBSERVED"
        assert f(NS(id_socio="200",telefono_digits=OTHER,pin="003"))=="CONSENT_NOT_EVIDENCED"
        report={"branch_id":1,"branch":"A","stage":1,"template_id":70,
                "template_name":"prevencion_desercion_v1","outbound_channel_id":"c",
                "campaign_name":"PREVENCION DESERCION - 2026-11-30 - A - 1",
                "preview_fingerprint":"a"*64,"status":"IMPORT_PREVIEW_MATCH",
                "potential_recipients":1,"operational_status":"TECHNICAL_PREVIEW_MATCH"}
        kw["_collect"](report,{},((allowed,"A"),))
        return {"run_id":7,"candidate_count":3,"potential_recipients":1,
                "excluded":{"SAME_DAY_VISIT_OBSERVED":1,"CONSENT_NOT_EVIDENCED":1},
                "current_sources":{"current_active_snapshot_id":171},"branches":[report],
                "operational":{"maximum_potential_estimated_usd":"0.0542","budget_status":"BUDGET_WITHIN_LIMIT"}}
    monkeypatch.setattr(svc,"campaign_plan",planner)
    freeze=MagicMock(side_effect=AssertionError("No freeze in preview"))
    enqueue=MagicMock(side_effect=AssertionError("No queue in preview"))
    monkeypatch.setattr(svc,"_freeze_group",freeze)
    monkeypatch.setattr(svc,"enqueue_verified_campaign",enqueue)
    result=svc.run_dispatch(cutoff=CUT,actor=47,execute=False)
    assert result["technical_preview_recipients"]==1
    assert result["excluded"]=={"SAME_DAY_VISIT_OBSERVED":1,"CONSENT_NOT_EVIDENCED":1}
    assert result["campaigns_created"]==result["jobs_enqueued"]==result["provider_requests"]==0
    assert not result["send_authorized"]
    freeze.assert_not_called(); enqueue.assert_not_called(); session.commit.assert_not_called()


def test_worker_cannot_use_preview_or_unbound_campaign(monkeypatch):
    monkeypatch.setenv("RETENTION_IVENTAS_MODE","PREVIEW")
    campaign=NS(id=7,name="PREVENCION DESERCION - 2026-11-30 - A - 1",
                audience_definition_json={"source_metadata":{"automation_job":svc.JOB_KEY,
                "retention_cutoff":CUT.isoformat()}})
    child=NS(campaign_v2_id=7,template_name="prevencion_desercion_v1")
    session=NS(get=lambda *args:campaign)
    with pytest.raises(CampaignV2ContactGateConflict,match="mandato"):
        verify_outbound_contact_admission(child=child,session=session)
    # Providing a worker actor alone is insufficient; current settings and
    # durable source-bound mandate are independently required.
    with pytest.raises(CampaignV2ContactGateConflict,match="validacion operativa"):
        verify_outbound_contact_admission(child=child,session=session,retention_background_actor_id=47)
    monkeypatch.setattr(svc,"_require_send_settings",lambda *a:Decimal("150"))
    monkeypatch.setattr(svc,"_require_actor",lambda *a:NS(allowed_branch_ids=(1,)))
    with pytest.raises(svc.Blocked,match="MANDATE_INVALID"):
        svc.verify_retention_worker_claim(campaign=campaign,child=child,actor_id=47,now=NOW,session=session)


def test_worker_verifies_mandate_and_exact_child_then_rejects_drift(monkeypatch):
    class FixedClock(datetime):
        @classmethod
        def now(cls,tz=None):
            return NOW
    monkeypatch.setattr(svc,"datetime",FixedClock)
    monkeypatch.setattr(svc,"_require_send_settings",lambda *a:Decimal("150"))
    monkeypatch.setattr(svc,"_require_actor",lambda *a:NS(allowed_branch_ids=(1,)))
    consent=parse(consent_document())
    monkeypatch.setattr(svc,"load_consent",lambda **kw:consent)
    fresh=MagicMock()
    monkeypatch.setattr(svc,"_fresh_contacts",fresh)
    monkeypatch.setattr(svc,"_sources_current",lambda **kw:object())
    recipient=NS(member_id="100",phone_mx10=PHONE,member_pin="001",member_name="Ana",
                 tarifa_raw="Mensual",fecha_vencimiento_date=date(2026,12,31))
    spec={"branch_id":1,"branch":"A","stage":1,"template_id":70,
          "template_name":"prevencion_desercion_v1","channel":"c","template_fingerprint":"b"*64,
          "campaign_name":"PREVENCION DESERCION - 2026-11-30 - A - 1","recipients":1,
          "audience_sha256":svc._identity_hash([svc._frozen_identity(recipient)]),
          "import_fingerprint":"a"*64}
    data={"version":svc.VERSION,"status":"AUTHORIZED_PREPARATION","job_key":svc.JOB_KEY,
          "mode":"SEND","cutoff_date":CUT.isoformat(),"business_date":DAY.isoformat(),
          "run_id":9,"scope":[1],"sources":{},"consent":consent.summary(),
          "attendance":{"capture_started_at":NOW.isoformat()},"groups":[spec],
          "potential_recipients":1,"rate_version":svc.USD_RATE_VERSION,
          "budget_limit_usd":"150.0000","maximum_estimated_usd":"0.0542"}
    campaign=NS(id=7,source="EXCEL_IMPORT",name=spec["campaign_name"],created_by_user_id=47,
                audience_definition_json={"preview":{"fingerprint":"a"*64},"source_metadata":{
                    "automation_job":svc.JOB_KEY,"retention_cutoff":CUT.isoformat(),
                    "retention_run_id":9,"retention_mandate_id":5,"retention_group":deepcopy(spec),
                    "template_id_at_freeze":70,"template_name_at_freeze":spec["template_name"]}})
    child=NS(id=8,campaign_v2_id=7,template_id=70,template_name=spec["template_name"],
             sucursal_canon="A",provider="IVENTAS",provider_channel_id="c",recipient_count=1,
             request_snapshot_json={"provider_channel_id":"c","leads":[{"phone":"521"+PHONE}]})
    mandate=NS(action=svc.ACTION,performed_by_user_id=47,details=data)
    run=NS(id=9)
    exec_obj=NS(status="AUTHORIZED",expires_at=NOW+timedelta(minutes=1))
    worker=NS(current_child_id=8,operator_user_id=47,worker_lease_until=NOW+timedelta(minutes=1),execution_id=6)
    session=MagicMock()
    session.get.side_effect=lambda model,ident:{svc.Audit:mandate,svc.Run:run,svc.Execution:exec_obj}[model]
    def query(model):
        q=MagicMock()
        if model is svc.Recipient: q.filter_by.return_value.all.return_value=[recipient]
        elif model is svc.Job: q.filter_by.return_value.all.return_value=[worker]
        else: q.filter.return_value.all.return_value=[(7,)]
        return q
    session.query.side_effect=query
    kwargs=dict(campaign=campaign,child=child,actor_id=47,now=NOW,session=session)
    svc.verify_retention_worker_claim(**kwargs)
    assert fresh.call_args.kwargs["exclude_campaign_id"]==7
    child.provider_channel_id="other"
    with pytest.raises(svc.Blocked,match="CHILD_MANDATE_MISMATCH"):
        svc.verify_retention_worker_claim(**kwargs)
    child.provider_channel_id="c"
    child.request_snapshot_json["leads"]=[{"phone":"521"+OTHER}]
    with pytest.raises(svc.Blocked,match="CHILD_AUDIENCE_MISMATCH"):
        svc.verify_retention_worker_claim(**kwargs)
    child.request_snapshot_json["leads"]=[{"phone":"521"+PHONE}]
    worker.worker_lease_until=NOW
    with pytest.raises(svc.Blocked,match="LEASE_EXPIRED"):
        svc.verify_retention_worker_claim(**kwargs)
    worker.worker_lease_until=NOW+timedelta(minutes=1)
    exec_obj.expires_at=NOW
    with pytest.raises(svc.Blocked,match="EXECUTION_EXPIRED"):
        svc.verify_retention_worker_claim(**kwargs)

def test_fresh_contacts_checks_current_roster_consent_and_rotation(monkeypatch):
    from app.services.marketing_retention_sequence import ContactEvidence
    consent=parse(consent_document())
    monkeypatch.setattr(svc,"load_consent",lambda **kw:consent)
    monkeypatch.setattr(svc,"_sources_current",lambda **kw:NS(id=171,row_count_valid=1))
    row=NS(id_socio="100",telefono_digits=PHONE,pin="001",nombre="Ana",tarifa="Mensual",
           fecha_vencimiento_date=date(2026,12,31),fecha_ingreso_local=datetime(2026,8,1),
           sucursal_raw="A",aplica_kpi=True)
    recipient=NS(member_id="100",phone_mx10=PHONE,member_pin="001",member_name="Ana",
                 tarifa_raw="Mensual",fecha_vencimiento_date=date(2026,12,31))
    member=NS(member_id="100",branch_id=1,exclusion=None)
    scope=NS(allowed_branch_ids=(1,))
    branch=NS(sucursal_id=1,sucursal_canon="A")
    monkeypatch.setattr(svc,"CampaignV2DispatchBranchResolver",lambda **kw:NS(resolve=lambda v:branch))
    monkeypatch.setattr(svc,"resolve_frozen_recipient_branch",lambda *a,**kw:branch)
    spec={"branch_id":1,"branch":"A","stage":1,"recipients":1,"template_id":70,
          "template_name":"prevencion_desercion_v1","template_fingerprint":svc.expected_fingerprint(1),
          "channel":"c","audience_sha256":svc._identity_hash([svc._active_identity(row)])}
    route={"status":"CATALOG_APPROVED_PRECHECK_ONLY","branch":"A","outbound_channel_id":"c"}
    monkeypatch.setattr(svc,"_inspect_templates",lambda *a:(NS(id=70,template_name=spec["template_name"]),{1:route},None,None))
    history=[]
    monkeypatch.setattr(svc,"load_history",lambda **kw:list(history))
    session=MagicMock()
    def query(*models):
        q=MagicMock()
        result=[member] if len(models)==1 and models[0] is svc.Member else [row]
        q.filter.return_value.all.return_value=result
        return q
    session.query.side_effect=query
    kwargs=dict(recipients=[recipient],spec=spec,run=NS(id=9,cutoff_date=CUT),
                data={"consent":consent.summary()},scope=scope,now=NOW,session=session,exclude_campaign_id=7)
    svc._fresh_contacts(**kwargs)
    row.aplica_kpi=False
    with pytest.raises(svc.Blocked,match="CONTACT_REVALIDATION_FAILED"):
        svc._fresh_contacts(**kwargs)
    row.aplica_kpi=True
    history.append(ContactEvidence(8,"100",PHONE,1,"SUBMITTED",NOW-timedelta(days=1),"provider-qa"))
    with pytest.raises(svc.Blocked,match="COOLDOWN_OR_ROTATION_CHANGED"):
        svc._fresh_contacts(**kwargs)
    history.clear()
    route["outbound_channel_id"]="changed"
    with pytest.raises(svc.Blocked,match="TEMPLATE_OR_CHANNEL_CHANGED"):
        svc._fresh_contacts(**kwargs)
    route["outbound_channel_id"]="c"
    changed=consent_document()
    changed["records"][0]["status"]="REVOKED"
    monkeypatch.setattr(svc,"load_consent",lambda **kw:parse(changed))
    with pytest.raises(svc.Blocked,match="CONSENT_EXPORT_CHANGED"):
        svc._fresh_contacts(**kwargs)
