"""Synthetic contract pause evidence and admission tests; no network."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.services import marketing_contract_pause_gate as gate
from app.services.marketing_contract_pause_preview import identity_digest, pause_decision

DAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
START = date(2026, 1, 1)
SETTINGS = gate.PauseSettings("ENFORCE", START)
RAW = "a" * 64


def evidence_fixture():
    ids = ["1001", "1002"]
    snapshot = NS(id=19, warehouse_upload_id=11, captured_at=NOW-timedelta(minutes=1),
                  date_from=START, date_to=DAY, actor_id=47, member_ids=ids,
                  member_count=2, row_count=3, raw_sha256=RAW, identity_sha256=identity_digest(ids))
    upload = NS(id=11, status="ACTIVE", source_file_deleted_at=None,
                report_type=NS(key="contratos_pausados"), source=NS(key="gasca"),
                date_from=START, date_to=DAY, file_hash_sha256=RAW)
    audit = NS(performed_by_user_id=47, details={
        "capture_id":19, "sha256":RAW, "identity_sha256":snapshot.identity_sha256,
        "date_from":START.isoformat(), "date_to":DAY.isoformat(), "row_count":3,
        "unique_member_count":2, "capture_kind":"GASCA_PAUSE_EVENTS",
        "current_state_certified":False,
    })
    session = Mock()
    session.query.side_effect = lambda model: (
        NS(filter=lambda *a:NS(order_by=lambda *a:NS(first=lambda:snapshot)))
        if model is gate.Capture else NS(filter=lambda *a:NS(all=lambda:[audit]))
    )
    session.get.return_value=upload
    return session, snapshot, upload, audit


def load(session):
    return gate.load_pause_evidence(settings=SETTINGS, now=NOW,
        max_age_minutes=120, actor_id=47, session=session)


def test_opt_in_requires_history_not_individual_reactivation_attestation(monkeypatch):
    monkeypatch.delenv("CHURN_CONTRACT_PAUSE_MODE", raising=False)
    assert gate.pause_settings(DAY) is None
    monkeypatch.setenv("CHURN_CONTRACT_PAUSE_MODE", "ENFORCE")
    monkeypatch.delenv("CONTRACT_PAUSE_HISTORY_START", raising=False)
    with pytest.raises(gate.ContractPauseBlocked, match="RANGE_UNCONFIGURED"):
        gate.pause_settings(DAY)
    monkeypatch.setenv("CONTRACT_PAUSE_HISTORY_START", START.isoformat())
    monkeypatch.delenv("CONTRACT_PAUSE_SOURCE_ATTESTATION", raising=False)
    assert gate.pause_settings(DAY) == SETTINGS
    monkeypatch.setenv("CHURN_CONTRACT_PAUSE_MODE", "PREVIEW")
    assert gate.pause_settings(DAY).mode == "PREVIEW"
    monkeypatch.setenv("CHURN_CONTRACT_PAUSE_MODE", "ENFORCE")
    assert gate.pause_settings(DAY) == SETTINGS


def test_verified_evidence_and_member_hold():
    session, *_ = evidence_fixture()
    evidence = load(session)
    assert evidence.capture_id == 19
    assert pause_decision("001001", evidence.member_ids) == "CONTRACT_PAUSED_REPORTED"
    assert pause_decision(None, evidence.member_ids) == "CONTRACT_PAUSE_IDENTITY_UNKNOWN"
    gate.assert_pause_binding(settings=SETTINGS, evidence=evidence,
                              binding=evidence.binding(SETTINGS), member_ids=["1003"])
    for identity in ("1001", None, True):
        with pytest.raises(gate.ContractPauseBlocked, match="AUDIENCE_CHANGED"):
            gate.assert_pause_binding(settings=SETTINGS, evidence=evidence,
                                      binding=evidence.binding(SETTINGS), member_ids=[identity])


@pytest.mark.parametrize("field,value,reason", [
    ("captured_at", NOW-timedelta(minutes=121), "STALE_OR_SCOPE_CHANGED"),
    ("captured_at", NOW+timedelta(seconds=1), "STALE_OR_SCOPE_CHANGED"),
    ("actor_id", 48, "STALE_OR_SCOPE_CHANGED"),
    ("date_from", date(2026, 2, 1), "STALE_OR_SCOPE_CHANGED"),
    ("member_ids", ["1001"], "IDENTITY_EVIDENCE_INVALID"),
    ("member_ids", ["1001", "1003"], "IDENTITY_EVIDENCE_INVALID"),
    ("raw_sha256", "bad", "IDENTITY_EVIDENCE_INVALID"),
])
def test_incomplete_or_stale_snapshot_blocks(field, value, reason):
    session, snapshot, *_ = evidence_fixture()
    setattr(snapshot, field, value)
    with pytest.raises(gate.ContractPauseBlocked, match=reason):
        load(session)


def test_previous_day_is_accepted_only_when_requested():
    session, snapshot, upload, audit = evidence_fixture()
    yesterday = DAY - timedelta(days=1)
    snapshot.date_to = upload.date_to = yesterday
    audit.details["date_to"] = yesterday.isoformat()
    snapshot.captured_at = NOW - timedelta(days=1)

    def load_manual():
        return gate.load_pause_evidence(settings=SETTINGS, now=NOW, max_age_minutes=None,
            actor_id=47, session=session, allow_previous_day=True)

    assert load_manual().capture_id == 19
    with pytest.raises(gate.ContractPauseBlocked, match="STALE_OR_SCOPE_CHANGED"):
        load(session)
    snapshot.date_to = DAY - timedelta(days=2)
    snapshot.captured_at = NOW - timedelta(days=2)
    with pytest.raises(gate.ContractPauseBlocked, match="STALE_OR_SCOPE_CHANGED"):
        load_manual()


def test_latest_capture_prefers_today_and_ignores_older_days():
    engine = create_engine("sqlite://")
    gate.Capture.__table__.create(engine)
    with Session(engine) as session:
        def add(ident, day, hour):
            session.add(gate.Capture(
                id=ident, warehouse_upload_id=ident, actor_id=47, date_from=START, date_to=day,
                captured_at=datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc),
                raw_sha256=RAW, identity_sha256=RAW, row_count=1, member_count=1, member_ids=["1"]))
            session.commit()
        days = (DAY, DAY - timedelta(days=1))
        add(1, DAY - timedelta(days=2), 20)
        assert gate._latest_capture(session=session, days=days) is None
        add(2, DAY - timedelta(days=1), 16)
        add(3, DAY - timedelta(days=1), 20)
        assert gate._latest_capture(session=session, days=days).id == 3
        add(4, DAY, 9)
        assert gate._latest_capture(session=session, days=days).id == 4
    engine.dispose()


def test_raw_and_audit_provenance_required():
    session, snapshot, upload, audit = evidence_fixture()
    upload.file_hash_sha256 = "b"*64
    with pytest.raises(gate.ContractPauseBlocked, match="RAW_EVIDENCE_INVALID"):
        load(session)
    upload.file_hash_sha256 = RAW
    audit.details["unique_member_count"] = 99
    with pytest.raises(gate.ContractPauseBlocked, match="AUDIT_INVALID"):
        load(session)


def test_binding_change_and_preview_block():
    session, *_ = evidence_fixture()
    evidence = load(session)
    binding = evidence.binding(SETTINGS)
    binding["capture_id"] = 18
    with pytest.raises(gate.ContractPauseBlocked, match="EVIDENCE_CHANGED"):
        gate.assert_pause_binding(settings=SETTINGS, evidence=evidence,
                                  binding=binding, member_ids=["1003"])
    preview = gate.PauseSettings("PREVIEW", START)
    with pytest.raises(gate.ContractPauseBlocked, match="PREVIEW_CANNOT_SEND"):
        gate.assert_pause_binding(settings=preview, evidence=evidence,
                                  binding=evidence.binding(preview), member_ids=["1003"])
