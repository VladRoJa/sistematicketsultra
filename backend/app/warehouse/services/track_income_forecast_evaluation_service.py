"""Monthly comparison of frozen 3M emissions to operational Track closes.

This is descriptive monitoring, not an automatic model selection or Finance approval.
All references were computed at capture; they are not archived legacy UI values.
"""
from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.extensions import db
from app.models.warehouse import (
    TrackDailyVersionORM, TrackDailyMartORM, TrackIncomeForecastEmissionORM,
    TrackVersionRosterSnapshotORM, TrackVersionRosterMemberORM,
)
from app.warehouse.services.track_income_forecast_policy import OFFICIAL_POLICIES, DECEMBER_POLICY_VERSION
from app.warehouse.services.track_income_forecast_shadow_service import _json_payload

CUT_DAYS = (5, 10, 11, 15, 20, 25)
MODELS = ("forecast_3m", "legacy_reference", "linear_reference", "corrected_reference")
ZONE = ZoneInfo("America/Tijuana")


def _decimal(value):
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (ArithmeticError, ValueError, TypeError):
        return None


def _metrics(pairs):
    if not pairs:
        return {"cases": 0, "wape_pct": None, "bias_pct": None, "mae": None, "rmse": None}
    actual = sum((abs(a) for a, _ in pairs), Decimal(0))
    errors = [f - a for a, f in pairs]
    n = Decimal(len(errors))
    def rounded(x):
        return float(round(x, 4))
    return {
        "cases": len(pairs),
        "wape_pct": rounded(100 * sum(map(abs, errors)) / actual) if actual else None,
        "bias_pct": rounded(100 * sum(errors) / actual) if actual else None,
        "mae": rounded(sum(map(abs, errors)) / n),
        "rmse": rounded((sum(e * e for e in errors) / n).sqrt()),
    }


def _amounts(branch):
    def amount(key):
        value = branch.get(key)
        return _decimal(value.get("projected_close")) if isinstance(value, dict) else None
    return {
        "forecast_3m": amount("candidate"),
        "legacy_reference": amount("legacy_sensitized_reference"),
        "linear_reference": _decimal(branch.get("linear_excel_reference")),
        "corrected_reference": amount("corrected_reference"),
    }


def summarize_monthly_emissions(*, close_amounts, close_roster, emissions, include_december=False):
    """Pure evaluator. Inputs have already passed identity, digest and time checks."""
    models = MODELS + (("forecast_december",) if include_december else ())
    groups = defaultdict(list)
    national = []
    coverage = defaultdict(int)
    for item in emissions:
        roster = set(item["roster"])
        entries = item["branches"]
        coverage["expected_branch_cases"] += len(roster)
        coverage["versions"] += 1
        if entries is None:
            coverage["missing_or_invalid_emissions"] += 1
            continue
        # Never score an unsealed/duplicated branch, or a mismatch with its captured roster.
        if set(entries) != roster:
            coverage["missing_or_invalid_emissions"] += 1
            continue
        hour = item["local_hour"]
        day = item["track_date"].day
        paired = {}
        for canon, branch in entries.items():
            a = close_amounts.get(canon)
            if a is None:
                continue
            coverage["cases_with_valid_actual"] += 1
            amounts = _amounts(branch)
            if include_december:
                projection = branch.get("december_projection")
                amounts["forecast_december"] = _decimal(projection.get("projected_close")) if isinstance(projection, dict) else None
            for model, f in amounts.items():
                if f is not None:
                    coverage[model + "_available"] += 1
            if any(f is None for f in amounts.values()):
                continue
            paired[canon] = (a, amounts)
            for group in ("all", f"day_{day:02d}", f"hour_{hour:02d}"):
                groups[group].append((a, amounts))
        # National evaluation requires exactly the same complete branch perimeter,
        # not a subtotal that can be compared to a larger month-end.
        if roster == close_roster == set(close_amounts) == set(paired) and paired:
            a = sum((v[0] for v in paired.values()), Decimal(0))
            sums = {model: sum((v[1][model] for v in paired.values()), Decimal(0)) for model in models}
            national.append((a, sums))
    def scores(rows):
        return {model: _metrics([(a, values[model]) for a, values in rows]) for model in models}
    return {
        "status": "evaluated" if groups["all"] else "insufficient_evidence",
        "coverage": {**{k: 0 for k in ("expected_branch_cases", "versions", "missing_or_invalid_emissions", "cases_with_valid_actual", *[m+"_available" for m in models])}, **dict(coverage)},
        "paired_by_cut_and_hour": {k: scores(v) for k, v in sorted(groups.items())},
        "national_complete": scores(national),
        "national_complete_cuts": len(national),
    }


