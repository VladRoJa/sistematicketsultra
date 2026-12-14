from datetime import date
from decimal import Decimal
from unittest.mock import patch

from app.warehouse.services import track_forecast_service as service


def test_income_projection_is_available_only_with_qualified_history():
    curve = {
        "historical_months": 4,
        "historical_mtd_total": 400000.0,
        "historical_progress_pct": 0.5,
        "confidence": "alta",
    }

    with patch.object(
        service,
        "_build_historical_curve",
        return_value=curve,
    ), patch.object(
        service,
        "_resolve_branch_projection_quality_issue",
        return_value=None,
    ):
        result = service.build_branch_income_projection_summary(
            sucursal_canon="PAPALOTE_TJ",
            target_month=date(2026, 8, 1),
            cutoff_day=17,
            current_income_mtd=Decimal("125000"),
    )

    assert result["status"] == "available"
    assert Decimal(result["projected_close"]) == Decimal("250000")
    assert result["historical_progress_pct_at_cutoff"] == "50.0"


def test_income_projection_reports_insufficient_history_without_fallback():
    curve = {
        "historical_months": 2,
        "historical_mtd_total": 100000.0,
        "historical_progress_pct": 0.4,
        "confidence": "media",
    }
    quality_issue = {
        "code": "insufficient_branch_history",
        "message": "Histórico insuficiente.",
    }

    with patch.object(
        service,
        "_build_historical_curve",
        return_value=curve,
    ), patch.object(
        service,
        "_resolve_branch_projection_quality_issue",
        return_value=quality_issue,
    ):
        result = service.build_branch_income_projection_summary(
            sucursal_canon="PAPALOTE_TJ",
            target_month=date(2026, 8, 1),
            cutoff_day=17,
            current_income_mtd=Decimal("40000"),
        )

    assert result["status"] == "insufficient_history"
    assert result["projected_close"] is None
    assert result["quality_issue"] == quality_issue

def test_income_projection_uses_linear_pace_before_12_operating_months():
    with patch.object(
        service,
        "_build_historical_curve",
    ) as historical_curve:
        result = service.build_branch_income_projection_summary(
            sucursal_canon="METEPEC",
            target_month=date(2026, 9, 1),
            cutoff_day=6,
            current_income_mtd=Decimal("191790.12"),
            first_store_income_date=date(2026, 1, 21),
        )

    historical_curve.assert_not_called()

    assert result["status"] == "available"
    assert result["method"] == "linear_mtd_pace"
    assert result["projection_label"] == "Proyección lineal"
    assert Decimal(result["projected_close"]) == Decimal("958950.60")
    assert result["quality_issue"] is None

def test_income_projection_uses_historical_pace_after_12_operating_months():
    curve = {
        "historical_months": 1,
        "historical_mtd_total": 100000.0,
        "historical_progress_pct": 0.5,
        "confidence": "baja",
    }

    with patch.object(
        service,
        "_build_historical_curve",
        return_value=curve,
    ):
        result = service.build_branch_income_projection_summary(
            sucursal_canon="PAPALOTE_TJ",
            target_month=date(2026, 9, 1),
            cutoff_day=6,
            current_income_mtd=Decimal("125000"),
            first_store_income_date=date(2025, 8, 1),
        )

    assert result["status"] == "available"
    assert result["method"] == "existing_stable_historical_pace"
    assert result["projection_label"] == "Proyección histórica"
    assert Decimal(result["projected_close"]) == Decimal("250000")

def test_income_projection_without_operating_date_keeps_legacy_history_gate():
    curve = {
        "historical_months": 1,
        "historical_mtd_total": 100000.0,
        "historical_progress_pct": 0.5,
        "confidence": "baja",
    }

    with patch.object(
        service,
        "_build_historical_curve",
        return_value=curve,
    ):
        result = service.build_branch_income_projection_summary(
            sucursal_canon="BRANCH_TEST",
            target_month=date(2026, 9, 1),
            cutoff_day=6,
            current_income_mtd=Decimal("125000"),
        )

    assert result["status"] == "insufficient_history"
    assert result["projected_close"] is None


