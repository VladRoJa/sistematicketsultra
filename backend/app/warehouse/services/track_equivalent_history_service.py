"""Historical read projection; no mart, ingestion or source mutations."""
from datetime import date, timedelta, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.models.warehouse import KpiDesempenoSnapshotORM as Snapshot, KpiDesempenoSnapshotRowORM as Row, TrackBranchAliasORM, TrackBranchCatalogORM
from app.models.openings import OpeningORM, OpeningStatus
from app.models.track_equivalent_config import TrackEquivalentOperatingMonthORM
from app.warehouse.services.track_socios_equivalentes_service import load_equivalent_sources, project_equivalents
from app.warehouse.services.track_equivalent_config_service import load_config, presented

METRICS = ("ultra", "wellhub", "totalpass", "agregadoras", "totales")


def load_history_sources(start, end):
    bundle = load_equivalent_sources(start, end)
    cutoffs = list(bundle["wellhub"]["snapshots"])
    snapshots = Snapshot.query.filter(Snapshot.business_date.in_(cutoffs),
                                     Snapshot.report_type_key == "kpi_desempeno", Snapshot.snapshot_kind == "daily",
                                     Snapshot.is_canonical.is_(True), Snapshot.row_count_valid > 0).order_by(Snapshot.business_date, Snapshot.id.desc()).all() if cutoffs else []
    by_date = {}
    for snap in snapshots:
        if snap.business_date in by_date:
            bundle["warnings"].append(dict(code="duplicate_canonical", provider="ultra", business_date=snap.business_date.isoformat()))
        else:
            by_date[snap.business_date] = snap
    aliases = {r.raw_branch_name: r.sucursal_canon for r in TrackBranchAliasORM.query.filter_by(source_family="gasca_family", is_active=True).all()}
    ids = [s.id for s in by_date.values()]
    values = {sid: {} for sid in ids}
    duplicates = set()
    rows = Row.query.with_entities(Row.snapshot_id, Row.sucursal, Row.socios_activos_del_mes).filter(Row.snapshot_id.in_(ids)).all() if ids else []
    for sid, raw, count in rows:
        canon = aliases.get(str(raw or "").strip())
        if not canon:
            continue
        if canon in values[sid]:
            duplicates.add((sid, canon))
        values[sid][canon] = Decimal(count) if count is not None and count >= 0 else None
    for sid, canon in duplicates:
        values[sid][canon] = None
    bundle["ultra"] = dict(snapshots=by_date, visits=values)
    # Actual opening records take precedence. For legacy clubs without one,
    # use explicitly confirmed operating months; never infer from absent rows.
    opening_dates = {}
    openings = OpeningORM.query.with_entities(
        TrackBranchCatalogORM.sucursal_canon, OpeningORM.actual_opening_date,
    ).select_from(OpeningORM).join(TrackBranchCatalogORM, TrackBranchCatalogORM.sucursal_id == OpeningORM.sucursal_id).filter(
        OpeningORM.actual_opening_date.isnot(None),
        OpeningORM.status.in_((OpeningStatus.OPENED, OpeningStatus.CLOSED)),
    ).all()
    for canon, opened in openings:
        opening_dates[canon] = min(opening_dates.get(canon, opened), opened)
    bundle["opening_dates"] = opening_dates
    bundle["operating_months"] = {
        row.branch: row.first_operating_month
        for row in TrackEquivalentOperatingMonthORM.query.all()
    }
    return bundle


def _month_ends(start, end):
    cursor = start.replace(day=1)
    while cursor <= end:
        next_month = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield cursor, min(next_month - timedelta(days=1), end)
        cursor = next_month


