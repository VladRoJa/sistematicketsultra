"""Socios equivalentes de agregadoras, proyectados sin alterar el mart ni sus versiones.

Se usa un único snapshot canónico MTD por fuente y fecha. Ninguna fecha
posterior a la consultada puede participar en una lectura histórica.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from flask import current_app, has_app_context
from sqlalchemy import func

from app.warehouse.services.track_equivalent_config_service import enabled, load_config, resolve_factor, presented

from app.models.warehouse import (
    IngresosTotalpassSnapshotORM,
    IngresosTotalpassSnapshotRowORM,
    IngresosWellhubSnapshotORM,
    IngresosWellhubSnapshotRowORM,
)

# Tarifario vigente a partir de 2026-04-01. No extrapolar hacia atrás.
TOTALPASS_TARIFF_START = date(2026, 4, 1)
TP_GO_DIV_12 = frozenset({
    "CARROUSEL_TJ", "SANTA_FE", "INDEPENDENCIA", "LOMA_BONITA",
    "SEND_MXL", "VILLA_VERDE", "PABELLON_RTO", "SAN_LUIS",
})
TP_DIV_10 = frozenset({
    "SEND_CHIH", "AZAHARES_CUL", "MISION_ENS", "PAPALOTE_TJ",
    "PASEO_LA_PAZ", "PASEO_2000", "TEC_MXL", "VILLAS_DEL_REY",
    "SEND_CUL", "STA_CATARINA", "IXTAPALUCA", "SAN_ISIDRO_CUL",
    "SEND_SALTILLO", "TLALNEPANTLA", "SALTILLO_VILLALTA",
    "METEPEC", "INSURGENTES", "SERRANIA",
})
if TP_GO_DIV_12 & TP_DIV_10 or len(TP_GO_DIV_12 | TP_DIV_10) != 26:
    raise RuntimeError("Tabulador TotalPass no corresponde a las 26 sucursales.")

TEN = Decimal("10")


def _snapshots_in_month(model, track_date: date) -> dict[date, object]:
    month_start = track_date.replace(day=1)
    snapshots = (
        model.query.filter(
            model.business_date >= month_start,
            model.business_date <= track_date,
            model.snapshot_kind == "daily",
            model.is_canonical.is_(True),
        )
        .order_by(model.business_date.desc(), model.id.desc())
        .all()
    )
    # Si alguna fuente guardó dos canónicos por fecha, usar solo el último.
    result = {}
    for snapshot in snapshots:
        result.setdefault(snapshot.business_date, snapshot)
    return result


def _wellhub_visits(snapshot_id: int) -> dict[str, int | None]:
    visits: dict[str, int | None] = {}
    rows = IngresosWellhubSnapshotRowORM.query.filter_by(
        snapshot_id=snapshot_id
    ).all()
    for row in rows:
        branch = row.sucursal_canon
        if row.total_checkins_mtd is None:
            visits[branch] = None
        else:
            count = int(row.total_checkins_mtd)
            if count < 0:
                raise ValueError("Check-ins negativos de Wellhub.")
            if branch not in visits:
                visits[branch] = count
            elif visits[branch] is not None:
                visits[branch] += count
    return visits


def _totalpass_visits(snapshot_id: int) -> dict[str, int | None]:
    visits: dict[str, int | None] = {}
    rows = IngresosTotalpassSnapshotRowORM.query.filter_by(
        snapshot_id=snapshot_id
    ).all()
    for row in rows:
        branch = row.sucursal_canon
        if branch in visits:
            raise ValueError(f"TotalPass duplicó sucursal {branch}.")
        if branch not in TP_GO_DIV_12 and branch not in TP_DIV_10:
            raise ValueError(f"TotalPass sin divisor aprobado: {branch}.")
        count = row.usage_count
        if count is not None and int(count) < 0:
            raise ValueError("Visitas negativas de TotalPass.")
        visits[branch] = int(count) if count is not None else None
    return visits


def socios_equivalentes_por_fecha(track_date: date) -> dict:
    """Devuelve metadatos de corte y valores sin redondeos por sucursal.

    En meses anteriores a abril 2026 Wellhub sigue disponible, pero
    TotalPass no se infiere con un tabulador posterior.
    """
    if enabled():
        bundle = load_equivalent_sources(track_date.replace(day=1), track_date)
        return project_equivalents(bundle, load_config(), track_date)
    wellhub = _snapshots_in_month(IngresosWellhubSnapshotORM, track_date)
    totalpass_historico = track_date < TOTALPASS_TARIFF_START
    totalpass = (
        {} if totalpass_historico
        else _snapshots_in_month(IngresosTotalpassSnapshotORM, track_date)
    )

    dates = set(wellhub) if totalpass_historico else set(wellhub) & set(totalpass)
    if not dates:
        return {
            "estado": "sin_corte",
            "fecha_corte": None,
            "snapshot_id_wellhub": None,
            "snapshot_id_totalpass": None,
            "por_sucursal": {},
        }

    cutoff = max(dates)
    wh_snapshot = wellhub[cutoff]
    tp_snapshot = None if totalpass_historico else totalpass[cutoff]
    wh_visits = _wellhub_visits(wh_snapshot.id)
    tp_visits = _totalpass_visits(tp_snapshot.id) if tp_snapshot else {}

    per_branch = {}
    for branch in wh_visits.keys() | tp_visits.keys():
        wh = wh_visits.get(branch)
        tp = tp_visits.get(branch)
        wh_eq = Decimal(wh) / TEN if wh is not None else None
        divisor = 12 if branch in TP_GO_DIV_12 else 10 if branch in TP_DIV_10 else None
        tp_eq = Decimal(tp) / Decimal(divisor) if tp is not None and divisor else None
        if tp is not None and divisor is None:
            raise ValueError(f"TotalPass sin divisor aprobado: {branch}.")
        per_branch[branch] = {
            "socios_wellhub_eq": wh_eq,
            "socios_totalpass_eq": tp_eq,
            "socios_agregadoras_eq": (
                wh_eq + tp_eq
                if wh_eq is not None and tp_eq is not None else None
            ),
        }

    return {
        "estado": "parcial_tarifa_historica" if totalpass_historico else "completo",
        "fecha_corte": cutoff.isoformat(),
        "snapshot_id_wellhub": wh_snapshot.id,
        "snapshot_id_totalpass": tp_snapshot.id if tp_snapshot else None,
        "por_sucursal": per_branch,
    }


def add_equivalentes_to_mart_rows(
    serialized_rows: list[dict], report: dict, *, track_date: date | None = None,
    allow_last_valid: bool = False,
) -> None:
    """Extiende respuestas de lectura; nunca modifica TrackDailyMartORM.

    En el preview operativo, recupera los últimos indicadores compatibles
    de un Track anterior si el corte actual todavía no permite calcularlos.
    """
    history_enabled = enabled()
    for row in serialized_rows:
        equivalentes = report["por_sucursal"].get(row["sucursal_canon"], {})
        wh = equivalentes.get("socios_wellhub_eq")
        tp = equivalentes.get("socios_totalpass_eq")
        agg = equivalentes.get("socios_agregadoras_eq")
        ultra = row.get("usuarios_activos_actual")
        m2 = row.get("m2_sin_circulaciones")
        total = Decimal(str(ultra)) + agg if ultra is not None and agg is not None else None
        ocupacion = (
            total / Decimal(str(m2))
            if total is not None and m2 is not None and Decimal(str(m2)) > 0
            else None
        )
        row.update({
            "socios_wellhub_eq": float(wh) if wh is not None else None,
            "socios_totalpass_eq": float(tp) if tp is not None else None,
            "socios_agregadoras_eq": float(agg) if agg is not None else None,
            "socios_totales_eq": float(total) if total is not None else None,
            "ocupacion_total_eq": float(ocupacion) if ocupacion is not None else None,
        })
        if history_enabled:
            cutoff = report.get("fecha_corte")
            compatible = cutoff is not None and row.get("source_business_date_desempeno") == cutoff
            if not compatible:
                total = ocupacion = None
                row["socios_totales_eq"] = row["ocupacion_total_eq"] = None
            row["equivalentes_presentados"] = {
                "socios_wellhub_eq": presented(wh), "socios_totalpass_eq": presented(tp),
                "socios_agregadoras_eq": presented(agg), "socios_totales_eq": presented(total),
            }
            row["equivalentes_decimales"] = {
                "socios_wellhub_eq": str(wh) if wh is not None else None,
                "socios_totalpass_eq": str(tp) if tp is not None else None,
                "socios_agregadoras_eq": str(agg) if agg is not None else None,
                "socios_totales_eq": str(total) if total is not None else None,
            }
            row.update(
                equivalentes_total_corte=cutoff if total is not None else None,
                equivalentes_ocupacion_corte=cutoff if ocupacion is not None else None,
                equivalentes_total_arrastrado=False,
                equivalentes_ocupacion_arrastrada=False,
                equivalentes_ocupacion_numerador=str(total) if ocupacion is not None else None,
                equivalentes_ocupacion_m2=str(m2) if ocupacion is not None else None,
            )
    if history_enabled and allow_last_valid and track_date is not None:
        _restore_last_valid_totals(serialized_rows, track_date)


def _restore_last_valid_totals(rows: list[dict], track_date: date) -> None:
    """Copy valid past values, never add Ultra from a newer cut to old visits.

    Totals and occupation can have independent availability. Preserve the
    exact occupation numerator and denominator for consolidated reporting.
    """
    pending = {
        row["sucursal_canon"]: row for row in rows
        if row["socios_totales_eq"] is None or row["ocupacion_total_eq"] is None
    }
    if not pending:
        return
    for previous in _iter_previous_compatible_rows(track_date, pending):
        for old in previous:
            row = pending.get(old["sucursal_canon"])
            if row is None:
                continue
            if row["socios_totales_eq"] is None and old["socios_totales_eq"] is not None:
                row["socios_totales_eq"] = old["socios_totales_eq"]
                for key in ("equivalentes_presentados", "equivalentes_decimales"):
                    row[key]["socios_totales_eq"] = old[key]["socios_totales_eq"]
                row["equivalentes_total_corte"] = old["equivalentes_total_corte"]
                row["equivalentes_total_arrastrado"] = True
            if row["ocupacion_total_eq"] is None and old["ocupacion_total_eq"] is not None:
                for key in ("ocupacion_total_eq", "equivalentes_ocupacion_corte",
                            "equivalentes_ocupacion_numerador", "equivalentes_ocupacion_m2"):
                    row[key] = old[key]
                row["equivalentes_ocupacion_arrastrada"] = True
            if row["socios_totales_eq"] is not None and row["ocupacion_total_eq"] is not None:
                pending.pop(row["sucursal_canon"])
        if not pending:
            break


def _iter_previous_compatible_rows(track_date: date, pending: dict):
    """Read effective past Track versions, with the same temporal tariff rules.

    Search dates newest first. Load all canonical common provider cuts once
    per visited month, stopping as soon as every requested metric is found.
    Never use future sources or superseded/candidate mart rows directly.
    """
    from app.models.warehouse import TrackDailyMartORM as Mart
    from app.warehouse.services.track_daily_query_version_service import (
        resolve_preferred_track_daily_version,
    )

    dates = Mart.query.with_entities(Mart.track_date).filter(
        Mart.track_date < track_date,
        Mart.track_date >= date(2025, 1, 1),
        Mart.sucursal_canon.in_(list(pending)),
        Mart.usuarios_activos_actual.isnot(None),
        Mart.source_business_date_desempeno.isnot(None),
    ).distinct().order_by(Mart.track_date.desc()).all()
    config = load_config()
    month = None
    bundle = None
    for (day,) in dates:
        if not pending:
            break
        first = day.replace(day=1)
        if first != month:
            bundle = load_equivalent_sources(first, day, all_cutoffs=True)
            month = first
        report = project_equivalents(bundle, config, day)
        cutoff = report["fecha_corte"]
        if not cutoff:
            continue
        eligible = [
            branch for branch in pending
            if report["por_sucursal"].get(branch, {}).get("socios_agregadoras_eq") is not None
        ]
        if not eligible:
            continue
        version = resolve_preferred_track_daily_version(track_date=day)
        if version is None:
            continue
        historical = Mart.query.filter(
            Mart.track_daily_version_id == version.id,
            Mart.sucursal_canon.in_(eligible),
            Mart.source_business_date_desempeno == date.fromisoformat(cutoff),
        ).all()
        previous = [
            dict(sucursal_canon=row.sucursal_canon,
                 usuarios_activos_actual=row.usuarios_activos_actual,
                 m2_sin_circulaciones=row.m2_sin_circulaciones,
                 source_business_date_desempeno=cutoff)
            for row in historical
        ]
        add_equivalentes_to_mart_rows(previous, report)
        yield previous


def load_equivalent_sources(start_date, end_date, *, all_cutoffs=False):
    """Aggregate canonical common cuts in SQL, latest per month by default."""
    bundle = {"warnings": []}
    providers = (
        ("wellhub", IngresosWellhubSnapshotORM, IngresosWellhubSnapshotRowORM, IngresosWellhubSnapshotRowORM.total_checkins_mtd),
        ("totalpass", IngresosTotalpassSnapshotORM, IngresosTotalpassSnapshotRowORM, IngresosTotalpassSnapshotRowORM.usage_count),
    )
    for provider, model, _, _ in providers:
        snapshots = model.query.with_entities(model.id, model.business_date).filter(
            model.business_date >= start_date, model.business_date <= end_date,
            model.snapshot_kind == "daily", model.is_canonical.is_(True), model.row_count_valid > 0,
        ).order_by(model.business_date, model.id.desc()).all()
        by_date = {}
        for snapshot in snapshots:
            if snapshot.business_date in by_date:
                bundle["warnings"].append(dict(code="duplicate_canonical", provider=provider, business_date=snapshot.business_date.isoformat()))
                if has_app_context():
                    current_app.logger.warning("Track: duplicate canonical %s on %s", provider, snapshot.business_date)
            else:
                by_date[snapshot.business_date] = snapshot
        bundle[provider] = dict(snapshots=by_date, visits={})
    common = set(bundle["wellhub"]["snapshots"]) & set(bundle["totalpass"]["snapshots"])
    by_month = {}
    for day in sorted(common):
        by_month[(day.year, day.month)] = day
    cutoffs = common if all_cutoffs else set(by_month.values())
    for provider, _, row_model, column in providers:
        snapshots = {d: s for d, s in bundle[provider]["snapshots"].items() if d in cutoffs}
        ids = [s.id for s in snapshots.values()]
        visits = {sid: {} for sid in ids}
        # A NULL or negative input invalidates the branch aggregate. TotalPass
        # supplies exactly one row per snapshot/branch; duplicates are invalid.
        rows = row_model.query.with_entities(
            row_model.snapshot_id, row_model.sucursal_canon,
            func.count(), func.count(column), func.min(column), func.sum(column),
        ).filter(row_model.snapshot_id.in_(ids)).group_by(
            row_model.snapshot_id, row_model.sucursal_canon,
        ).all() if ids else []
        for sid, branch, total_rows, valid_rows, minimum, total in rows:
            value = None
            if total_rows == valid_rows and minimum is not None and minimum >= 0 and (provider != "totalpass" or total_rows == 1):
                value = Decimal(str(total))
                if not value.is_finite() or value != value.to_integral_value():
                    value = None
            visits[sid][branch] = value
        bundle[provider] = dict(snapshots=snapshots, visits=visits)
    return bundle


def project_equivalents(bundle, config, track_date):
    """Common accumulated snapshot and shared temporal resolver, unrounded."""
    month_start = track_date.replace(day=1)
    dates = {d for d in bundle["wellhub"]["snapshots"] if month_start <= d <= track_date} & set(bundle["totalpass"]["snapshots"])
    if not dates:
        return dict(estado="sin_corte", fecha_corte=None, snapshot_id_wellhub=None,
                    snapshot_id_totalpass=None, por_sucursal={}, config_version=config["version"])
    cutoff = max(dates)
    wh, tp = (bundle[p]["snapshots"][cutoff] for p in ("wellhub", "totalpass"))
    visits = {p: bundle[p]["visits"][s.id] for p, s in (("wellhub", wh), ("totalpass", tp))}
    per_branch = {}
    for branch in visits["wellhub"].keys() | visits["totalpass"].keys():
        values, rules = {}, {}
        for provider in ("wellhub", "totalpass"):
            rule = resolve_factor(config, branch, provider, cutoff)
            count = visits[provider].get(branch)
            rules[provider] = dict(rule, divisor=str(rule["divisor"])) if rule else None
            values[provider] = count / rule["divisor"] if count is not None and rule else None
        complete = all(v is not None for v in values.values())
        per_branch[branch] = dict(
            socios_wellhub_eq=values["wellhub"], socios_totalpass_eq=values["totalpass"],
            socios_agregadoras_eq=sum(values.values(), Decimal(0)) if complete else None,
            estado="sin_configuracion" if any(r is None for r in rules.values()) else "completo" if complete else "parcial" if any(v is not None for v in values.values()) else "sin_datos",
            reglas=rules, estimado=any(r and r["estimated"] for r in rules.values()),
        )
    return dict(estado="completo" if per_branch and all(r["estado"] == "completo" for r in per_branch.values()) else "parcial",
                fecha_corte=cutoff.isoformat(), snapshot_id_wellhub=wh.id, snapshot_id_totalpass=tp.id,
                config_version=config["version"], por_sucursal=per_branch)