def evaluate_monthly_income_forecast(*, close_version_id):
    """Read only. Re-evaluation identifies the exact canonical close revision."""
    close = db.session.get(TrackDailyVersionORM, close_version_id)
    if not close or close.status != "success" or not close.is_current or close.version_type != "cierre_canonico":
        return {"status": "pending_valid_close"}
    end = close.track_date
    if end.day != monthrange(end.year, end.month)[1]:
        return {"status": "not_month_end"}
    start = end.replace(day=1)
    close_at = close.income_forecast_published_at_utc or close.generated_at_utc
    if close_at is None:
        return {"status": "pending_valid_close"}
    versions = (TrackDailyVersionORM.query.filter(
        TrackDailyVersionORM.track_date >= start,
        TrackDailyVersionORM.track_date < end,
        TrackDailyVersionORM.income_forecast_policy_version.in_(OFFICIAL_POLICIES),
        TrackDailyVersionORM.income_forecast_origin_version_id.is_(None),
        TrackDailyVersionORM.version_type == "preview_operativo",
        TrackDailyVersionORM.status.in_(("success", "replaced")),
        TrackDailyVersionORM.income_forecast_published_at_utc.is_not(None),
        TrackDailyVersionORM.income_forecast_published_at_utc <= close_at,
    ).order_by(TrackDailyVersionORM.income_forecast_published_at_utc, TrackDailyVersionORM.id).all())
    # One latest emission per observed business date and local hour. Include every
    # observed hour for the prespecified cut days; do not select the best hour.
    selected = {}
    for v in versions:
        local = v.income_forecast_published_at_utc.astimezone(ZONE)
        if local.date() == v.track_date and v.track_date.day in CUT_DAYS:
            selected[(v.track_date, local.hour)] = v
    ids = [v.id for v in selected.values()] + [close_version_id]
    roster_headers = {x.version_id: x for x in TrackVersionRosterSnapshotORM.query.filter(
        TrackVersionRosterSnapshotORM.version_id.in_(ids)).all()}
    rosters = defaultdict(set)
    for x in TrackVersionRosterMemberORM.query.filter(TrackVersionRosterMemberORM.version_id.in_(ids)).all():
        rosters[x.version_id].add(x.sucursal_canon)
    def sealed(vid):
        h = roster_headers.get(vid)
        members = rosters[vid]
        return bool(h and h.sealed_at_utc and len(members) == h.expected_branch_count)
    if not sealed(close_version_id):
        return {"status": "pending_close_roster", "close_version_id": close_version_id}
    close_roster = rosters[close_version_id]
    amounts = {}
    seen = set()
    for row in TrackDailyMartORM.query.filter_by(track_daily_version_id=close_version_id).all():
        canon = row.sucursal_canon
        if canon in seen:
            return {"status": "invalid_close_duplicate", "close_version_id": close_version_id}
        seen.add(canon)
        base, agg, total = map(_decimal, (row.ingreso_real_base_mtd, row.ingreso_real_agregadora_mtd, row.ingreso_real_total_mtd))
        if (canon in close_roster and row.track_date == end
            and row.source_business_date_ingresos == end and row.source_business_date_agregadoras == end
            and all(x is not None for x in (base, agg, total)) and abs(base + agg - total) <= Decimal("0.02")):
            amounts[canon] = total
    records = {x.version_id: x for x in TrackIncomeForecastEmissionORM.query.filter(
        TrackIncomeForecastEmissionORM.version_id.in_(ids)).all()}
    items = []
    for (day, hour), v in sorted(selected.items()):
        record = records.get(v.id)
        branches = None
        if sealed(v.id) and record is not None and record.policy_version == v.income_forecast_policy_version:
            try:
                payload = record.payload
                listed = payload["branches"]
                if (
                    record.track_date == day
                    and payload["track_date"] == day.isoformat()
                    and payload["version_id"] == v.id
                    and payload["policy_version"] == v.income_forecast_policy_version
                    and payload["roster_sha256"] == roster_headers[v.id].roster_sha256
                    and len(listed) == len({b["sucursal_canon"] for b in listed}) == payload["branch_count"]
                    and record.captured_at_utc <= v.income_forecast_published_at_utc
                    and _json_payload(payload)[1] == record.payload_sha256
                ):
                    branches = {b["sucursal_canon"]: b for b in listed}
            except (ValueError, KeyError, TypeError):
                branches = None
        items.append({"version_id": v.id, "track_date": day, "local_hour": hour, "policy": v.income_forecast_policy_version,
                      "roster": rosters[v.id], "branches": branches})
    december_items = [item for item in items if item["policy"] == DECEMBER_POLICY_VERSION]
    return {
        **summarize_monthly_emissions(close_amounts=amounts, close_roster=close_roster, emissions=items),
        **({"december_paired": summarize_monthly_emissions(close_amounts=amounts, close_roster=close_roster,
                                                            emissions=december_items, include_december=True)}
           if december_items else {}),
        "month": start.isoformat()[:7], "close_version_id": close_version_id,
        "close_basis": "operational_track_not_finance_approved",
        "close_expected_branches": len(close_roster), "close_valid_branches": len(amounts),
        "reference_basis": "reconstructed_at_capture_not_archived_legacy_ui",
        "emission_version_ids": [v.id for v in selected.values()],
        "cut_days": list(CUT_DAYS), "timezone": str(ZONE),
    }