def _source_aligned_mart(**overrides):
    from types import SimpleNamespace
    values = dict(
        sucursal_canon="INDEPENDENCIA",
        track_date=date(2026, 12, 11),
        ingreso_real_base_mtd=Decimal("345966"),
        ingreso_real_agregadora_mtd=Decimal("10219.73"),
        source_business_date_ingresos=date(2026, 12, 11),
        source_business_date_agregadoras=date(2026, 12, 10),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _source_aligned_summary(mart, total=Decimal("356185.73"), first_date=date(2024, 1, 1)):
    return service.build_branch_income_projection_summary(
        sucursal_canon="INDEPENDENCIA", target_month=date(2026, 12, 1),
        cutoff_day=11, current_income_mtd=total,
        first_store_income_date=first_date, mart_row=mart,
    )


def test_source_aligned_curve_uses_base_and_aggregators_own_day():
    curve = dict(historical_months=3, historical_mtd_total=600000,
                 historical_progress_pct=0.4, confidence="alta")
    with patch.object(service, "_build_historical_curve", return_value=curve) as get_curve:
        result = _source_aligned_summary(_source_aligned_mart())
    assert result["method"] == "source_aligned_income"
    assert result["status"] == "available"
    assert Decimal(result["projected_close"]) == Decimal("896596.16")
    assert result["components"]["ultra"]["method"] == "historical_base_pace"
    assert result["components"]["aggregators"]["source_business_date"] == "2026-12-10"
    assert get_curve.call_args.kwargs["cutoff_day"] == 11


def test_source_aligned_insufficient_history_explicit_linear():
    curve = dict(historical_months=0, historical_mtd_total=0,
                 historical_progress_pct=None, confidence="sin_historia")
    with patch.object(service, "_build_historical_curve", return_value=curve):
        result = _source_aligned_summary(_source_aligned_mart())
    assert result["status"] == "available"
    assert result["components"]["ultra"]["reason"] == "insufficient_verified_history"
    expected = (Decimal("345966") * 31 / 11 + Decimal("10219.73") * 31 / 10)
    assert Decimal(result["projected_close"]) == expected.quantize(Decimal(".01"))


def test_source_aligned_disagreement_is_not_projected():
    with patch.object(service, "_build_historical_curve") as get_curve:
        result = _source_aligned_summary(_source_aligned_mart(), Decimal("999"))
    assert result["projected_close"] is None
    assert result["quality_issue"]["code"] == "unverified_income_components"
    get_curve.assert_not_called()


def test_source_aligned_stale_aggregators_do_not_publish_full_total():
    with patch.object(service, "_build_historical_curve", return_value={
        "historical_months": 3, "historical_mtd_total": 600000,
        "historical_progress_pct": 0.4, "confidence": "alta",
    }):
        result = _source_aligned_summary(_source_aligned_mart(
            source_business_date_agregadoras=date(2026, 12, 8),
        ))
    assert result["projected_close"] is None
    assert result["covered_subtotal"] == "864915.00"
    assert result["quality_issue"]["code"] == "incomplete_income_sources"


def test_versioned_projection_uses_captured_corrected_amount_not_candidate():
    from types import SimpleNamespace
    from app.warehouse.services.track_income_forecast_shadow_service import _json_payload
    mart = _source_aligned_mart(track_daily_version_id=5793, source_snapshot_id_ingresos=123)
    projection = {"method":"source_aligned_income", "status":"available",
                  "projected_close":"812345.67", "components": {}}
    payload, digest = _json_payload({
        "version_id":5793, "track_date":mart.track_date,
        "branches":[{
            "sucursal_canon":"INDEPENDENCIA", "base":mart.ingreso_real_base_mtd,
            "aggregators":mart.ingreso_real_agregadora_mtd, "total":Decimal("356185.73"),
            "base_date":mart.source_business_date_ingresos,
            "aggregators_date":mart.source_business_date_agregadoras,
            "base_snapshot_id":123, "corrected_reference":projection,
            "candidate":{"projected_close":"999999.99"},
        }],
    })
    record = SimpleNamespace(track_date=mart.track_date, payload=payload, payload_sha256=digest)
    with patch.object(service, "has_app_context", return_value=True), \
         patch.object(service, "_get_recorded_income_emission", return_value=record), \
         patch.object(service, "_build_historical_curve") as curve:
        result = _source_aligned_summary(mart)
        assert result["calculation_basis"] == "recorded_version"
        assert result["projected_close"] == "812345.67"
        assert result["track_daily_version_id"] == 5793
        curve.assert_not_called()
        mart.track_daily_version_id = 5794
        with patch.object(service, "_get_recorded_income_emission",
                          side_effect=lambda version_id: record if version_id == 5793 else None), \
             patch.object(service, "_get_income_forecast_origin", return_value=5793):
            copied = _source_aligned_summary(mart)
            assert copied["projected_close"] == "812345.67"
            assert copied["calculation_basis"] == "recorded_target_copy"
            assert copied["track_daily_version_id"] == 5794
            assert copied["income_forecast_origin_version_id"] == 5793
            curve.assert_not_called()
        mart.track_daily_version_id = 5793
        mart.source_snapshot_id_ingresos = 124
        result = _source_aligned_summary(mart)
        assert result["projected_close"] is None
        assert result["calculation_basis"] == "recorded_version_mismatch"
        curve.assert_not_called()


def test_breakdowns_sum_only_complete_published_branch_forecasts():
    forecasts = {
        "A":{"projected_close":"100.01"},
        "B":{"projected_close":"200.02"},
        "C":{"projected_close":None},
    }
    drivers = {"items":[{"sucursal_canon":key, "projected_close":999} for key in forecasts]}
    cohorts = {"items":[{"branches":["A","B"], "projected_close":999},
                        {"branches":["A","B","C"], "projected_close":999}]}
    service._apply_income_forecasts_to_breakdowns(drivers, cohorts, forecasts)
    assert [r["projected_close"] for r in drivers["items"]] == [100.01, 200.02, None]
    assert cohorts["items"][0]["projected_close"] == 300.03
    assert cohorts["items"][1]["projected_close"] is None
    assert cohorts["items"][1]["projected_close_experimental"] is None


def test_official_3m_reads_frozen_candidate_and_never_legacy_on_missing_evidence():
    from types import SimpleNamespace
    from app.warehouse.services.track_income_forecast_shadow_service import _json_payload
    from app.warehouse.services.track_income_forecast_policy import OFFICIAL_POLICY_VERSION
    mart = _source_aligned_mart(track_daily_version_id=5793, source_snapshot_id_ingresos=123,
                                source_business_date_agregadoras=date(2026,12,8))
    candidate = {"status":"available", "projected_close":"825000.01", "covered_subtotal":"825000.01",
                 "provider_max_lag_days":3,
                 "components":{"ultra":{"method":"remaining_median_3m","actual":"345966","amount":"790000.01",
                                        "business_date":"2026-12-11","remaining":"444034.01"},
                               "aggregators":{"method":"linear_mtd_pace","actual":"10219.73","amount":"35000",
                                              "business_date":"2026-12-08","remaining":"24780.27"}}}
    payload, digest = _json_payload({"policy_version":OFFICIAL_POLICY_VERSION,
        "version_id":5793,"track_date":mart.track_date,
        "branches":[{"sucursal_canon":"INDEPENDENCIA","base":mart.ingreso_real_base_mtd,
        "aggregators":mart.ingreso_real_agregadora_mtd,"total":Decimal("356185.73"),
        "base_date":mart.source_business_date_ingresos,"aggregators_date":mart.source_business_date_agregadoras,
        "base_snapshot_id":123,"candidate":candidate,
        "corrected_reference":{"method":"source_aligned_income","projected_close":"999999"}}]})
    record=SimpleNamespace(track_date=mart.track_date,payload=payload,payload_sha256=digest,
                           policy_version=OFFICIAL_POLICY_VERSION)
    with patch.object(service,"has_app_context",return_value=True), \
         patch.object(service,"_version_income_policy",return_value=OFFICIAL_POLICY_VERSION), \
         patch.object(service,"_get_recorded_income_emission",return_value=record), \
         patch.object(service,"_build_historical_curve") as curve:
        result=_source_aligned_summary(mart)
        assert result["projected_close"]=="825000.01"
        assert result["forecast_policy"]==OFFICIAL_POLICY_VERSION
        assert result["provider_max_lag_days"]==3
        assert result["components"]["aggregators"]["source_business_date"]=="2026-12-08"
        assert result["components"]["ultra"]["actual_mtd"]=="345966"
        assert result["components"]["ultra"]["source_business_date"]=="2026-12-11"
        with patch.object(service,"_get_recorded_income_emission",return_value=None), \
             patch.object(service,"_get_income_forecast_origin",return_value=5793):
            missing=_source_aligned_summary(mart)
            assert missing["projected_close"] is None
            assert missing["calculation_basis"]=="missing_version_evidence"
        mart.track_daily_version_id=5794
        with patch.object(service,"_get_recorded_income_emission",side_effect=lambda v:record if v==5793 else None), \
             patch.object(service,"_get_income_forecast_origin",return_value=5793):
            copied=_source_aligned_summary(mart)
            assert copied["projected_close"]=="825000.01"
            assert copied["calculation_basis"]=="recorded_target_copy"
        curve.assert_not_called()


def test_december_reader_selects_only_frozen_december_projection():
    from types import SimpleNamespace
    from app.warehouse.services.track_income_forecast_shadow_service import _json_payload
    from app.warehouse.services.track_income_forecast_policy import DECEMBER_POLICY_VERSION, OFFICIAL_POLICY_VERSION
    mart=_source_aligned_mart(track_daily_version_id=5793,source_snapshot_id_ingresos=123)
    def projection(total,method):
        return {"status":"available","projected_close":total,"covered_subtotal":total,
                "components":{"ultra":{"method":method},"aggregators":{"method":"linear_mtd_pace"}}}
    payload,digest=_json_payload({"policy_version":DECEMBER_POLICY_VERSION,"version_id":5793,
        "track_date":mart.track_date,"branches":[{"sucursal_canon":"INDEPENDENCIA",
        "base":mart.ingreso_real_base_mtd,"aggregators":mart.ingreso_real_agregadora_mtd,
        "total":Decimal("356185.73"),"base_date":mart.source_business_date_ingresos,
        "aggregators_date":mart.source_business_date_agregadoras,"base_snapshot_id":123,
        "candidate":projection("900000","remaining_median_3m"),
        "december_projection":projection("800000","december_national_pace")}]})
    record=SimpleNamespace(track_date=mart.track_date,payload=payload,payload_sha256=digest,
                           policy_version=DECEMBER_POLICY_VERSION)
    with patch.object(service,"has_app_context",return_value=True), \
         patch.object(service,"_version_income_policy",return_value=DECEMBER_POLICY_VERSION), \
         patch.object(service,"_get_recorded_income_emission",return_value=record):
        result=_source_aligned_summary(mart)
        assert result["forecast_policy"]==DECEMBER_POLICY_VERSION
        assert result["projected_close"]=="800000"
        with patch.object(service,"_version_income_policy",return_value=OFFICIAL_POLICY_VERSION):
            assert _source_aligned_summary(mart)["projected_close"] is None