def period_values(bundle, config, month_end, branches):
    report = project_equivalents(bundle, config, month_end)
    cutoff = date.fromisoformat(report["fecha_corte"]) if report["fecha_corte"] else None
    ultra_snapshot = bundle["ultra"]["snapshots"].get(cutoff)
    ultra_rows = bundle["ultra"]["visits"].get(ultra_snapshot.id, {}) if ultra_snapshot else {}
    result = {}
    for branch in branches:
        equivalents = report["por_sucursal"].get(branch, {})
        ultra = ultra_rows.get(branch)
        agg = equivalents.get("socios_agregadoras_eq")
        raw = dict(ultra=ultra, wellhub=equivalents.get("socios_wellhub_eq"), totalpass=equivalents.get("socios_totalpass_eq"),
                   agregadoras=agg, totales=ultra + agg if ultra is not None and agg is not None else None)
        opened = bundle.get("opening_dates", {}).get(branch)
        state = equivalents.get("estado", "sin_datos")
        # Before an evidenced opening, Ultra can already contain pre-sales.
        # Exclude the unopened club from the operating roster only when neither
        # provider has a source row. Keep its original Ultra count for inspection.
        # A present but invalid provider row remains a coverage issue.
        has_provider_row = any(
            branch in bundle[provider]["visits"].get(report[snapshot_key], {})
            for provider, snapshot_key in (
                ("wellhub", "snapshot_id_wellhub"),
                ("totalpass", "snapshot_id_totalpass"),
            )
        )
        comparison_date = cutoff or month_end
        first_month = bundle.get("operating_months", {}).get(branch)
        before_opening = (opened > comparison_date if opened is not None else
                          first_month is not None and first_month > comparison_date.replace(day=1))
        if before_opening and not has_provider_row:
            state = "no_aplica"
        result[branch] = dict(raw=raw, estado=state, estimado=equivalents.get("estimado", False),
                              reglas=equivalents.get("reglas", {}))
    sources = dict(fecha_corte=report["fecha_corte"], wellhub=report["snapshot_id_wellhub"], totalpass=report["snapshot_id_totalpass"],
                   ultra=ultra_snapshot.id if ultra_snapshot else None,
                   captured_at=ultra_snapshot.captured_at.isoformat() if ultra_snapshot and ultra_snapshot.captured_at else None)
    return result, sources


def build_equivalent_overlay(*, end_month, current_business_date, branches, metric="totales", config=None, bundle=None):
    from app.warehouse.services.kpi_desempeno_query_service import (
        _ensure_target_month, _month_bounds, _build_empty_year_overlay_series,
        _build_cohort_year_overlay_branch_payload, KPI_DESEMPENO_MONTH_LABELS_ES,
    )
    from app.warehouse.services.track_branch_cohort_service import (
        get_track_branch_cohort_definitions, resolve_track_branch_cohort_from_display_order,
    )
    if metric not in {"agregadoras", "totales"}:
        raise ValueError("Modalidad inválida.")
    year, month, normalized = _ensure_target_month(end_month)
    selected, next_month = _month_bounds(year=year, month=month)
    end = next_month - timedelta(days=1)
    current_month = None
    if current_business_date:
        first = current_business_date.replace(day=1)
        if selected in {first, (first - timedelta(days=1)).replace(day=1)}:
            end, current_month = current_business_date, first
        else:
            end = min(end, current_business_date)
    years = list(range(2025, end.year + 1))
    config = config if config is not None else load_config()
    bundle = bundle if bundle is not None else load_history_sources(date(2025, 1, 1), end)
    canons = {b.sucursal_canon for b in branches}
    items = {b.sucursal_canon: dict(branch=dict(sucursal_canon=b.sucursal_canon, sucursal_raw=b.track_label, track_label=b.track_label,
                    display_order=b.display_order, is_track_active=b.is_track_active), series=_build_empty_year_overlay_series(years=years)) for b in branches}
    cohorts = {}
    for index, definition in enumerate(sorted(get_track_branch_cohort_definitions(), key=lambda d: {"total_ultra": 0, "legacy_21": 1, "new_gyms": 2}[d["key"]])):
        cohorts[definition["key"]] = dict(branch=_build_cohort_year_overlay_branch_payload(cohort_key=definition["key"], label=definition["label"], display_order=index - 3), series=_build_empty_year_overlay_series(years=years))
    expected = resolved = partial = 0
    warnings = list(bundle["warnings"])
    current_snapshot = None
    for first, last in _month_ends(date(2025, 1, 1), end):
        expected += 1
        values, sources = period_values(bundle, config, last, canons)
        is_closed = sources["fecha_corte"] == last.isoformat() and first != current_month and last.day >= 28
        provisional = bool(sources["fecha_corte"]) and not is_closed
        if provisional:
            partial += 1
        if first == current_month and sources["fecha_corte"]:
            current_snapshot = dict(snapshot_id=sources["ultra"], business_date=sources["fecha_corte"], captured_at=sources["captured_at"])

        def point(raw, state, estimated, count, required, rules=None):
            valid = raw[metric] is not None
            return dict(month=first.month, label=KPI_DESEMPENO_MONTH_LABELS_ES[first.month],
                        socios_activos_cierre_mes=presented(raw[metric]), metrics={k: presented(v) for k, v in raw.items()},
                        estado="completo" if valid and is_closed else "parcial" if valid or state == "completo" else state,
                        estimado=estimated, is_provisional=provisional, coverage=dict(observed=count, expected=required, closed=is_closed and valid),
                        config_version=config["version"], reglas=rules or {},
                        source=dict(snapshot_id=sources["ultra"], business_date=sources["fecha_corte"], report_type_key="kpi_desempeno", snapshot_kind="daily", is_canonical=True, captured_at=sources["captured_at"], source_ids=sources) if sources["fecha_corte"] else None)
        for canon, item in items.items():
            value = values[canon]
            item["series"][first.year]["months"][first.month - 1] = point(value["raw"], value["estado"], value["estimado"], int(value["raw"][metric] is not None), int(value["estado"] != "no_aplica"), value["reglas"])
        applicable = {b for b in canons if values[b]["estado"] != "no_aplica"}
        complete_month = bool(applicable) and all(values[b]["raw"][metric] is not None for b in applicable)
        if complete_month and is_closed:
            resolved += 1
        if not complete_month:
            warnings.append(dict(code="incomplete_equivalent_month", message=f"Cobertura incompleta de {metric}: {first:%Y-%m}."))
        for key, item in cohorts.items():
            members = {b.sucursal_canon for b in branches if b.sucursal_canon in applicable and (key == "total_ultra" or resolve_track_branch_cohort_from_display_order(b.display_order) == key)}
            raw = {k: sum((values[b]["raw"][k] for b in members), Decimal(0)) if members and all(values[b]["raw"][k] is not None for b in members) else None for k in METRICS}
            observed = sum(values[b]["raw"][metric] is not None for b in members)
            state = "no_aplica" if not members else "sin_configuracion" if any(values[b]["estado"] == "sin_configuracion" for b in members) else "parcial" if observed else "sin_datos"
            item["series"][first.year]["months"][first.month - 1] = point(raw, state, any(values[b]["estimado"] for b in members), observed, len(members))
    data = list(cohorts.values()) + sorted(items.values(), key=lambda r: r["branch"]["display_order"])
    valid_years = {y for y in years if any(any(p["socios_activos_cierre_mes"] is not None for p in r["series"][y]["months"]) for r in data)}
    for item in data:
        item["series"] = [item["series"][y] for y in years if y in valid_years]
    return dict(key="monthly_branch_year_overlay", title="Comparativo mensual histórico por sucursal", chart_type="small_multiple_line", status="ok" if valid_years else "empty",
                start_year=2025, end_year=end.year, end_month=normalized, current_month=current_month.strftime("%Y-%m") if current_month else None,
                current_snapshot=current_snapshot, years=sorted(valid_years), months=[dict(month=m, label=KPI_DESEMPENO_MONTH_LABELS_ES[m]) for m in range(1, 13)],
                metric=metric, config_version=config["version"], coverage=dict(expected_snapshots_count=expected, resolved_snapshots_count=resolved, partial_snapshots_count=partial), warnings=warnings, data=data)


