from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
import csv
import io
import json
from hashlib import sha256

import pytest

from app.services import marketing_retention_campaign_plan as plan
from app.services.marketing_campaign_v2_template_upload_service import validate_template

CUT = date(2026, 11, 30)
TODAY = date(2026, 12, 1)
NOW = datetime(2026, 12, 1, 22, tzinfo=timezone.utc)


def row(member="100", phone="6861234567", **changes):
    return NS(**{**dict(id_socio=member, telefono_digits=phone, nombre="Ana QA",
        pin="PIN", aplica_kpi=True, fecha_ingreso_local=datetime(2026,8,1),
        fecha_vencimiento_date=date(2026,12,31), sucursal_raw="A", tarifa="MENSUAL"), **changes})


def test_template_uses_official_validator_and_utf16_offsets():
    raw = plan.template_payload()
    validated = validate_template(raw)
    assert validated["category"] == "MARKETING"
    assert [x["example"] for x in validated["fields"]] == ["Ana","Mexicali Centro"]
    assert "\U0001f4aa" in validated["message"] and "\U0001f525" in validated["message"]
    assert validated["catalog"]["variables"] == {"1":"first_name","2":"branch"}
    material = {k:validated[k] for k in ("name","message","category","fields","buttons")}
    material.update(variables=validated["catalog"]["variables"],file_url="",image_sha256=None)
    assert plan.expected_fingerprint() == sha256(json.dumps(material,sort_keys=True).encode()).hexdigest()


def template(**changes):
    return NS(**{**dict(id=17,template_name=plan.NAME,is_active=True,
        upload_fingerprint=plan.expected_fingerprint(),variables_json=plan.VARIABLES,
        purposes_json=[plan.PURPOSE],metadata_json={},compatible_channel_ids_json=["CH1"]), **changes})


def test_no_wildcard_approval_or_wrong_content():
    assert plan._template_status(None,"CH1") == "TEMPLATE_NOT_UPLOADED"
    assert plan._template_status(template(),"CH1") == "CATALOG_APPROVED_PRECHECK_ONLY"
    assert plan._template_status(template(),"CH2") == "CHANNEL_APPROVAL_NOT_VERIFIED"
    assert plan._template_status(template(compatible_channel_ids_json=[]),"CH1") == "CHANNEL_APPROVAL_NOT_VERIFIED"
    assert plan._template_status(template(upload_fingerprint="wrong"),"CH1") == "TEMPLATE_CONTENT_MISMATCH"
    assert plan._template_status(template(is_active=False),"CH1") == "TEMPLATE_INACTIVE"


def test_current_contact_revalidation():
    member=NS(branch_id=1)
    old=row()
    resolver=NS(resolve=lambda k:NS(sucursal_id=1) if k=="A" else NS(sucursal_id=2))
    phones={"6861234567":{"100"},"6861234568":{"100"}}
    def check(value, blacklist=set()):
        return plan._current_exclusion(member,value,old,phones,blacklist,resolver,TODAY)
    assert check(old) is None
    assert check(None) == "CURRENT_MEMBER_MISSING_OR_AMBIGUOUS"
    assert check(row(aplica_kpi=False)) == "CURRENT_MEMBERSHIP_NOT_ELIGIBLE"
    assert check(row(fecha_vencimiento_date=CUT)) == "CURRENT_MEMBERSHIP_NOT_ELIGIBLE"
    assert check(row(pin="OTHER")) == "CURRENT_IDENTITY_CHANGED"
    assert check(row(sucursal_raw="B")) == "CURRENT_BRANCH_CHANGED_OR_UNRESOLVED"
    assert check(row(phone="6861234568")) == "CURRENT_PHONE_CHANGED"
    assert check(old,{"6861234567"}) == "BLACKLISTED"
    phones["6861234567"].add("101")
    assert check(old) == "SHARED_CURRENT_PHONE"


def test_csv_reuses_import_columns_without_writing_file():
    data=plan._csv_payload([(row(),"CANON_A")])
    parsed=list(csv.DictReader(io.StringIO(data.decode("utf-8"))))
    assert parsed==[dict(sucursal="CANON_A",telefono="6861234567",nombre="Ana QA",
        pin="PIN",id_socio="100",tarifa_actual="MENSUAL",fecha_vencimiento="2026-12-31")]


