"""Prospective shadow evidence, captured with the exact mart build.

Only operational Track closes are used, never claimed to be Finance-approved.
No old forecast is retroactively certified; capture and publication are distinct.
"""
from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
import hashlib
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, func, text

from app.extensions import db
from app.models.warehouse import (
    IngresosTotalpassSnapshotORM, IngresosTotalpassSnapshotRowORM,
    IngresosWellhubSnapshotORM, IngresosWellhubSnapshotRowORM,
    TrackDailyMartORM, TrackDailyVersionORM, TrackIncomeForecastEmissionORM,
    VentaTotalSnapshotORM,
)
from app.warehouse.services.track_forecast_center_service import (
    _load_historical_series_bulk, _preloaded_base_curve,
)
from app.warehouse.services.track_forecast_service import (
    build_branch_income_projection_summary, load_first_store_income_dates_bulk,
)
from app.warehouse.services.track_income_forecast_policy import (
    History, Observation, forecast_candidate, preceding_months, summarize, OFFICIAL_POLICY_VERSION,
    DECEMBER_POLICY_VERSION, OFFICIAL_POLICIES, forecast_december_base,
    PROVIDER_FRESHNESS_POLICY, provider_max_lag_days,
)

POLICY_VERSION = "remaining-median-3m-shadow-v1"
TOLERANCE = Decimal("0.02")
ZERO = Decimal("0")
PROVIDERS = {
    "wellhub": (IngresosWellhubSnapshotORM, IngresosWellhubSnapshotRowORM,
                IngresosWellhubSnapshotRowORM.pago_total_mtd),
    "totalpass": (IngresosTotalpassSnapshotORM, IngresosTotalpassSnapshotRowORM,
                  IngresosTotalpassSnapshotRowORM.monto_acumulado_mes),
}


def _decimal(value):
    if value is None:
        return None
    try:
        d = Decimal(str(value))
        return d if d.is_finite() else None
    except (ArithmeticError, ValueError):
        return None


