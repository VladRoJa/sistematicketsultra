from calendar import monthrange
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.warehouse.services import track_income_forecast_shadow_service as s
from app.warehouse.services.track_income_forecast_policy import preceding_months


CAPTURED = datetime(2026, 12, 11, 20, tzinfo=timezone.utc)
CUT = date(2026, 12, 11)


def snap(sid, day, *, rejected=0, later=False):
    return SimpleNamespace(
        id=sid, business_date=day, snapshot_kind="daily",
        row_count_valid=20, row_count_rejected=rejected,
        captured_at=CAPTURED + timedelta(days=1) if later else CAPTURED - timedelta(hours=1),
        created_at=CAPTURED - timedelta(minutes=30),
        is_canonical=True, report_type_key="venta_total",
    )


def test_provider_current_exact_id_no_missing_zero():
    older=snap(1,date(2026,12,9))
    selected=snap(2,date(2026,12,10))
    source=({1:older,2:selected},{},{(1,"A"):D("50"),(2,"A"):D("0")})
    observed,evidence=s._provider_observed(source,{"snapshot_id":2},"A",CAPTURED)
    assert observed.amount==D("0")
    assert observed.business_date==date(2026,12,10)
    assert evidence["snapshot_id"]==2
    missing,_=s._provider_observed(source,{"snapshot_id":2},"B",CAPTURED)
    assert missing is None


def test_future_or_rejected_provider_snapshot_not_verified():
    for snapshot in (snap(2,CUT,later=True),snap(2,CUT,rejected=1)):
        observed,_=s._provider_observed(({2:snapshot},{},{(2,"A"):D("10")}),
                                      {"snapshot_id":2},"A",CAPTURED)
        assert observed is None


def test_provider_history_requires_exact_dates_and_start_evidence():
    month=date(2026,11,1)
    snapshots={month.replace(day=d):snap(d,month.replace(day=d)) for d in range(1,31)}
    amounts={(d,"A"):D(d*10) for d in range(1,31)}
    entry=s._provider_history(({},snapshots,amounts),"A",month,10,CAPTURED)
    assert entry[0].amount==D("100")
    assert entry[0].close==D("300")
    assert len(entry[1]["coverage_snapshot_ids"])==30
    # Missing global report on an unrelated day does not invalidate cumulative evidence.
    del snapshots[month.replace(day=4)]
    assert s._provider_history(({},snapshots,amounts),"A",month,10,CAPTURED) is not None
    del amounts[(10,"A")]
    assert s._provider_history(({},snapshots,amounts),"A",month,10,CAPTURED) is None
    amounts[(10,"A")]=D("100")
    del amounts[(1,"A")]
    assert s._provider_history(({},snapshots,amounts),"A",month,10,CAPTURED) is None


def test_linear_reference_uses_source_dates():
    row={"ingreso_real_base_mtd":D("110"),"ingreso_real_agregadora_mtd":D("20"),
         "source_business_date_ingresos":"2026-12-11","source_business_date_agregadoras":"2026-12-10"}
    assert s._linear_excel(row,CUT)==D("372")


