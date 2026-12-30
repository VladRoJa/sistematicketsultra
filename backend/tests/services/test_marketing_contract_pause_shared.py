"""No provider requests: shared pause filter and child admission."""
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest

from app.services import marketing_contract_pause_shared as shared
from app.services.marketing_contract_pause_gate import ContractPauseBlocked, PauseEvidence

NOW = datetime(2026, 12, 15, 18, tzinfo=timezone.utc)
EVIDENCE = PauseEvidence(9, "a"*64, "b"*64, frozenset({"42"}))


def test_scope_and_flag(monkeypatch):
    monkeypatch.delenv(shared.MODE_ENV, raising=False)
    assert shared.marketing_pause_settings(date(2026,12,15)) is None
    monkeypatch.setenv(shared.MODE_ENV, "ENFORCE")
    monkeypatch.setenv("CONTRACT_PAUSE_HISTORY_START", "2025-01-01")
    assert shared.marketing_pause_settings(date(2026,12,15)).mode == "ENFORCE"
    assert shared.reactivation_scope(name="WINBACK_DIC", purpose=None)
    assert shared.reactivation_scope(name="CUSTOM", purpose="REACTIVATION")
    assert shared.reactivation_scope(name="CUSTOM", purpose=None, source="EXPIRED_MEMBERS")
    assert not shared.reactivation_scope(name="CONVERSION_PASES_AUTO_X", purpose="REACTIVATION")
    assert not shared.reactivation_scope(name="RECUPERACION CHURN - X", purpose="REACTIVATION")
    assert not shared.reactivation_scope(name="ENCUESTA", purpose="ACTIVE_MEMBERS")


def test_phone_with_any_paused_identity_is_excluded():
    rows = [("42","111","A"),("43","111","A"),("44","222","A"),(None,"333","B")]
    kept, counts = shared.filter_rows(rows,evidence=EVIDENCE,member_id=lambda r:r[0],
        phone=lambda r:r[1],branch=lambda r:r[2])
    assert kept == (rows[2],)
    assert counts == [
        {"branch":"A","reason":"CONTRACT_PAUSED_REPORTED","count":1},
        {"branch":"B","reason":"CONTRACT_PAUSE_IDENTITY_UNKNOWN","count":1},
    ]
    assert shared.filter_rows(rows,evidence=None,member_id=lambda r:r[0],
        phone=lambda r:r[1],branch=lambda r:r[2]) == (tuple(rows), [])


def _claim(monkeypatch, *, name="WINBACK_DIC", member="44", evidence_ids=("44",),
           purpose="REACTIVATION", report=EVIDENCE, phones=("6861000001",)):
    campaign=NS(id=1,name=name,purpose=purpose,source="EXCEL_IMPORT",audience_definition_json={})
    child=NS(template_name="synthetic")
    rows=[NS(phone_mx10="6861000001",member_id=member,
             evidence_rows=[NS(member_id=x) for x in evidence_ids])]
    session=Mock()
    session.query.return_value.filter.return_value.all.return_value=rows
    monkeypatch.setattr(shared,"current_marketing_pause",lambda **kw:report)
    shared.verify_protected_child(campaign=campaign,child=child,phones=phones,
                                  session=session,now=NOW)
    return session


@pytest.mark.parametrize("name,purpose", [
    ("WINBACK_DIC","REACTIVATION"),
    ("COBRANZA RECURRENTE RECHAZADOS - 2026-12-15","ACTIVE_MEMBERS"),
    ("PREVENCION DESERCION - 2026-12-15","ACTIVE_MEMBERS"),
])
def test_child_paused_recipient_is_blocked(monkeypatch,name,purpose):
    with pytest.raises(ContractPauseBlocked,match="AUDIENCE_CHANGED"):
        _claim(monkeypatch,name=name,purpose=purpose,member="42",evidence_ids=("42",))


def test_exact_child_and_source_identity_required(monkeypatch):
    _claim(monkeypatch)
    with pytest.raises(ContractPauseBlocked,match="IDENTITY_MISMATCH"):
        _claim(monkeypatch,evidence_ids=("44","42"))
    with pytest.raises(ContractPauseBlocked,match="IDENTITY_MISMATCH"):
        _claim(monkeypatch,phones=("6861000002",))
    with pytest.raises(ContractPauseBlocked,match="IDENTITY_MISMATCH"):
        _claim(monkeypatch,member=None,evidence_ids=(None,))