def preview_impact(before, after, authorized_branches):
    """Available periods, exact original arithmetic and explicit missingness."""
    end = datetime.now(ZoneInfo("America/Tijuana")).date()
    bundle = load_history_sources(date(2025, 1, 1), end)
    periods, affected = [], set()
    for first, last in _month_ends(date(2025, 1, 1), end):
        old, sources = period_values(bundle, before, last, authorized_branches)
        new, _ = period_values(bundle, after, last, authorized_branches)
        examples = []
        for branch in sorted(authorized_branches):
            if old[branch] != new[branch]:
                affected.add(branch)
                examples.append(dict(branch=branch, before={k: presented(v) for k, v in old[branch]["raw"].items()},
                                     after={k: presented(v) for k, v in new[branch]["raw"].items()},
                                     before_decimal={k: str(v) if v is not None else None for k, v in old[branch]["raw"].items()},
                                     after_decimal={k: str(v) if v is not None else None for k, v in new[branch]["raw"].items()},
                                     estado=new[branch]["estado"], estimado=new[branch]["estimado"]))
        periods.append(dict(period=f"{first:%Y-%m}", sources=sources, examples=examples,
                            missing_branches=sorted(b for b in authorized_branches if new[b]["raw"]["totales"] is None and new[b]["estado"] != "no_aplica")))
    # Fingerprint includes relevant values even when the change has no impact.
    fingerprints = {p: {str(sid): {b: str(v) for b, v in values.items() if b in authorized_branches}
                         for sid, values in bundle[p]["visits"].items()} for p in ("wellhub", "totalpass", "ultra")}
    return dict(affected_branches=sorted(affected), periods=periods, source_values=fingerprints, warnings=bundle["warnings"])