def _date(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(value) if value else None


def _end(month):
    return month.replace(day=monthrange(month.year, month.month)[1])


def _days(month):
    return {month.replace(day=d) for d in range(1, _end(month).day + 1)}


def _matches(a, b):
    a, b = _decimal(a), _decimal(b)
    return a is not None and b is not None and abs(a - b) <= TOLERANCE


def _usable_snapshot(s, captured):
    return bool(s and s.snapshot_kind == "daily" and s.row_count_valid > 0
                and s.row_count_rejected == 0 and s.captured_at <= captured
                and s.created_at <= captured)


def _snapshot_evidence(s):
    return {"snapshot_id": s.id, "business_date": s.business_date,
            "captured_at": s.captured_at, "created_at": s.created_at,
            "canonical_at_capture": s.is_canonical, "valid_rows": s.row_count_valid,
            "rejected_rows": s.row_count_rejected}


def _load_operational_closes(months, captured):
    """Only the current successful canonical closing versions visible now."""
    result = {}
    pairs = (
        db.session.query(TrackDailyVersionORM, TrackDailyMartORM)
        .join(TrackDailyMartORM, TrackDailyMartORM.track_daily_version_id == TrackDailyVersionORM.id)
        .filter(TrackDailyVersionORM.track_date.in_([_end(m) for m in months]),
                TrackDailyVersionORM.version_type == "cierre_canonico",
                TrackDailyVersionORM.status == "success",
                TrackDailyVersionORM.is_current.is_(True),
                TrackDailyVersionORM.generated_at_utc <= captured,
                TrackDailyVersionORM.finished_at_utc <= captured)
        .all()
    )
    for version, row in pairs:
        if row.track_date != version.track_date or row.updated_at > captured:
            continue
        key = (row.sucursal_canon, row.track_date.replace(day=1))
        if key in result:
            raise ValueError("Ambiguous operational close")
        result[key] = (version, row)
    return result


def _load_base_history(closes, canons, captured):
    """One complete canonical month-end snapshot, reconciled to its Track close."""
    ids = {row.source_snapshot_id_ingresos for _, row in closes.values()
           if row.source_snapshot_id_ingresos is not None}
    snaps = {s.id: s for s in VentaTotalSnapshotORM.query.filter(
        VentaTotalSnapshotORM.id.in_(ids)).all()} if ids else {}
    points = defaultdict(dict)
    if ids:
        query = text("""
            SELECT snapshot_id, sucursal_canon, sale_date, total
            FROM track_venta_total_daily_branch_agg
            WHERE snapshot_id IN :ids AND sucursal_canon IN :canons
              AND updated_at <= :captured
        """).bindparams(bindparam("ids", expanding=True), bindparam("canons", expanding=True))
        for r in db.session.execute(query, {"ids": tuple(ids), "canons": canons,
                                            "captured": captured}).mappings():
            key = (r["snapshot_id"], r["sucursal_canon"])
            if r["sale_date"] in points[key]:
                raise ValueError("Duplicate daily base evidence")
            points[key][r["sale_date"]] = r["total"]
    result = {}
    for (canon, month), (version, row) in closes.items():
        snapshot = snaps.get(row.source_snapshot_id_ingresos)
        daily = points.get((row.source_snapshot_id_ingresos, canon), {})
        if not (_usable_snapshot(snapshot, captured) and snapshot.is_canonical
                and snapshot.report_type_key == "venta_total"
                and snapshot.business_date == _end(month)
                and row.source_business_date_ingresos == _end(month)
                and set(daily) == _days(month)
                and _matches(sum(daily.values(), ZERO), row.ingreso_real_base_mtd)):
            continue
        result[(canon, month)] = (daily, _snapshot_evidence(snapshot), version.id)
    return result


def _load_providers(rows, months, canons, captured):
    """Load by the exact bridge IDs for the observation and by date for history.

    A missing branch row stays missing, not zero. Select the latest canonical
    historical snapshot per date before examining branch presence.
    """
    result = {}
    for provider, (snapshot_model, row_model, amount_col) in PROVIDERS.items():
        ids = {r["forecast_provider_lineage"][provider]["snapshot_id"] for r in rows}
        ids.discard(None)
        current = {s.id: s for s in snapshot_model.query.filter(
            snapshot_model.id.in_(ids)).all()} if ids else {}
        historical = {}
        for s in snapshot_model.query.filter(
            snapshot_model.business_date >= min(months) - timedelta(days=1),
            snapshot_model.business_date <= _end(max(months)),
            snapshot_model.is_canonical.is_(True),
            snapshot_model.snapshot_kind == "daily",
            snapshot_model.captured_at <= captured,
            snapshot_model.created_at <= captured,
        ).order_by(snapshot_model.business_date, snapshot_model.captured_at.desc(),
                   snapshot_model.id.desc()).all():
            historical.setdefault(s.business_date, s)
        all_ids = ids | {s.id for s in historical.values()}
        amounts = {}
        if all_ids:
            for sid, canon, amount in db.session.query(
                row_model.snapshot_id, row_model.sucursal_canon, func.sum(amount_col)
            ).filter(row_model.snapshot_id.in_(all_ids),
                     row_model.sucursal_canon.in_(canons)
            ).group_by(row_model.snapshot_id, row_model.sucursal_canon).all():
                amounts[(sid, canon)] = amount
        result[provider] = (current, historical, amounts)
    return result


def _provider_observed(provider_data, lineage, canon, captured):
    current, _, amounts = provider_data
    snap = current.get(lineage.get("snapshot_id"))
    if not _usable_snapshot(snap, captured):
        return None, None
    amount = amounts.get((snap.id, canon))
    if amount is None:
        return None, _snapshot_evidence(snap)
    return Observation(snap.business_date, amount), _snapshot_evidence(snap)


def _provider_close(provider_data, canon, month, captured):
    _, historical, amounts = provider_data
    snapshot = historical.get(_end(month))
    if not _usable_snapshot(snapshot, captured):
        return None
    amount = amounts.get((snapshot.id, canon))
    return (amount, snapshot) if amount is not None else None


def _provider_history(provider_data, canon, month, day, captured):
    _, historical, amounts = provider_data
    # A cumulative report at the comparable day and at closing is sufficient
    # for the remaining amount. Missing global report days are not zeroes.
    # Require evidence of participation at the start (day 1 or prior close)
    # and presence in each usable report that exists during the month.
    # This is a conservative operational proxy, not contractual verification.
    days = _days(month)
    start_dates = (month, month - timedelta(days=1))
    start = next((historical[d] for d in start_dates
                  if _usable_snapshot(historical.get(d), captured)
                  and (historical[d].id, canon) in amounts), None)
    if start is None:
        return None
    points = {}
    for d in days:
        snapshot = historical.get(d)
        if not _usable_snapshot(snapshot, captured):
            continue
        amount = amounts.get((snapshot.id, canon))
        if amount is None:
            return None
        points[d] = (amount, snapshot)
    h = month.replace(day=min(day, _end(month).day))
    if h not in points or _end(month) not in points:
        return None
    amount, snapshot = points[h]
    close, closing_snapshot = points[_end(month)]
    return History(month, h, amount, close), {
        "start_evidence": _snapshot_evidence(start),
        "comparable": _snapshot_evidence(snapshot),
        "close": _snapshot_evidence(closing_snapshot),
        "coverage_snapshot_ids": [points[d][1].id for d in sorted(points)],
        "days_without_usable_report": sorted(days - points.keys()),
    }


def _linear_excel(row, cutoff):
    """Reference formula with the Excel source-day clamping convention."""
    total = ZERO
    for amount_key, date_key in (
        ("ingreso_real_base_mtd", "source_business_date_ingresos"),
        ("ingreso_real_agregadora_mtd", "source_business_date_agregadoras"),
    ):
        amount = _decimal(row.get(amount_key))
        d = _date(row.get(date_key))
        if amount is None:
            return None
        day = min(d.day, cutoff.day) if d and d.replace(day=1) == cutoff.replace(day=1) else cutoff.day
        total += amount * Decimal(_end(cutoff).day) / Decimal(day)
    return total


def _json_value(value):
    if isinstance(value, (Decimal, date, datetime)):
        return str(value) if isinstance(value, Decimal) else value.isoformat()
    raise TypeError(type(value).__name__)


def _json_payload(payload):
    raw = json.dumps(payload, default=_json_value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=False, allow_nan=False)
    return json.loads(raw), hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _now_utc():
    return datetime.now(timezone.utc)


def _december_months(cutoff):
    return tuple(date(year, month, 1) for year in (cutoff.year - 2, cutoff.year - 1)
                 for month in (9, 10, 11, 12))


def _build_december_profile(cutoff, canons, daily):
    """Same mature historical cohort in both years; no current income or goal."""
    months = _december_months(cutoff)
    cohort = sorted(c for c in canons if all(
        set(daily.get((c, m), {})) == _days(m)
        and sum(daily[(c, m)].values(), ZERO) > ZERO
        for m in months
    ))
    result = {"cohort": cohort, "eligible_branch_count": len(cohort),
              "current_branch_count": len(canons), "years": [], "ratios": {}}
    # A single club or sparse regional fragment is not a national profile.
    if not cohort or len(cohort) * 2 < len(canons):
        result["reason"] = "insufficient_common_historical_cohort"
        return result
    shares = []
    for year in (cutoff.year - 2, cutoff.year - 1):
        month = date(year, 12, 1)
        totals = {d: sum((daily[(c, month)][month.replace(day=d)] for c in cohort), ZERO)
                  for d in range(1, 32)}
        close = sum(totals.values(), ZERO)
        cumulative = ZERO
        ratios = {}
        for d in range(1, 32):
            cumulative += totals[d]
            ratios[str(d)] = cumulative / close
        shares.append(ratios)
        result["years"].append({"year": year, "close": close, "ratios": ratios})
    result["ratios"] = {d: (shares[0][d] + shares[1][d]) / Decimal(2)
                        for d in shares[0]}
    return result


def _load_december_profile(cutoff, canons, captured):
    # Raw canonical Venta Total supplies the older years even when no Track
    # mart existed. Require complete daily rows, positive month close, and
    # three preceding complete months as the operational maturity proxy.
    months = _december_months(cutoff)
    snaps = {}
    for snap in VentaTotalSnapshotORM.query.filter(
        VentaTotalSnapshotORM.business_date.in_([_end(m) for m in months]),
        VentaTotalSnapshotORM.report_type_key == "venta_total",
        VentaTotalSnapshotORM.snapshot_kind == "daily",
        VentaTotalSnapshotORM.is_canonical.is_(True),
        VentaTotalSnapshotORM.captured_at <= captured,
        VentaTotalSnapshotORM.created_at <= captured,
        VentaTotalSnapshotORM.updated_at <= captured,
    ).order_by(VentaTotalSnapshotORM.business_date, VentaTotalSnapshotORM.captured_at.desc(),
               VentaTotalSnapshotORM.id.desc()).all():
        if snap.business_date not in snaps:
            snaps[snap.business_date] = snap
    selected = {s.id: s.business_date.replace(day=1) for s in snaps.values()
                if _usable_snapshot(s, captured)}
    daily = defaultdict(dict)
    if selected:
        query = text("""
            SELECT snapshot_id, sucursal_canon, sale_date, business_month, total
            FROM track_venta_total_daily_branch_agg
            WHERE snapshot_id IN :ids AND sucursal_canon IN :canons
              AND created_at <= :captured AND updated_at <= :captured
        """).bindparams(bindparam("ids", expanding=True), bindparam("canons", expanding=True))
        for row in db.session.execute(query, {"ids": tuple(selected), "canons": canons,
                                              "captured": captured}).mappings():
            month = selected[row["snapshot_id"]]
            if row["business_month"] != month or row["sale_date"] not in _days(month):
                continue
            key = (row["sucursal_canon"], month)
            value = _decimal(row["total"])
            if value is None or row["sale_date"] in daily[key]:
                raise ValueError("Invalid December daily evidence")
            daily[key][row["sale_date"]] = value
    profile = _build_december_profile(cutoff, canons, daily)
    profile["snapshots"] = [_snapshot_evidence(s) for s in snaps.values() if s.id in selected]
    profile["close_basis"] = "canonical_venta_total_not_finance_approved"
    return profile


def capture_income_forecast_emission(*, version_id, track_date, generation_mode, rows, roster, official=False, policy_version=None):
    """Stage evidence once in caller's savepoint, before the mart commit.

    Publication is not yet known; later evaluation must join the successful
    version and never claim that a manager actually consulted this emission.
    """
    captured = _now_utc()
    policy_version = policy_version or (OFFICIAL_POLICY_VERSION if official else POLICY_VERSION)
    if (official and policy_version not in OFFICIAL_POLICIES
            or not official and policy_version != POLICY_VERSION
            or policy_version == DECEMBER_POLICY_VERSION and track_date.month != 12):
        raise ValueError("Invalid forecast policy for version")
    if not roster or not roster.get("sealed"):
        raise ValueError("Missing sealed roster")
    canons = tuple(sorted(r["sucursal_canon"] for r in rows))
    if len(set(canons)) != len(canons) or len(canons) != roster["expected_branch_count"]:
        raise ValueError("Evidence roster mismatch")
    if db.session.get(TrackIncomeForecastEmissionORM, version_id):
        raise ValueError("Evidence already captured")
    months = preceding_months(track_date)
    closes = _load_operational_closes(months, captured)
    base_history = _load_base_history(closes, canons, captured)
    providers = _load_providers(rows, months, canons, captured)
    base_ids = {r["source_snapshot_id_ingresos"] for r in rows if r["source_snapshot_id_ingresos"] is not None}
    base_snapshots = {s.id: s for s in VentaTotalSnapshotORM.query.filter(
        VentaTotalSnapshotORM.id.in_(base_ids)).all()} if base_ids else {}
    series = _load_historical_series_bulk(branch_canons=canons, target_month=track_date.replace(day=1),
                                          cutoff_day=track_date.day)
    first_dates = load_first_store_income_dates_bulk(canons)
    december_profile = (_load_december_profile(track_date, canons, captured)
                        if policy_version == DECEMBER_POLICY_VERSION else None)
    output = []
    for row in sorted(rows, key=lambda r: r["sucursal_canon"]):
        canon = row["sucursal_canon"]
        base_date = _date(row.get("source_business_date_ingresos"))
        agg_date = _date(row.get("source_business_date_agregadoras"))
        base = _decimal(row.get("ingreso_real_base_mtd"))
        agg = _decimal(row.get("ingreso_real_agregadora_mtd"))
        total = _decimal(row.get("ingreso_real_total_mtd"))
        reconciled = base is not None and agg is not None and _matches(base + agg, total)
        observations = {}
        provenance = {}
        histories = defaultdict(dict)
        historical_evidence = defaultdict(dict)
        snap = base_snapshots.get(row["source_snapshot_id_ingresos"])
        if snap:
            provenance["ultra"] = _snapshot_evidence(snap)
        # A zero generated by the bridge is not proof of zero sales.
        if (reconciled and _usable_snapshot(snap, captured) and snap.report_type_key == "venta_total"
                and snap.business_date == base_date and base != ZERO):
            observations["ultra"] = Observation(base_date, base)
        provider_observations = {}
        for provider, provider_data in providers.items():
            lineage = row["forecast_provider_lineage"][provider]
            observed, evidence = _provider_observed(provider_data, lineage, canon, captured)
            provenance[provider] = evidence
            if observed is not None:
                provider_observations[provider] = observed
                if _matches(observed.amount, lineage.get("amount")):
                    observations[provider] = observed
        raw_group_reconciles = (
            reconciled and len(provider_observations) == 2
            and _matches(sum((v.amount for v in provider_observations.values()), ZERO), agg)
        )
        split_verified = raw_group_reconciles and all(p in observations for p in PROVIDERS)
        group = (Observation(agg_date, agg) if raw_group_reconciles and agg_date
                 and all(v.business_date == agg_date for v in provider_observations.values()) else None)
        if "ultra" in observations:
            for month in months:
                entry = base_history.get((canon, month))
                if entry is None or first_dates.get(canon) is None or first_dates[canon] > month:
                    continue
                daily, evidence, close_id = entry
                h = month.replace(day=min(base_date.day, _end(month).day))
                amount = sum((v for d, v in daily.items() if d <= h), ZERO)
                close = sum(daily.values(), ZERO)
                histories["ultra"][month] = History(month, h, amount, close)
                historical_evidence["ultra"][month.isoformat()] = {
                    **evidence, "operational_close_version_id": close_id,
                    "daily_count": len(daily),
                }
        if split_verified:
            for month in months:
                closing = closes.get((canon, month))
                if first_dates.get(canon) is None or first_dates[canon] > month:
                    continue
                if closing is None or closing[1].source_business_date_agregadoras != _end(month):
                    continue
                # Verify the grouped historical close once. Daily coverage
                # remains independent: one missing provider day must not
                # disqualify the other provider's complete comparable month.
                pair = {p: _provider_close(providers[p], canon, month, captured) for p in PROVIDERS}
                if not all(pair.values()) or not _matches(
                    sum((v[0] for v in pair.values()), ZERO), closing[1].ingreso_real_agregadora_mtd
                ):
                    continue
                for provider in PROVIDERS:
                    entry = _provider_history(providers[provider], canon, month,
                                              observations[provider].business_date.day, captured)
                    if entry is None:
                        continue
                    history, evidence = entry
                    histories[provider][month] = history
                    historical_evidence[provider][month.isoformat()] = {
                        **evidence, "operational_close_version_id": closing[0].id,
                        "reconciled_group_close_snapshot_ids": {
                            p: value[1].id for p, value in pair.items()
                        },
                    }
        components = forecast_candidate(track_date, observations, histories,
                                        grouped_aggregators=group, split_verified=split_verified)
        candidate = summarize(components)
        candidate["provider_max_lag_days"] = provider_max_lag_days(track_date, components)
        candidate["components"] = {k: asdict(v) for k, v in candidate["components"].items()}
        december_projection = None
        if december_profile is not None:
            ratio = december_profile["ratios"].get(str(base_date.day)) if base_date else None
            december_projection = summarize({
                **components, "ultra": forecast_december_base(track_date, observations.get("ultra"), ratio),
            })
            december_projection["provider_max_lag_days"] = candidate["provider_max_lag_days"]
            december_projection["components"] = {k: asdict(v) for k, v in december_projection["components"].items()}
        # Reconstruct both legacy reference and corrected reference on the
        # exact same captured inputs; do not claim an archived Excel exists.
        previous = build_branch_income_projection_summary(
            sucursal_canon=canon, target_month=track_date.replace(day=1), cutoff_day=track_date.day,
            current_income_mtd=total, first_store_income_date=first_dates.get(canon),
            historical_curve=_preloaded_base_curve(series[canon], track_date.day))
        mart = SimpleNamespace(**{**row, "track_daily_version_id": None, "track_date": track_date,
                                 "source_business_date_ingresos": base_date,
                                 "source_business_date_agregadoras": agg_date})
        corrected = build_branch_income_projection_summary(
            sucursal_canon=canon, target_month=track_date.replace(day=1), cutoff_day=track_date.day,
            current_income_mtd=total, first_store_income_date=first_dates.get(canon),
            mart_row=mart, historical_curve=_preloaded_base_curve(series[canon], base_date.day if base_date else track_date.day))
        output.append({
            "sucursal_canon": canon, "base": base, "aggregators": agg, "total": total,
            "base_date": base_date, "aggregators_date": agg_date,
            "base_snapshot_id": row["source_snapshot_id_ingresos"], "provenance": provenance,
            "bridge_provider_lineage": row["forecast_provider_lineage"],
            "reconciled": reconciled, "split_verified": split_verified,
            "historical_evidence": dict(historical_evidence),
            "historical_values": {k: {m.isoformat(): asdict(v) for m, v in h.items()} for k, h in histories.items()},
            "first_store_income_date_proxy": first_dates.get(canon),
            "linear_excel_reference": _linear_excel(row, track_date),
            "legacy_sensitized_reference": previous, "corrected_reference": corrected,
            "candidate": candidate,
            **({"december_projection": december_projection} if december_profile is not None else {}),
        })
    payload, digest = _json_payload({
        "policy_version": policy_version, "version_id": version_id, "track_date": track_date,
        "provider_freshness_policy": PROVIDER_FRESHNESS_POLICY,
        "generation_mode": generation_mode, "captured_at_utc": captured,
        "capture_local_date": captured.astimezone(ZoneInfo("America/Tijuana")).date(),
        "origin_kind": (
            "same_business_day" if captured.astimezone(ZoneInfo("America/Tijuana")).date() == track_date
            else "not_same_business_day"
        ),
        "roster_sha256": roster["roster_sha256"], "branch_count": len(output),
        "close_basis": "operational_track", "financial_close_verified": False,
        "historical_contract_eligibility_verified": False,
        "reference_kind": "calculated_at_mart_build_not_archived_publication",
        "branches": output,
        **({"december_profile": december_profile} if december_profile is not None else {}),
    })
    db.session.add(TrackIncomeForecastEmissionORM(
        version_id=version_id, track_date=track_date, captured_at_utc=captured,
        policy_version=policy_version, payload_sha256=digest, payload=payload,
    ))
    db.session.flush()
    return {"status": "captured", "branch_count": len(output), "sha256": digest}
