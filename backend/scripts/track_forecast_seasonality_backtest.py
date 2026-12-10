"""Read-only seasonality backtest. Run: python -m scripts.track_forecast_seasonality_backtest."""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal
import json
from zoneinfo import ZoneInfo
from datetime import datetime

from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.warehouse.services.track_forecast_service import (
    load_first_store_income_dates_bulk,
    resolve_branch_income_projection_mode,
)


def evaluate(daily, first_store_dates, legacy_branches, new_branches, cutoffs=(10, 15, 20)):
    """Use only earlier years of the same month as the seasonal reference."""
    cases = []
    skipped = defaultdict(int)
    for (month, branch), days in sorted(daily.items()):
        if branch not in new_branches:
            continue
        first = first_store_dates.get(branch)
        if first is None or month <= first.replace(day=1):
            skipped["missing_opening_or_opening_month"] += 1
            continue
        actual = sum(days.values(), Decimal(0))
        if actual <= 0:
            skipped["nonpositive_close"] += 1
            continue
        for cutoff in cutoffs:
            if resolve_branch_income_projection_mode(
                first_store_income_date=first, cutoff_date=month.replace(day=cutoff),
            ) != "linear_mtd_pace":
                continue
            shares = []
            for year in range(month.year - 3, month.year):
                comparable = month.replace(year=year)
                reference = [daily.get((comparable, canon), {}) for canon in legacy_branches]
                if len(reference) != 21 or any(sum(points.values()) <= 0 for points in reference):
                    continue
                closed = sum(sum(points.values()) for points in reference)
                mtd = sum(sum(value for day, value in points.items() if day <= cutoff)
                          for points in reference)
                if 0 < mtd < closed:
                    shares.append(mtd / closed)
            if not shares:
                skipped["no_comparable_legacy_history"] += 1
                continue
            real = sum((value for day, value in days.items() if day <= cutoff), Decimal(0))
            if real <= 0:
                skipped["nonpositive_mtd"] += 1
                continue
            linear = real * monthrange(month.year, month.month)[1] / cutoff
            seasonal = real / (sum(shares) / len(shares))
            cases.append({
                "month": month.isoformat(), "branch": branch, "cutoff": cutoff,
                "historical_years": len(shares), "actual_close_base": actual,
                "linear": linear, "seasonal": seasonal,
                "linear_abs_error": abs(linear - actual),
                "seasonal_abs_error": abs(seasonal - actual),
            })
    summary = []
    for cutoff in cutoffs:
        group = [case for case in cases if case["cutoff"] == cutoff]
        denominator = sum((case["actual_close_base"] for case in group), Decimal(0))
        summary.append({
            "cutoff": cutoff, "samples": len(group),
            "branches": len({case["branch"] for case in group}),
            "linear_wape_pct": (100 * sum(case["linear_abs_error"] for case in group) / denominator
                                if denominator else None),
            "seasonal_wape_pct": (100 * sum(case["seasonal_abs_error"] for case in group) / denominator
                                  if denominator else None),
            "seasonal_wins": sum(case["seasonal_abs_error"] < case["linear_abs_error"]
                                 for case in group),
        })
    return {"summary": summary, "skipped": dict(skipped), "cases": cases}


def main():
    app = create_app()
    with app.app_context():
        try:
            db.session.execute(text("SET TRANSACTION READ ONLY"))
            today = datetime.now(ZoneInfo("America/Tijuana")).date()
            branches = db.session.execute(text("""
                SELECT sucursal_canon, display_order
                FROM track_branch_catalog
                WHERE is_track_active = true
            """)).mappings().all()
            legacy = {r["sucursal_canon"] for r in branches if 1 <= r["display_order"] <= 21}
            new = {r["sucursal_canon"] for r in branches if r["display_order"] > 21}
            if len(legacy) != 21:
                raise RuntimeError("Expected exactly 21 active legacy branches")
            first = load_first_store_income_dates_bulk(new)
            rows = db.session.execute(text("""
                WITH ranked AS (
                    SELECT id, business_date,
                           row_number() OVER (
                               PARTITION BY business_date ORDER BY captured_at DESC, id DESC
                           ) AS rank
                    FROM venta_total_snapshots
                    WHERE report_type_key = 'venta_total'
                      AND snapshot_kind = 'daily'
                      AND is_canonical = true
                      AND business_date >= '2023-01-01'
                      AND business_date < :today
                      AND business_date = (
                          date_trunc('month', business_date)
                          + interval '1 month - 1 day'
                      )::date
                )
                SELECT a.business_month, a.sucursal_canon, a.day_of_month, sum(a.total) AS total
                FROM ranked s
                JOIN track_venta_total_daily_branch_agg a ON a.snapshot_id = s.id
                WHERE s.rank = 1
                  AND a.business_month = date_trunc('month', s.business_date)::date
                  AND a.sale_date BETWEEN a.business_month AND s.business_date
                GROUP BY 1, 2, 3
            """), {"today": today}).mappings().all()
            daily = defaultdict(dict)
            for row in rows:
                daily[(row["business_month"], row["sucursal_canon"])][row["day_of_month"]] = row["total"]
            result = evaluate(daily, first, legacy, new)
            result["basis"] = "Venta Total base, reconstructed MTD from final closed reports; no aggregadoras"
            result["limitations"] = [
                "Only available derived monthly closures; missing coverage reduces sample size.",
                "Historical first store sale is a proxy for operational age.",
                "Final report may contain corrections unknown at the historical cutoff.",
                "No production forecast methodology is changed.",
            ]
            print(json.dumps(result, default=str, ensure_ascii=False, indent=2))
        finally:
            db.session.rollback()


if __name__ == "__main__":
    main()