@pytest.mark.parametrize("name,purpose,previous_day", [
    ("REACTIVACION DOMIS","REACTIVATION",True),
    ("COBRANZA RECURRENTE RECHAZADOS - 2026-12-15","ACTIVE_MEMBERS",False),
    ("PREVENCION DESERCION - 2026-12-15","REACTIVATION",False),
])
def test_only_manual_reactivation_accepts_previous_day(monkeypatch,name,purpose,previous_day):
    monkeypatch.setenv(shared.MODE_ENV,"ENFORCE")
    monkeypatch.setenv("CONTRACT_PAUSE_HISTORY_START","2025-01-01")
    monkeypatch.setenv("WAREHOUSE_AUTOMATION_USER_ID","47")
    calls=[]
    monkeypatch.setattr(shared,"load_pause_evidence",lambda **kw:calls.append(kw) or EVIDENCE)
    row=NS(phone_mx10="6861000001",member_id="44",evidence_rows=[NS(member_id="44")])
    session=Mock()
    session.query.return_value.filter.return_value.all.return_value=[row]
    shared.verify_protected_child(
        campaign=NS(id=1,name=name,purpose=purpose,source="EXCEL_IMPORT",audience_definition_json={}),
        child=NS(template_name="synthetic"),phones=("6861000001",),session=session,now=NOW)
    assert calls[0]["allow_previous_day"] is previous_day
    assert calls[0]["max_age_minutes"] == (None if previous_day else 120)


def test_unrelated_and_off_do_not_query(monkeypatch):
    assert not _claim(monkeypatch,name="ENCUESTA",purpose="ACTIVE_MEMBERS",
                      member="42",evidence_ids=("42",)).query.called
    assert not _claim(monkeypatch,report=None,member="42",evidence_ids=("42",)).query.called


def test_refresh_reuses_authenticated_page(monkeypatch):
    from app.warehouse.services import contratos_pausados_extractor as extractor
    from app.warehouse.services import contratos_pausados_storage as storage
    monkeypatch.setenv(shared.MODE_ENV,"ENFORCE")
    monkeypatch.setenv("CONTRACT_PAUSE_HISTORY_START","2025-01-01")
    monkeypatch.setenv("WAREHOUSE_AUTOMATION_USER_ID","47")
    # Use the actual date in the same timezone as the service.
    day = datetime.now(timezone.utc).astimezone(shared.TZ).date()
    session, page, capture = Mock(), Mock(), Mock()
    fetch = Mock(return_value=capture)
    persist = Mock(return_value={"capture_id":9})
    monkeypatch.setattr(extractor,"fetch_contract_pauses",fetch)
    monkeypatch.setattr(storage,"persist_contract_pause_capture",persist)
    monkeypatch.setattr(shared,"current_marketing_pause",lambda **kw:EVIDENCE)
    nested = Mock(side_effect=AssertionError("must not open another Playwright session"))
    monkeypatch.setattr(shared,"refresh_pause_evidence",nested)
    assert shared.refresh_marketing_pause(day=day,session=session,page=page,
        reportes_url="https://example.invalid/Modulo/Reporte") is EVIDENCE
    fetch.assert_called_once_with(page=page,reportes_url="https://example.invalid/Modulo/Reporte",
        date_from=date(2025,1,1),date_to=day)
    persist.assert_called_once_with(capture,actor_id=47)
    nested.assert_not_called()


def test_missing_capture_does_not_fall_back(monkeypatch):
    monkeypatch.setenv(shared.MODE_ENV,"ENFORCE")
    monkeypatch.setenv("CONTRACT_PAUSE_HISTORY_START","2025-01-01")
    monkeypatch.setenv("WAREHOUSE_AUTOMATION_USER_ID","47")
    def missing(**kw):
        raise ContractPauseBlocked("CONTRACT_PAUSE_CAPTURE_MISSING")
    monkeypatch.setattr(shared,"load_pause_evidence",missing)
    with pytest.raises(ContractPauseBlocked,match="CAPTURE_MISSING"):
        shared.current_marketing_pause(session=Mock(),now=NOW)
