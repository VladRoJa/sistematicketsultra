from datetime import date
from decimal import Decimal

from scripts.track_forecast_seasonality_backtest import evaluate


def test_backtest_uses_only_prior_years_and_excludes_opening_month():
    legacy = {f"GYM_{n}" for n in range(21)}
    daily = {}
    for branch in legacy:
        daily[(date(2024, 12, 1), branch)] = {1: Decimal(40), 31: Decimal(60)}
        # Same year is not a reference, even though available at backtest time.
        daily[(date(2025, 12, 1), branch)] = {1: Decimal(90), 31: Decimal(10)}
    daily[(date(2025, 11, 1), "NEW")] = {1: Decimal(10), 30: Decimal(90)}
    daily[(date(2025, 12, 1), "NEW")] = {1: Decimal(40), 31: Decimal(60)}
    result = evaluate(
        daily, {"NEW": date(2025, 11, 1)}, legacy, {"NEW"}, cutoffs=(10,),
    )
    assert len(result["cases"]) == 1
    case = result["cases"][0]
    assert case["historical_years"] == 1
    assert case["seasonal"] == Decimal(100)
    assert case["linear"] == Decimal(124)
    assert result["summary"][0]["seasonal_wape_pct"] == 0
    assert result["summary"][0]["linear_wape_pct"] == 24


def test_no_complete_reference_does_not_generate_forecast():
    legacy = {f"GYM_{n}" for n in range(21)}
    daily = {(date(2025, 12, 1), "NEW"): {1: Decimal(40), 31: Decimal(60)}}
    result = evaluate(daily, {"NEW": date(2025, 11, 1)}, legacy, {"NEW"}, cutoffs=(10,))
    assert result["cases"] == []
    assert result["summary"][0]["seasonal_wape_pct"] is None