def test_cohort_plan_read_only_and_exact_import_match(monkeypatch):
    members=[NS(member_id="100",branch_id=1,exclusion=None),
             NS(member_id="101",branch_id=1,exclusion="SHARED_PHONE")]
    run=NS(id=2,evidence=dict(rule_version=plan.retention.RULE_VERSION,
        branch_ids=[1],candidate_count=2,active_snapshot_id=168))
    class Query:
        def __init__(self, model): self.model=model
        def filter_by(self,**kw): return self
        def first(self): return run
        def all(self): return members
    # No methods for add, commit, campaign creation or sending.
    session=NS(query=lambda model:Query(model))
    monkeypatch.setattr(plan,"db",NS(session=session))
    monkeypatch.setattr(plan,"_scope",lambda actor:NS(allowed_branch_ids=(1,)))
    monkeypatch.setattr(plan.retention,"_exact_snapshot",lambda day:(NS(id=168),[row(),row("101","6861234568")]))
    monkeypatch.setattr(plan,"CampaignV2DispatchBranchResolver",
        lambda **kw:NS(resolve=lambda raw:NS(sucursal_id=1,sucursal_canon="A")))
    route={"branch_id":1,"branch":"A","outbound_channel_id":"CH1","status":"CATALOG_APPROVED_PRECHECK_ONLY"}
    monkeypatch.setattr(plan,"_inspect_templates",lambda scope,stage=1:(template(),{1:route},{},[]))
    monkeypatch.setattr(plan,"get_blacklisted_phones",lambda **kw:set())
    monkeypatch.setattr(plan,"load_history",lambda **kw:[])
    def importer(**kw):
        assert kw["purpose"]=="ACTIVE_MEMBERS" and kw["allowed_sucursal_keys"]==["A"]
        assert len(list(csv.DictReader(io.StringIO(kw["file_bytes"].decode()))))==1
        return dict(unique_recipient_count=1,blacklist_excluded_count=0,branch_counts={"A":1},preview_fingerprint="test")
    monkeypatch.setattr(plan,"preview_excel_campaign",importer)
    result=plan.campaign_plan(cutoff=CUT,actor_id=47,now=NOW)
    assert result["candidate_count"]==2 and result["potential_recipients"]==1
    assert result["excluded"]=={"FROZEN_SHARED_PHONE":1}
    assert result["import_matched_recipients"]==1
    assert not result["consent_verified"] and not result["cooldown_verified"]
    assert result["campaigns_created"]==result["provider_requests"]==0 and not result["send_authorized"]
    assert "6861234567" not in json.dumps(result)

def test_live_rechecks_closed_attendance_and_current_active_snapshot(monkeypatch):
    from datetime import timedelta
    members=[NS(member_id="100",branch_id=1,exclusion=None),
             NS(member_id="101",branch_id=1,exclusion=None)]
    run=NS(id=2,evidence=dict(rule_version=plan.retention.RULE_VERSION,
        branch_ids=[1],candidate_count=2,active_snapshot_id=168))
    class Query:
        def filter_by(self,**kw): return self
        def first(self): return run
        def all(self): return members
    monkeypatch.setattr(plan,"db",NS(session=NS(query=lambda model:Query())))
    monkeypatch.setattr(plan,"_scope",lambda actor:NS(allowed_branch_ids=(1,)))
    closed_rows=[row(),row("101","6861234568")]
    current=NS(id=169,captured_at=NOW-timedelta(minutes=20),row_count_rejected=0)
    def snapshot(day):
        return (current,closed_rows) if day==TODAY else (NS(id=168),closed_rows)
    monkeypatch.setattr(plan.retention,"_exact_snapshot",snapshot)
    monkeypatch.setattr(plan.retention,"_evaluate",lambda *a:(
        {"active_snapshot_id":168,"attendance_run_ids":[150]},
        [{"member_id":"100","branch_id":1,"exclusion":None}]))
    monkeypatch.setattr(plan.retention,"_coverage",lambda *a:{"attendance_run_ids":[150]})
    monkeypatch.setattr(plan,"CampaignV2DispatchBranchResolver",
        lambda **kw:NS(resolve=lambda raw:NS(sucursal_id=1,sucursal_canon="A")))
    route={"branch_id":1,"branch":"A","status":"TEMPLATE_NOT_UPLOADED"}
    monkeypatch.setattr(plan,"_inspect_templates",lambda scope,stage=1:(None,{1:route},{},[]))
    monkeypatch.setattr(plan,"get_blacklisted_phones",lambda **kw:set())
    monkeypatch.setattr(plan,"load_history",lambda **kw:[])
    result=plan.campaign_plan(cutoff=CUT,actor_id=47,live=True,now=NOW)
    assert result["potential_recipients"]==1
    assert result["excluded"]=={"LATEST_CLOSED_NOT_CANDIDATE":1}
    assert result["current_sources"]["current_active_snapshot_id"]==169
    assert not result["current_sources"]["same_day_attendance_verified"]
    assert not result["send_authorized"]
    current.captured_at=NOW-timedelta(minutes=121)
    with pytest.raises(plan.retention.RetentionPreviewBlocked,match="CURRENT_ACTIVE_SNAPSHOT_STALE"):
        plan.campaign_plan(cutoff=CUT,actor_id=47,live=True,now=NOW)