@pytest.mark.parametrize("missing_totalpass_day", [False, True])
@pytest.mark.parametrize("december", [False, True])
@pytest.mark.parametrize("provider_day", [10, 8, 1])
def test_capture_three_source_candidate_and_persisted_comparators(monkeypatch, missing_totalpass_day, december, provider_day):
    monkeypatch.setattr(s, "_now_utc", lambda: CAPTURED)
    current_base=snap(100,CUT)
    provider_date = CUT.replace(day=provider_day)
    rows=[dict(sucursal_canon="A",track_date=CUT.isoformat(),
          ingreso_real_base_mtd=D("110"),ingreso_real_agregadora_mtd=D(3*provider_day),
          ingreso_real_total_mtd=D(110+3*provider_day),source_business_date_ingresos=CUT.isoformat(),
          source_business_date_agregadoras=provider_date.isoformat(),source_snapshot_id_ingresos=100,
          forecast_provider_lineage={"wellhub":{"snapshot_id":200,"amount":D(2*provider_day)},
                                     "totalpass":{"snapshot_id":300,"amount":D(provider_day)}})]
    months=preceding_months(CUT)
    base_history={}
    closes={}
    provider_data={}
    for month in months:
        n=monthrange(month.year,month.month)[1]
        daily={month.replace(day=d):D("10") for d in range(1,n+1)}
        base_history[("A",month)]=(daily,{"snapshot_id":1000+month.month},9000+month.month)
        closes[("A",month)]=(SimpleNamespace(id=9000+month.month),
            SimpleNamespace(source_business_date_agregadoras=month.replace(day=n),ingreso_real_agregadora_mtd=D(3*n)))
    for provider, sid, rate in (("wellhub",200,2),("totalpass",300,1)):
        current={sid:snap(sid,provider_date)}
        historical={}
        amounts={(sid,"A"):D(rate*provider_day)}
        for month in months:
            for d in range(1,monthrange(month.year,month.month)[1]+1):
                x=sid*10000+month.month*100+d
                day=month.replace(day=d)
                historical[day]=snap(x,day)
                amounts[(x,"A")]=D(rate*d)
        if missing_totalpass_day and provider == "totalpass":
            day = date(2026, 11, 4)
            del amounts[(historical[day].id, "A")]
        provider_data[provider]=(current,historical,amounts)
    session=MagicMock()
    session.get.return_value=None
    monkeypatch.setattr(s,"db",SimpleNamespace(session=session))
    monkeypatch.setattr(s,"VentaTotalSnapshotORM",SimpleNamespace(
        id=MagicMock(),query=MagicMock()))
    s.VentaTotalSnapshotORM.query.filter.return_value.all.return_value=[current_base]
    monkeypatch.setattr(s,"_load_operational_closes",lambda *_:closes)
    monkeypatch.setattr(s,"_load_base_history",lambda *_:base_history)
    monkeypatch.setattr(s,"_load_providers",lambda *_:provider_data)
    monkeypatch.setattr(s,"_load_historical_series_bulk",lambda **_:{"A":[]})
    monkeypatch.setattr(s,"load_first_store_income_dates_bulk",lambda _:{"A":date(2026,1,1)})
    monkeypatch.setattr(s,"build_branch_income_projection_summary",
                        lambda **kwargs:{"projected_close":"444","status":"available"})
    monkeypatch.setattr(s,"_load_december_profile",lambda *_:{"ratios":{"11":D("0.5")}, "cohort":["A"]})
    policy = s.DECEMBER_POLICY_VERSION if december else s.OFFICIAL_POLICY_VERSION
    result=s.capture_income_forecast_emission(version_id=99,track_date=CUT,
        generation_mode="manual_preview",rows=rows,
        roster={"sealed":True,"expected_branch_count":1,"roster_sha256":"a"*64}, official=True, policy_version=policy)
    assert result["status"]=="captured"
    record=session.add.call_args.args[0]
    branch=record.payload["branches"][0]
    assert branch["split_verified"]
    # Sept, Oct, Nov have 30,31,30 days. Median provider closure
    # remains 30 daily units irrespective of the provider cutoff.
    components = branch["candidate"]["components"]
    assert D(branch["candidate"]["projected_close"]) == (D("391") if missing_totalpass_day else D("390"))
    assert components["ultra"]["method"] == components["wellhub"]["method"] == "remaining_median_3m"
    assert components["totalpass"]["method"] == ("linear_mtd_pace" if missing_totalpass_day else "remaining_median_3m")
    assert record.policy_version == policy
    assert record.payload["policy_version"] == policy
    assert record.payload["provider_freshness_policy"] == s.PROVIDER_FRESHNESS_POLICY
    assert branch["candidate"]["provider_max_lag_days"] == 11-provider_day
    assert components["wellhub"]["business_date"] == provider_date.isoformat()
    if december:
        projection = branch["december_projection"]
        assert D(projection["projected_close"]) == (D("311") if missing_totalpass_day else D("310"))
        assert projection["provider_max_lag_days"] == 11-provider_day
        assert projection["components"]["ultra"]["method"] == "december_national_pace"
        assert projection["components"]["wellhub"] == components["wellhub"]
        assert projection["components"]["totalpass"] == components["totalpass"]
    else:
        assert "december_projection" not in branch
    assert record.payload["financial_close_verified"] is False
    assert record.payload["reference_kind"]=="calculated_at_mart_build_not_archived_publication"
    assert s._json_payload(record.payload)[1]==record.payload_sha256
    assert branch["legacy_sensitized_reference"]["projected_close"]=="444"
    assert D(branch["linear_excel_reference"])==D("403")


def test_capture_refuses_duplicate_or_inconsistent_roster(monkeypatch):
    session=MagicMock()
    session.get.return_value=object()
    monkeypatch.setattr(s,"db",SimpleNamespace(session=session))
    with pytest.raises(ValueError,match="already captured"):
        s.capture_income_forecast_emission(version_id=99,track_date=CUT,
            generation_mode="manual_preview",rows=[{"sucursal_canon":"A"}],
            roster={"sealed":True,"expected_branch_count":1})
    session.add.assert_not_called()


def test_december_profile_common_complete_cohort_and_digest():
    daily = {}
    for month in s._december_months(CUT):
        for canon in ("A","B"):
            daily[canon,month] = {d:D("10") for d in s._days(month)}
    # B joined during the first comparison year; exclude it from both years.
    del daily["B",date(2024,9,1)]
    profile = s._build_december_profile(CUT,("A","B"),daily)
    assert profile["cohort"] == ["A"]
    assert profile["ratios"]["11"] == D(11)/D(31)
    payload,digest=s._json_payload(profile)
    assert s._json_payload(payload)[1]==digest
    assert s._build_december_profile(CUT,("A","B","C"),daily)["ratios"] == {}
