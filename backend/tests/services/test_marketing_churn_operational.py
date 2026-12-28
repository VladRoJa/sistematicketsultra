"""Synthetic operational and worker admission tests. No Gasca or iVentas requests."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock
import json

import pytest

from app.services import marketing_churn_operational_gates as gates
from app.services.marketing_churn_eligibility import ChurnCandidate
from app.services.marketing_churn_weekly_plan import PlannedContact

DAY = date(2026, 11, 30)
NOW = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)


def configure(monkeypatch, mode="SEND"):
    values = {
        "CHURN_IVENTAS_MODE":mode, "CHURN_IVENTAS_START_DATE":DAY.isoformat(),
        "CHURN_IVENTAS_OPERATOR_ID":"47", "CHURN_IVENTAS_BRANCH_KEYS":"A,B",
        "CHURN_IVENTAS_TEMPLATE_IDS":json.dumps({k:i for i,k in enumerate(sorted(gates.STAGES),1)}),
        "CHURN_IVENTAS_DEPENDENCY":gates.DEPENDENCY_KEY,
        "CHURN_IVENTAS_CADENCE":gates.CADENCE_LAST_MONDAY,
        "CHURN_IVENTAS_MAX_SOURCE_AGE_MINUTES":"120",
    }
    for k,v in values.items():
        monkeypatch.setenv(k,v)


def test_off_by_default_and_explicit_dependency_cadence(monkeypatch):
    monkeypatch.setenv("CHURN_IVENTAS_MODE","OFF")
    assert gates.churn_settings(DAY) is None
    configure(monkeypatch)
    settings = gates.churn_settings(DAY)
    assert settings.mode == "SEND" and len(settings.template_ids) == 8
    assert gates.churn_settings(DAY + timedelta(days=1)) is None
    monkeypatch.setenv("CHURN_IVENTAS_DEPENDENCY","reports.cobranza_recurrente_rechazados")
    with pytest.raises(gates.ChurnOperationalBlocked, match="CONFIG_INVALID"):
        gates.churn_settings(DAY)
    configure(monkeypatch)
    monkeypatch.setenv("CHURN_IVENTAS_TEMPLATE_IDS",'{"A1":1}')
    with pytest.raises(gates.ChurnOperationalBlocked, match="CONFIG_INVALID"):
        gates.churn_settings(DAY)


def test_wait_for_terminal_collection_then_isolate_failed_branch(monkeypatch):
    configure(monkeypatch)
    settings = gates.churn_settings(DAY)
    evidence = {"business_date":DAY.isoformat(),"evidence_truncated":False,
                "counts":{"branches_expected":2,"branches_observed":2,"branches_missing":0,"branches_pending":1},
                "branches":[{"branch":"A","status":"SUBMITTED"},{"branch":"B","status":"PENDING"}]}
    monkeypatch.setattr(gates,"read_multibranch_day",lambda *a,**kw:evidence)
    with pytest.raises(gates.ChurnOperationalBlocked, match="COLLECTION_NOT_TERMINAL"):
        gates.dependency_ready_branches(day=DAY, settings=settings, session=object())
    evidence["counts"]["branches_pending"]=0
    evidence["branches"][1]["status"]="REVIEW_REQUIRED"
    assert gates.dependency_ready_branches(day=DAY,settings=settings,session=object())=={"A"}
    evidence["evidence_truncated"]=True
    with pytest.raises(gates.ChurnOperationalBlocked,match="COLLECTION_EVIDENCE_MISSING"):
        gates.dependency_ready_branches(day=DAY,settings=settings,session=object())


def test_freshness_checks_local_day_and_age():
    assert gates._fresh(NOW-timedelta(minutes=119), NOW, 120)
    assert not gates._fresh(NOW-timedelta(minutes=121), NOW, 120)
    assert not gates._fresh(NOW+timedelta(seconds=1),NOW,120)
    assert not gates._fresh(NOW.replace(tzinfo=None),NOW,120)
    midnight = datetime(2026,11,30,8,10,tzinfo=timezone.utc)
    assert not gates._fresh(midnight-timedelta(minutes=20),midnight,120)


def test_operational_preview_and_send_reuse_exact_planned_cohorts(monkeypatch):
    from app.warehouse.jobs import churn_monthly_iventas_job as job
    configure(monkeypatch,"PREVIEW")
    session = Mock()
    monkeypatch.setattr(job,"_require_actor",lambda *a:None)
    monkeypatch.setattr(job,"_wait_for_dispatch_capacity",lambda *a:True)
    monkeypatch.setattr(job,"_audit_query",lambda *a:NS(first=lambda:None))
    monkeypatch.setattr(job,"dependency_ready_branches",lambda **kw:{"A"})
    monkeypatch.setattr(job,"refresh_monthly_expired_sources",lambda **kw:[3,4])
    monkeypatch.setattr(job,"fresh_current_active_snapshot",lambda **kw:NS(id=2))
    monkeypatch.setattr(job,"verified_source_branches",lambda **kw:{"A","B"})
    monkeypatch.setattr(job,"_reconcile_pending",lambda *a:None)
    sources={"fresh_expired_snapshot_ids":[3,4],"current_active_snapshot_id":2,"kpi_snapshot_id":1}
    candidates=(PlannedContact(ChurnCandidate(1,"1001","A","A"),1),
                PlannedContact(ChurnCandidate(2,"1002","B","B"),1))
    monkeypatch.setattr(job,"evaluate_weekly_churn",lambda **kw:(
        {"sources":sources,"potential":2,"sequence_potential":2},candidates))
    monkeypatch.setattr(job,"CampaignV2DispatchBranchResolver",
                        lambda **kw:NS(resolve=lambda key:NS(sucursal_canon=key)))
    monkeypatch.setattr(job,"inspect_template_cohorts",lambda **kw:[
        {"branch":"A","stage":"A1","status":"CATALOG_MATCH_PRECHECK_ONLY"}])
    monkeypatch.setattr(job,"_claim_run",lambda *a:12)
    audit=Mock()
    monkeypatch.setattr(job,"_audit",audit)
    freeze=Mock(return_value={"campaign_id":101})
    queue=Mock(return_value={"status":"QUEUED","job_id":301})
    monkeypatch.setattr(job,"_freeze_verified_cohort",freeze)
    monkeypatch.setattr(job,"enqueue_verified_campaign",queue)
    monkeypatch.setattr(job,"inspect_frozen_churn_preflight",lambda **kw:{"status":"QUOTED_NOT_AUTHORIZED"})
    session.query.return_value.filter.return_value.all.return_value=[("6861000001",)]
    result=job.run_churn_monday(now=NOW,session=session)
    assert result["status"]=="PREVIEW_COMPLETED"
    assert result["cohort_status_counts"]=={"PREVIEW_READY":1}
    freeze.assert_not_called()
    queue.assert_not_called()
    configure(monkeypatch,"SEND")
    result=job.run_churn_monday(now=NOW,session=session)
    assert result["status"]=="QUEUE_PHASE_FINISHED"
    assert result["cohort_status_counts"]=={"QUEUED":1}
    assert freeze.call_args.kwargs["planned"]==[candidates[0]]
    assert freeze.call_args.kwargs["sources"]["churn_run_id"]==12
    assert queue.call_args.kwargs["expected_branch"]=="A"
    assert queue.call_args.kwargs["expected_phones"]=={"6861000001"}
    assert audit.call_count==4

    from app.services import marketing_contract_pause_gate as pause
    pause_policy = pause.PauseSettings("ENFORCE", DAY.replace(month=1,day=1))
    evidence = pause.PauseEvidence(15, "a"*64, "b"*64, frozenset({"1001"}))
    monkeypatch.setattr(job, "pause_settings", lambda day:pause_policy)
    monkeypatch.setattr(job, "refresh_pause_evidence", lambda **kw:15)
    monkeypatch.setattr(job, "load_pause_evidence", lambda **kw:evidence)
    freeze.reset_mock()
    queue.reset_mock()
    result=job.run_churn_monday(now=NOW,session=session)
    assert result["excluded_contract_pause_recipients"] == 1
    assert result["contract_pause_exclusions"] == [
        {"branch":"A","reason":"CONTRACT_PAUSED_REPORTED","count":1}]
    freeze.assert_not_called()
    queue.assert_not_called()
    monkeypatch.setattr(job, "refresh_pause_evidence",
                        Mock(side_effect=pause.ContractPauseBlocked("CONTRACT_PAUSE_REFRESH_FAILED")))
    with pytest.raises(pause.ContractPauseBlocked, match="REFRESH_FAILED"):
        job.run_churn_monday(now=NOW,session=session)
    freeze.assert_not_called()
    queue.assert_not_called()


def test_worker_revalidates_active_members_and_monday(monkeypatch):
    from app.services import marketing_churn_worker_gate as worker
    configure(monkeypatch)
    settings=gates.churn_settings(DAY)
    tid=settings.template_ids["A1"]
    from app.services.marketing_churn_eligibility import KPI_POLICY
    classification={"policy":KPI_POLICY,"classification_sha256":"a"*64}
    sources={"fresh_expired_snapshot_ids":[3,4],"current_active_snapshot_id":2,"kpi_snapshot_id":1,
             "kpi_classification":classification}
    campaign=NS(id=101,source="EXCEL_IMPORT",created_by_user_id=47,
        name="RECUPERACION CHURN - 2026-11-30 - A - A1",
        audience_definition_json={"source_metadata":{
            "automation_job":"reports.churn_mensual_iventas","business_date":DAY.isoformat(),
            "isolated_branch_key":"A","churn_stage":"A1","template_id_at_freeze":tid,
            "churn_sources":{**sources,"churn_run_id":12}}})
    child=NS(campaign_v2_id=101,sucursal_canon="A",template_id=tid,recipient_count=1)
    contact=NS(episode_id=1,recipient_id=201,member_id="1001",business_date=DAY,
               segment="A",stage=1,status="LINKED",branch_key="A",is_pilot=False)
    recipient=NS(id=201,member_id="1001",socios_vencidos_cartera_id=1,phone_mx10="6861000001",
                 member_name="Synthetic",member_pin="123")
    episode=NS(id=1,telefono_digits="6861000001",nombre="Synthetic",pin="123")
    session=Mock()
    session.get.return_value=NS(action="CHURN_WEEKLY_RUN",performed_by_user_id=47,details={
        "source":"reports_scheduler","job_key":"reports.churn_mensual_iventas",
        "business_date":DAY.isoformat(),"mode":"SEND","status":"STARTED","sources":sources})
    def query(model):
        rows={worker.Contact:[contact],worker.Recipient:[recipient],worker.Episode:[episode]}[model]
        return NS(filter=lambda *a:NS(all=lambda:rows))
    session.query.side_effect=query
    monkeypatch.setattr(worker,"dependency_ready_branches",lambda **kw:{"A"})
    monkeypatch.setattr(worker,"fresh_monthly_snapshots",lambda **kw:([3,4],{"A"}))
    monkeypatch.setattr(worker,"verified_source_branches",lambda **kw:{"A"})
    monkeypatch.setattr(worker,"CampaignV2DispatchBranchResolver",lambda **kw:NS(resolve=lambda key:NS(sucursal_canon=key)))
    monkeypatch.setattr(worker,"inspect_template_cohorts",lambda **kw:[{"status":"CATALOG_MATCH_PRECHECK_ONLY"}])
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":sources},(ChurnCandidate(1,"1001","A","A"),)))
    args=dict(campaign=campaign,child=child,actor_id=47,session=session)
    worker.verify_churn_worker_claim(**args,now=NOW)

    from app.services import marketing_contract_pause_gate as pause
    policy = pause.PauseSettings("ENFORCE", DAY.replace(month=1,day=1))
    evidence = pause.PauseEvidence(15, "a"*64, "b"*64, frozenset({"1001"}))
    monkeypatch.setattr(worker, "pause_settings", lambda day:policy)
    monkeypatch.setattr(worker, "load_pause_evidence", lambda **kw:evidence)
    with pytest.raises(gates.ChurnOperationalBlocked, match="WORKER_BINDING_REQUIRED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    binding=evidence.binding(policy)
    campaign.audience_definition_json["source_metadata"]["churn_sources"]["contract_pause"]=binding
    sources["contract_pause"]=binding
    with pytest.raises(gates.ChurnOperationalBlocked, match="CONTRACT_PAUSE_AUDIENCE_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker, "load_pause_evidence", lambda **kw:pause.PauseEvidence(
        16, "a"*64, "b"*64, frozenset()))
    with pytest.raises(gates.ChurnOperationalBlocked, match="CONTRACT_PAUSE_EVIDENCE_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker, "pause_settings", lambda day:None)
    del sources["contract_pause"]
    del campaign.audience_definition_json["source_metadata"]["churn_sources"]["contract_pause"]
    monkeypatch.setattr(worker,"fresh_monthly_snapshots",lambda **kw:([3,5],{"A"}))
    with pytest.raises(gates.ChurnOperationalBlocked, match="MONTHLY_EXPIRED_SNAPSHOT_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker,"fresh_monthly_snapshots",lambda **kw:([3,4],{"A"}))
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":{**sources,"current_active_snapshot_id":99}},(ChurnCandidate(1,"1001","A","A"),)))
    with pytest.raises(gates.ChurnOperationalBlocked, match="CURRENT_ACTIVE_SNAPSHOT_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":{**sources,"kpi_classification":{**classification,"classification_sha256":"b"*64}}},
        (ChurnCandidate(1,"1001","A","A"),)))
    with pytest.raises(gates.ChurnOperationalBlocked,match="KPI_CLASSIFICATION_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":{k:v for k,v in sources.items() if k!="kpi_classification"}},
        (ChurnCandidate(1,"1001","A","A"),)))
    with pytest.raises(gates.ChurnOperationalBlocked,match="KPI_CLASSIFICATION_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":sources},(ChurnCandidate(1,"1001","A","A"),)))
    with pytest.raises(gates.ChurnOperationalBlocked,match="CHURN_WORKER_AUTHORIZATION_INVALID"):
        worker.verify_churn_worker_claim(**args,now=NOW+timedelta(days=1))
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:({"sources":sources},()))
    with pytest.raises(gates.ChurnOperationalBlocked,match="CHURN_AUDIENCE_CHANGED"):
        worker.verify_churn_worker_claim(**args,now=NOW)

@pytest.mark.parametrize("day, lengths", [
    (date(2026,11,30), [7,7,7,7,2]),
    (date(2026,12,7), [7]),
    (date(2026,12,14), [7,7]),
    (date(2026,8,31), [7,7,7,7,3]),
    (date(2026,6,1), [1]),
    (date(2028,2,29), [7,7,7,7,1]),
])
def test_monthly_windows_have_exact_disjoint_coverage(day, lengths):
    windows = gates.monthly_expired_windows(day)
    assert [(end-start).days+1 for start,end in windows] == lengths
    assert windows[0][0] == day.replace(day=1) and windows[-1][1] == day
    assert all(right[0] == left[1]+timedelta(days=1) for left,right in zip(windows,windows[1:]))


def test_refresh_resumes_only_missing_windows_and_stops_on_failure(monkeypatch):
    from app.services import marketing_churn_source_refresh as refresh
    windows = gates.monthly_expired_windows(DAY)
    ready = {windows[0]:10}
    calls = []
    def observe(start,end,**kwargs):
        if (start,end) not in ready:
            raise gates.ChurnOperationalBlocked("MONTHLY_EXPIRED_REFRESH_REQUIRED")
        return ready[start,end], {"A"}
    def sync(date_from,date_to,**kwargs):
        key = date_from,date_to
        calls.append(key)
        if key == windows[2] and len(calls)==2:
            raise RuntimeError("synthetic extraction failed")
        ready[key]=10+windows.index(key)
        return {"snapshot_id":ready[key]}
    monkeypatch.setattr(refresh,"fresh_expired_window",observe)
    monkeypatch.setattr(refresh,"sync_socios_vencidos_period",sync)
    monkeypatch.setattr(refresh,"fresh_monthly_snapshots",lambda **kw:([ready[w] for w in windows],{"A"}))
    args=dict(day=DAY,clock=lambda:NOW,max_age_minutes=120,session=Mock(),requested_by="qa")
    with pytest.raises(RuntimeError,match="synthetic extraction failed"):
        refresh.refresh_monthly_expired_sources(**args)
    assert calls == list(windows[1:3])
    assert refresh.refresh_monthly_expired_sources(**args)==[10,11,12,13,14]
    assert calls == list(windows[1:3])+list(windows[2:])


def test_refresh_rejects_snapshot_id_mismatch(monkeypatch):
    from app.services import marketing_churn_source_refresh as refresh
    observe = Mock(side_effect=[gates.ChurnOperationalBlocked("missing"),(12,{"A"})])
    monkeypatch.setattr(refresh,"fresh_expired_window",observe)
    monkeypatch.setattr(refresh,"sync_socios_vencidos_period",lambda **kw:{"snapshot_id":13})
    with pytest.raises(gates.ChurnOperationalBlocked, match="MONTHLY_EXPIRED_REFRESH_NOT_CONFIRMED"):
        refresh.refresh_monthly_expired_sources(
            day=DAY,clock=lambda:NOW,max_age_minutes=120,session=Mock(),requested_by="qa")


def test_pilot_configuration_exact_day_cap_and_source_identity(monkeypatch):
    configure(monkeypatch, "PREVIEW")
    pilot = date(2026, 12, 3)
    monkeypatch.setenv("CHURN_IVENTAS_START_DATE", "2026-12-07")
    assert gates.churn_settings(pilot) is None
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_DATE", pilot.isoformat())
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_MAX_RECIPIENTS", "598")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_ACTIVE_SNAPSHOT_ID", "175")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_EXPIRED_SNAPSHOT_IDS", "177")
    settings = gates.churn_settings(pilot)
    assert settings.mode == "SEND" and settings.pilot_limit == 598
    gates.require_pilot_sources(settings, {"current_active_snapshot_id":175,"fresh_expired_snapshot_ids":[177]})
    with pytest.raises(gates.ChurnOperationalBlocked, match="PILOT_APPROVED_SOURCES_CHANGED"):
        gates.require_pilot_sources(settings, {"current_active_snapshot_id":176,"fresh_expired_snapshot_ids":[177]})
    assert gates.churn_settings(date(2026,12,4)) is None
    normal = gates.churn_settings(date(2026,12,7))
    assert normal.mode == "PREVIEW" and normal.pilot_limit == 0
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_MAX_RECIPIENTS", "0")
    with pytest.raises(gates.ChurnOperationalBlocked, match="PILOT_CONFIG_INVALID"):
        gates.churn_settings(pilot)
    monkeypatch.setenv("CHURN_IVENTAS_MODE", "OFF")
    assert gates.churn_settings(pilot) is None


def test_worker_pilot_requires_live_day_exact_sources_and_cap(monkeypatch):
    from app.services import marketing_churn_worker_gate as worker
    configure(monkeypatch,"PREVIEW")
    DAY = date(2026,12,3)
    NOW = datetime(2026,12,3,21,tzinfo=timezone.utc)
    monkeypatch.setenv("CHURN_IVENTAS_START_DATE","2026-12-07")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_DATE",DAY.isoformat())
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_MAX_RECIPIENTS","598")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_ACTIVE_SNAPSHOT_ID","2")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_EXPIRED_SNAPSHOT_IDS","3,4")
    settings=gates.churn_settings(DAY)
    tid=settings.template_ids["A1"]
    from app.services.marketing_churn_eligibility import KPI_POLICY
    classification={"policy":KPI_POLICY,"classification_sha256":"a"*64}
    sources={"fresh_expired_snapshot_ids":[3,4],"current_active_snapshot_id":2,"kpi_snapshot_id":1,
             "kpi_classification":classification}
    campaign=NS(id=101,source="EXCEL_IMPORT",created_by_user_id=47,
        name="RECUPERACION CHURN - 2026-12-03 - A - A1",
        audience_definition_json={"source_metadata":{
            "automation_job":"reports.churn_mensual_iventas","business_date":DAY.isoformat(),
            "isolated_branch_key":"A","churn_stage":"A1","template_id_at_freeze":tid,
            "churn_sources":{**sources,"pilot_limit":598,"churn_run_id":12}}})
    child=NS(campaign_v2_id=101,sucursal_canon="A",template_id=tid,recipient_count=1)
    contact=NS(episode_id=1,recipient_id=201,member_id="1001",business_date=DAY,
               segment="A",stage=1,status="LINKED",branch_key="A",is_pilot=True)
    recipient=NS(id=201,member_id="1001",socios_vencidos_cartera_id=1,phone_mx10="6861000001",
                 member_name="Synthetic",member_pin="123")
    episode=NS(id=1,telefono_digits="6861000001",nombre="Synthetic",pin="123")
    session=Mock()
    session.get.return_value=NS(action="CHURN_WEEKLY_RUN",performed_by_user_id=47,details={
        "source":"reports_scheduler","job_key":"reports.churn_mensual_iventas",
        "business_date":DAY.isoformat(),"mode":"SEND","status":"STARTED","sources":{**sources,"pilot_limit":598}})
    total = [598]
    def query(model):
        rows={worker.Contact:[contact],worker.Recipient:[recipient],worker.Episode:[episode]}[model]
        return NS(filter=lambda *a:NS(all=lambda:rows,count=lambda:total[0]))
    session.query.side_effect=query
    monkeypatch.setattr(worker,"dependency_ready_branches",lambda **kw:{"A"})
    monkeypatch.setattr(worker,"fresh_monthly_snapshots",lambda **kw:([3,4],{"A"}))
    monkeypatch.setattr(worker,"verified_source_branches",lambda **kw:{"A"})
    monkeypatch.setattr(worker,"CampaignV2DispatchBranchResolver",lambda **kw:NS(resolve=lambda key:NS(sucursal_canon=key)))
    monkeypatch.setattr(worker,"inspect_template_cohorts",lambda **kw:[{"status":"CATALOG_MATCH_PRECHECK_ONLY"}])
    monkeypatch.setattr(worker,"evaluate_monthly_churn",lambda **kw:(
        {"sources":sources},(ChurnCandidate(1,"1001","A","A"),)))
    args=dict(campaign=campaign,child=child,actor_id=47,session=session)
    worker.verify_churn_worker_claim(**args,now=NOW)

    total[0] = 599
    with pytest.raises(gates.ChurnOperationalBlocked, match="PILOT_RECIPIENT_LIMIT_EXCEEDED"):
        worker.verify_churn_worker_claim(**args,now=NOW)
    total[0] = 598
    with pytest.raises(gates.ChurnOperationalBlocked, match="CHURN_WORKER_AUTHORIZATION_INVALID"):
        worker.verify_churn_worker_claim(**args,now=NOW+timedelta(days=1))
    monkeypatch.delenv("CHURN_IVENTAS_PILOT_DATE")
    with pytest.raises(gates.ChurnOperationalBlocked, match="CHURN_WORKER_AUTHORIZATION_INVALID"):
        worker.verify_churn_worker_claim(**args,now=NOW)


def test_operational_pilot_uses_only_approved_sources_and_recipient_limit(monkeypatch):
    from app.warehouse.jobs import churn_monthly_iventas_job as job
    configure(monkeypatch,"PREVIEW")
    NOW = datetime(2026,12,3,21,tzinfo=timezone.utc)
    monkeypatch.setenv("CHURN_IVENTAS_START_DATE","2026-12-07")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_DATE","2026-12-03")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_MAX_RECIPIENTS","1")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_ACTIVE_SNAPSHOT_ID","2")
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_EXPIRED_SNAPSHOT_IDS","3,4")
    session = Mock()
    monkeypatch.setattr(job,"_require_actor",lambda *a:None)
    monkeypatch.setattr(job,"_wait_for_dispatch_capacity",lambda *a:True)
    monkeypatch.setattr(job,"_audit_query",lambda *a:NS(first=lambda:None))
    monkeypatch.setattr(job,"dependency_ready_branches",lambda **kw:{"A"})
    refresh = Mock(side_effect=AssertionError("Pilot cannot refresh approved sources"))
    monkeypatch.setattr(job,"refresh_monthly_expired_sources",refresh)
    monkeypatch.setattr(job,"fresh_monthly_snapshots",lambda **kw:([3,4],{"A","B"}))
    monkeypatch.setattr(job,"fresh_current_active_snapshot",lambda **kw:NS(id=2))
    monkeypatch.setattr(job,"verified_source_branches",lambda **kw:{"A","B"})
    monkeypatch.setattr(job,"_reconcile_pending",lambda *a:None)
    sources={"fresh_expired_snapshot_ids":[3,4],"current_active_snapshot_id":2,"kpi_snapshot_id":1}
    candidates=(PlannedContact(ChurnCandidate(1,"1001","A","A"),1),
                PlannedContact(ChurnCandidate(2,"1002","B","B"),1))
    planner = Mock(side_effect=lambda **kw:(
        {"sources":sources,"potential":2,"sequence_potential":2},candidates))
    monkeypatch.setattr(job,"evaluate_weekly_churn",planner)
    monkeypatch.setattr(job,"CampaignV2DispatchBranchResolver",
                        lambda **kw:NS(resolve=lambda key:NS(sucursal_canon=key)))
    monkeypatch.setattr(job,"inspect_template_cohorts",lambda **kw:[
        {"branch":"A","stage":"A1","status":"CATALOG_MATCH_PRECHECK_ONLY"}])
    monkeypatch.setattr(job,"_claim_run",lambda *a:12)
    audit=Mock()
    monkeypatch.setattr(job,"_audit",audit)
    freeze=Mock(return_value={"campaign_id":101})
    queue=Mock(return_value={"status":"QUEUED","job_id":301})
    monkeypatch.setattr(job,"_freeze_verified_cohort",freeze)
    monkeypatch.setattr(job,"enqueue_verified_campaign",queue)
    monkeypatch.setattr(job,"inspect_frozen_churn_preflight",lambda **kw:{"status":"QUOTED_NOT_AUTHORIZED"})
    session.query.return_value.filter.return_value.all.return_value=[("6861000001",)]

    with pytest.raises(gates.ChurnOperationalBlocked,match="PILOT_RECIPIENT_LIMIT_EXCEEDED"):
        job.run_churn_monday(now=NOW,session=session)
    freeze.assert_not_called()
    queue.assert_not_called()
    monkeypatch.setenv("CHURN_IVENTAS_PILOT_MAX_RECIPIENTS","2")
    result=job.run_churn_monday(now=NOW,session=session)
    assert result["status"]=="QUEUE_PHASE_FINISHED"
    assert planner.call_args.kwargs["pilot"] is True
    assert freeze.call_args.kwargs["sources"]["pilot_limit"]==2
    assert queue.call_args.kwargs["expected_branch"]=="A"
    refresh.assert_not_called()


def test_dispatch_backpressure_releases_db_transaction_and_times_out(monkeypatch):
    from app.warehouse.jobs import churn_monthly_iventas_job as job
    from types import SimpleNamespace as NS
    counts = iter([20, 19])
    rollbacks, sleeps = [], []
    query = NS(filter=lambda *a: NS(count=lambda: next(counts)))
    session = NS(query=lambda *a: query, rollback=lambda: rollbacks.append(True))
    monkeypatch.setattr(job.time, "monotonic", lambda: 0)
    monkeypatch.setattr(job.time, "sleep", sleeps.append)
    assert job._wait_for_dispatch_capacity(session)
    assert len(rollbacks) == 2 and sleeps == [3]
    query = NS(filter=lambda *a: NS(count=lambda: 20))
    assert not job._wait_for_dispatch_capacity(session, timeout_seconds=0)
