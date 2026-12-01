"""PREVIEW: synthetic fixtures only, never provider requests."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
import importlib.util
import os
from pathlib import Path
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.services import marketing_retention_preview_service as svc
from app.warehouse.jobs import retention_preview_job as job

CUT = date(2026, 11, 15)
NOW = datetime(2026, 12, 16, 20, tzinfo=timezone.utc)
SCOPE = SimpleNamespace(is_global=True, allowed_branch_ids=(1, 2))
ROW = SimpleNamespace(id_socio="100", pin="PIN", nombre="QA", telefono_digits="6861234567",
                      aplica_kpi=True, fecha_ingreso_local=datetime(2026, 8, 1),
                      fecha_vencimiento_date=date(2026, 12, 31))
MEM = svc.health._EligibleMember("100", "PIN", "QA", 1, "QA", date(2026,8,1),
                                  date(2026,12,31), CUT, phone="6861234567")


@pytest.mark.parametrize("day,expected", [
    (date(2026,2,15),True), (date(2026,2,28),True), (date(2028,2,29),True),
    (date(2026,4,30),True), (date(2026,12,31),True), (date(2026,12,30),False),
    (date(2026,1,1),False), (date(2026,1,14),False),
])
def test_cadence(day, expected):
    assert svc.is_detection_cutoff(day) is expected


def test_off_and_send_rejected(monkeypatch):
    monkeypatch.delenv("RETENTION_IVENTAS_MODE", raising=False)
    assert job.run_retention_preview_day()["status"] == "OFF"
    monkeypatch.setenv("RETENTION_IVENTAS_MODE", "SEND")
    with pytest.raises(svc.RetentionPreviewBlocked, match="ONLY_PREVIEW"):
        job.run_retention_preview_day()
    monkeypatch.setenv("RETENTION_IVENTAS_MODE", "PREVIEW")
    monkeypatch.setenv("RETENTION_IVENTAS_START_CUTOFF", "2026-12-15")
    monkeypatch.setenv("RETENTION_IVENTAS_OPERATOR_ID", "47")
    assert job.run_retention_preview_day(now=datetime(2026,12,15,20,tzinfo=timezone.utc))["status"] == "NOT_DUE"


def test_contact_exclusions():
    by_member, by_phone = svc._row_index([ROW])
    assert svc._exclusion(MEM, CUT, by_member, by_phone, set()) is None
    assert svc._exclusion(MEM, CUT, by_member, by_phone, {"6861234567"}) == "BLACKLISTED"
    assert svc._exclusion(MEM, CUT, {}, by_phone, set()) == "NOT_IN_EXACT_SNAPSHOT"
    assert svc._exclusion(MEM, CUT, {"100":[ROW,ROW]}, by_phone, set()) == "AMBIGUOUS_MEMBER"
    assert svc._exclusion(MEM, CUT, by_member, {"6861234567":{"100","101"}}, set()) == "SHARED_PHONE"
    expired = SimpleNamespace(**{**vars(ROW),"fecha_vencimiento_date":CUT-timedelta(days=1)})
    assert svc._exclusion(MEM, CUT, {"100":[expired]}, by_phone, set()) == "ACTIVE_IDENTITY_UNVERIFIED"
    wrong = SimpleNamespace(**{**vars(ROW),"pin":"OTHER"})
    assert svc._exclusion(MEM, CUT, {"100":[wrong]}, by_phone, set()) == "ACTIVE_IDENTITY_UNVERIFIED"
    no_kpi = SimpleNamespace(**{**vars(ROW),"aplica_kpi":False})
    assert svc._exclusion(MEM, CUT, {"100":[no_kpi]}, by_phone, set()) == "ACTIVE_IDENTITY_UNVERIFIED"


def test_closed_cutoff_and_no_scope_access(monkeypatch):
    with pytest.raises(svc.RetentionPreviewBlocked, match="CUTOFF_NOT_CLOSED"):
        svc.preview_retention(cutoff=CUT, actor_id=47, now=datetime(2026,11,16,7,tzinfo=timezone.utc))
    with pytest.raises(svc.RetentionPreviewBlocked, match="NOT_SCHEDULED"):
        svc.preview_retention(cutoff=date(2026,11,14), actor_id=47, now=NOW)
    monkeypatch.setattr(svc, "db", SimpleNamespace(session=SimpleNamespace(get=lambda *a: None)))
    with pytest.raises(svc.RetentionPreviewBlocked, match="ACTOR_UNAUTHORIZED"):
        svc.preview_retention(cutoff=CUT, actor_id=47, now=NOW)


def test_evaluate_reuses_health_rule_and_preserves_exclusions(monkeypatch):
    from dataclasses import replace
    second = replace(MEM, id_socio="101", branch_id=2, phone="6861234568")
    recent = replace(MEM, id_socio="102")
    stale = replace(MEM, id_socio="103", snapshot_date=CUT-timedelta(days=1))
    stats = {m.id_socio: svc.health._MemberVisitStats(2, CUT-timedelta(days=20), CUT-timedelta(days=14))
             for m in (MEM,second,stale)}
    stats["102"] = svc.health._MemberVisitStats(2,CUT-timedelta(days=5),CUT-timedelta(days=1))
    state = svc.health._BaseHealthState(
        {m.id_socio:m for m in (MEM,second,recent,stale)}, frozenset(stats), (CUT,), 500, 495, stats,
    )
    snapshot = SimpleNamespace(id=11, captured_at=NOW, row_count_rejected=0)
    rows = [ROW, SimpleNamespace(**{**vars(ROW),"id_socio":"101","telefono_digits":"6861234568"})]
    monkeypatch.setattr(svc,"_exact_snapshot",lambda day:(snapshot,rows))
    monkeypatch.setattr(svc,"_coverage",lambda *args:{"attendance_run_ids":[10],"covered_branch_ids":[1,2]})
    monkeypatch.setattr(svc.health,"_build_state",lambda *a,**kw:(state,(1,2)))
    monkeypatch.setattr(svc,"db",SimpleNamespace(session=object()))
    monkeypatch.setattr(svc,"get_blacklisted_phones",lambda **kw:{"6861234568"})
    evidence, entries = svc._evaluate(CUT,SCOPE)
    assert evidence["candidate_count"] == 3
    assert evidence["counts"] == {"POTENTIAL":1,"BLACKLISTED":1,"NOT_IN_EXACT_SNAPSHOT":1}
    assert evidence["send_authorized"] is False
    assert not evidence["cooldown_verified"] and not evidence["consent_verified"]
    assert {e["member_id"] for e in entries} == {"100","101","103"}
    assert all("phone" not in e for e in entries)


def test_followup_status_does_not_treat_outside_base_as_confirmed_expired():
    assert svc._followup_status("100", set(), None) == "OUTSIDE_EXACT_ACTIVE_BASE"
    assert svc._followup_status("100", {"100"}, None) == "NO_RETURN_RECORDED"
    assert svc._followup_status("100", {"100"}, SimpleNamespace(visit_count=3)) == "RETURN_1_3"
    assert svc._followup_status("100", {"100"}, SimpleNamespace(visit_count=4)) == "RETURN_4_PLUS"


def test_postgres_migration_frozen_cohort_and_followup_idempotence(monkeypatch):
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires isolated PostgreSQL CI")
    parsed = make_url(url)
    assert parsed.host in {"localhost","127.0.0.1"} and parsed.database == "churn_preview_ci"
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                schema = "retention_" + uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                spec = importlib.util.spec_from_file_location("retention_migration",
                    Path(__file__).resolve().parents[2]/"migrations/versions/retprev120126_cohorts.py")
                migration = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(migration)
                with Operations.context(MigrationContext.configure(conn)):
                    migration.upgrade()
                with Session(bind=conn, join_transaction_mode="create_savepoint") as session:
                    monkeypatch.setattr(svc,"db",SimpleNamespace(session=session))
                    monkeypatch.setattr(svc,"_require_scope",lambda actor:SCOPE)
                    evidence = {"branch_ids":[1,2],"candidate_count":1,"provider_requests":0,"send_authorized":False}
                    entry = dict(member_id="100",branch_id=1,visit_count=2,last_visit_date=CUT-timedelta(days=14),exclusion=None)
                    monkeypatch.setattr(svc,"_evaluate",lambda *a:(evidence,[entry]))
                    assert svc.preview_retention(cutoff=CUT,actor_id=47,now=NOW)["status"] == "PREVIEW_READ_ONLY"
                    assert session.query(svc.Run).count() == 0
                    result = svc.preview_retention(cutoff=CUT,actor_id=47,now=NOW,persist=True)
                    assert result["status"] == "PREVIEW_COMPLETED"
                    again = svc.preview_retention(cutoff=CUT,actor_id=47,now=NOW,persist=True)
                    assert again["status"] == "ALREADY_OBSERVED" and again["run_id"] == result["run_id"]
                    assert session.query(svc.Member).count() == 1
                    end=CUT+timedelta(days=15)
                    from dataclasses import replace
                    current=replace(MEM,snapshot_date=end)
                    monkeypatch.setattr(svc,"_exact_snapshot",lambda day:(SimpleNamespace(id=12),[ROW]))
                    monkeypatch.setattr(svc,"_coverage",lambda *a:{"attendance_run_ids":[12]})
                    monkeypatch.setattr(svc.health,"_load_eligible_members",lambda *a,**k:({"100":current},{},(end,)))
                    monkeypatch.setattr(svc.health,"_load_member_visit_stats",lambda *a,**k:({"100":svc.health._MemberVisitStats(2,end,end)},10,10))
                    follow = svc.evaluate_followup(cutoff=CUT,horizon=15,actor_id=47,now=NOW)
                    assert follow["counts"] == {"RETURN_1_3":1} and follow["cohort_type"] == "PREVIEW_NOT_CONTACTED"
                    assert svc.evaluate_followup(cutoff=CUT,horizon=15,actor_id=47,now=NOW)["status"] == "ALREADY_OBSERVED"
                    member = session.query(svc.Member).one()
                    assert member.followups["15"]["visits"] == 2
                with Operations.context(MigrationContext.configure(conn)):
                    migration.downgrade()
            finally:
                tx.rollback()
    finally:
        engine.dispose()