def test_all_four_payloads_match_registered_manifest():
    from pathlib import Path
    root=Path(__file__).resolve().parents[3]
    entries=json.loads((root/"docs/operaciones/PREVENCION_DESERCION_ROTACION_V2.json").read_text(encoding="utf-8"))["templates"]
    for stage,entry in enumerate(entries,1):
        assert entry["payload"]["name"] == f"prevencion_desercion_v{stage + 4}"
        assert "HOY ENTRENO" in entry["payload"]["message"]
        assert plan.template_payload(stage)==entry["payload"]
        assert plan.expected_fingerprint(stage)==entry["expected_fingerprint"]
        assert plan._template_status(template(template_name=plan.TEMPLATE_NAMES[stage],
            upload_fingerprint=entry["expected_fingerprint"]),"CH1",stage)=="CATALOG_APPROVED_PRECHECK_ONLY"
    assert plan._template_status(template(),"CH1",2)=="TEMPLATE_CONTENT_MISMATCH"

def test_rotation_groups_isolate_unapproved_channel_and_recent_contacts(monkeypatch):
    from datetime import timedelta
    from app.services.marketing_retention_sequence import ContactEvidence
    members=[NS(member_id=str(i),branch_id=1 if i<103 else 2,exclusion=None) for i in range(100,104)]
    rows=[row(str(i),f"6861234{i:03d}",sucursal_raw="A" if i<103 else "B") for i in range(100,104)]
    run=NS(id=2,evidence=dict(rule_version=plan.retention.RULE_VERSION,
        branch_ids=[1,2],candidate_count=4,active_snapshot_id=168))
    class Query:
        def filter_by(self,**kw): return self
        def first(self): return run
        def all(self): return members
    monkeypatch.setattr(plan,"db",NS(session=NS(query=lambda model:Query())))
    monkeypatch.setattr(plan,"_scope",lambda actor:NS(allowed_branch_ids=(1,2)))
    monkeypatch.setattr(plan.retention,"_exact_snapshot",lambda day:(NS(id=168),rows))
    monkeypatch.setattr(plan,"CampaignV2DispatchBranchResolver",
        lambda **kw:NS(resolve=lambda raw:NS(sucursal_id=1 if raw=="A" else 2,sucursal_canon=raw)))
    monkeypatch.setattr(plan,"get_blacklisted_phones",lambda **kw:set())
    monkeypatch.setattr(plan,"load_history",lambda **kw:[
        ContactEvidence(10,"101","6861234101",1,"SUBMITTED",NOW-timedelta(days=31),"P10"),
        ContactEvidence(11,"102","6861234102",1,"SUBMITTED",NOW-timedelta(days=15),"P11"),
    ])
    def inspect(scope,stage):
        t=template(id=stage,template_name=plan.TEMPLATE_NAMES[stage],
                   upload_fingerprint=plan.expected_fingerprint(stage))
        return t,{1:{"branch_id":1,"branch":"A","status":"CATALOG_APPROVED_PRECHECK_ONLY"},
                  2:{"branch_id":2,"branch":"B","status":"CHANNEL_APPROVAL_NOT_VERIFIED"}},{},[]
    monkeypatch.setattr(plan,"_inspect_templates",inspect)
    def importer(**kw):
        assert kw["allowed_sucursal_keys"]==["A"]
        return dict(unique_recipient_count=1,blacklist_excluded_count=0,
                    branch_counts={"A":1},preview_fingerprint="test")
    monkeypatch.setattr(plan,"preview_excel_campaign",importer)
    result=plan.campaign_plan(cutoff=CUT,actor_id=47,now=NOW)
    assert result["excluded"]=={"CONTACT_COOLDOWN_30D":1}
    assert result["potential_recipients"]==3
    assert result["import_matched_recipients"]==2
    assert [(r["branch_id"],r["stage"],r["status"]) for r in result["branches"]]==[
        (1,1,"IMPORT_PREVIEW_MATCH"),(1,2,"IMPORT_PREVIEW_MATCH"),(2,1,"CHANNEL_APPROVAL_NOT_VERIFIED")]
    assert result["template_id"] is None and result["send_authorized"] is False
