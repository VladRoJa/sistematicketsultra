from datetime import date
from decimal import Decimal as D

from app.warehouse.services.track_income_forecast_evaluation_service import summarize_monthly_emissions


def branch(f, old, linear, corrected):
    return {"candidate": {"projected_close": f},
            "legacy_sensitized_reference": {"projected_close": old},
            "linear_excel_reference": linear,
            "corrected_reference": {"projected_close": corrected}}


def test_paired_metrics_coverage_and_national_same_roster():
    report = summarize_monthly_emissions(
        close_amounts={"A": D(100), "B": D(200)}, close_roster={"A", "B"},
        emissions=[
            {"track_date": date(2026, 12, 11), "local_hour": 9, "roster": {"A", "B"},
             "branches": {"A": branch("110","120","130","115"), "B": branch("190","220","230","200")}},
            {"track_date": date(2026, 12, 11), "local_hour": 12, "roster": {"A", "B"},
             "branches": {"A": branch("105","120","130","115"), "B": branch(None,"220","230","200")}},
            {"track_date": date(2026, 12, 15), "local_hour": 9, "roster": {"A", "B"}, "branches": None},
        ],
    )
    assert report["status"] == "evaluated"
    assert report["coverage"]["expected_branch_cases"] == 6
    assert report["coverage"]["forecast_3m_available"] == 3
    assert report["coverage"]["legacy_reference_available"] == 4
    assert report["coverage"]["missing_or_invalid_emissions"] == 1
    assert report["paired_by_cut_and_hour"]["all"]["forecast_3m"]["cases"] == 3
    assert report["paired_by_cut_and_hour"]["hour_09"]["forecast_3m"]["bias_pct"] == 0
    assert report["national_complete_cuts"] == 1
    assert report["national_complete"]["forecast_3m"]["wape_pct"] == 0
    assert report["national_complete"]["legacy_reference"]["wape_pct"] == 13.3333


def test_roster_mismatch_not_scored():
    report = summarize_monthly_emissions(close_amounts={"A": D(100)}, close_roster={"A"},
        emissions=[{"track_date": date(2026,12,11), "local_hour":9, "roster":{"A","B"},
                    "branches":{"A":branch("100","100","100","100")}}])
    assert report["status"] == "insufficient_evidence"
    assert report["national_complete_cuts"] == 0
    assert report["coverage"]["missing_or_invalid_emissions"] == 1


def test_december_metrics_preserve_3m_comparator():
    entry=branch("120","130","140","150")
    entry["december_projection"]={"projected_close":"105"}
    report=summarize_monthly_emissions(close_amounts={"A":D(100)},close_roster={"A"},
        emissions=[{"track_date":date(2026,12,11),"local_hour":9,"roster":{"A"},
                    "branches":{"A":entry}}],include_december=True)
    assert report["national_complete"]["forecast_december"]["wape_pct"]==5
    assert report["national_complete"]["forecast_3m"]["wape_pct"]==20
