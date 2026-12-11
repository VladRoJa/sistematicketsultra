"""QA focal de equivalencias: corte común, tarifario, nulos e histórico."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.warehouse.services import track_socios_equivalentes_service as svc


def _snap(snapshot_id: int):
    return SimpleNamespace(id=snapshot_id)


def _sources(monkeypatch, *, wellhub, totalpass, wh_visits, tp_visits):
    def snapshots(model, requested_date):
        if model is svc.IngresosWellhubSnapshotORM:
            return wellhub
        if model is svc.IngresosTotalpassSnapshotORM:
            return totalpass
        raise AssertionError("Fuente no autorizada")

    monkeypatch.setattr(svc, "_snapshots_in_month", snapshots)
    monkeypatch.setattr(svc, "_wellhub_visits", lambda sid: wh_visits[sid])
    monkeypatch.setattr(svc, "_totalpass_visits", lambda sid: tp_visits[sid])


def test_ultimo_corte_comun_no_mezcla_fechas(monkeypatch):
    d8, d10, d11 = date(2026, 11, 8), date(2026, 11, 10), date(2026, 11, 11)
    _sources(
        monkeypatch,
        wellhub={d11: _snap(111), d10: _snap(110), d8: _snap(108)},
        totalpass={d10: _snap(210), d8: _snap(208)},
        wh_visits={110: {"SERRANIA": 200}},
        tp_visits={210: {"SERRANIA": 283}},
    )
    result = svc.socios_equivalentes_por_fecha(date(2026, 11, 12))
    assert result["fecha_corte"] == "2026-11-10"
    assert (result["snapshot_id_wellhub"], result["snapshot_id_totalpass"]) == (110, 210)
    assert result["por_sucursal"]["SERRANIA"]["socios_agregadoras_eq"] == Decimal("48.3")


def test_sin_corte_comun_no_utiliza_un_solo_proveedor(monkeypatch):
    _sources(
        monkeypatch,
        wellhub={date(2026, 6, 3): _snap(3)},
        totalpass={date(2026, 6, 2): _snap(2)},
        wh_visits={},
        tp_visits={},
    )
    result = svc.socios_equivalentes_por_fecha(date(2026, 6, 4))
    assert result["estado"] == "sin_corte"
    assert result["por_sucursal"] == {}


def test_historico_2025_ofrece_wellhub_no_totalpass(monkeypatch):
    # El tabulador 2026 NO puede aplicarse a enero de 2025.
    _sources(
        monkeypatch,
        wellhub={date(2025, 1, 31): _snap(8)},
        totalpass={date(2025, 1, 31): _snap(9)},
        wh_visits={8: {"VILLA_VERDE": 99}},
        tp_visits={},
    )
    result = svc.socios_equivalentes_por_fecha(date(2025, 1, 31))
    assert result["estado"] == "parcial_tarifa_historica"
    assert result["snapshot_id_totalpass"] is None
    branch = result["por_sucursal"]["VILLA_VERDE"]
    assert branch["socios_wellhub_eq"] == Decimal("9.9")
    assert branch["socios_totalpass_eq"] is None
    assert branch["socios_agregadoras_eq"] is None


def test_26_sucursales_reproducen_totalpass_11_noviembre(monkeypatch):
    tp = {
        "AZAHARES_CUL": 367, "CARROUSEL_TJ": 233,
        "INDEPENDENCIA": 139, "INSURGENTES": 864,
        "IXTAPALUCA": 340, "LOMA_BONITA": 104,
        "METEPEC": 1208, "MISION_ENS": 228,
        "PABELLON_RTO": 54, "PAPALOTE_TJ": 147,
        "PASEO_2000": 169, "PASEO_LA_PAZ": 89,
        "SALTILLO_VILLALTA": 802, "SAN_ISIDRO_CUL": 329,
        "SAN_LUIS": 90, "SANTA_FE": 144,
        "SEND_CHIH": 252, "SEND_CUL": 461,
        "SEND_MXL": 266, "SEND_SALTILLO": 316,
        "SERRANIA": 283, "STA_CATARINA": 455,
        "TEC_MXL": 122, "TLALNEPANTLA": 564,
        "VILLAS_DEL_REY": 84, "VILLA_VERDE": 106,
    }
    assert len(tp) == 26 and sum(tp.values()) == 8216
    # Fixture sintética de Wellhub con 10,792 visitas para validar total.
    wh = {branch: 0 for branch in tp}
    wh["AZAHARES_CUL"] = 10792
    _sources(
        monkeypatch,
        wellhub={date(2026, 11, 11): _snap(209)},
        totalpass={date(2026, 11, 11): _snap(209)},
        wh_visits={209: wh},
        tp_visits={209: tp},
    )
    result = svc.socios_equivalentes_por_fecha(date(2026, 11, 12))
    values = result["por_sucursal"]
    tp_total = sum((r["socios_totalpass_eq"] for r in values.values()), Decimal(0))
    general = sum((r["socios_agregadoras_eq"] for r in values.values()), Decimal(0))
    # Decimal(1/12) es periódico: sumas por sucursal pueden diferir en la
    # última cifra de precisión del contexto, sin alterar el resultado útil.
    expected_tp = Decimal(8216 - 1136) / 10 + Decimal(1136) / 12
    assert abs(tp_total - expected_tp) < Decimal("0.0000001")
    assert general.quantize(Decimal("0.1")) == Decimal("1881.9")
    assert values["SERRANIA"]["socios_totalpass_eq"] == Decimal("28.3")
    assert values["SALTILLO_VILLALTA"]["socios_totalpass_eq"] == Decimal("80.2")


def test_fila_faltante_no_equivale_a_cero(monkeypatch):
    _sources(
        monkeypatch,
        wellhub={date(2026, 6, 30): _snap(10)},
        totalpass={date(2026, 6, 30): _snap(11)},
        wh_visits={10: {"VILLA_VERDE": 0, "SERRANIA": 50}},
        tp_visits={11: {"VILLA_VERDE": 0}},
    )
    report = svc.socios_equivalentes_por_fecha(date(2026, 6, 30))
    assert report["por_sucursal"]["VILLA_VERDE"]["socios_agregadoras_eq"] == 0
    assert report["por_sucursal"]["SERRANIA"]["socios_agregadoras_eq"] is None
    rows = [
        {"sucursal_canon": "VILLA_VERDE", "usuarios_activos_actual": 1237, "m2_sin_circulaciones": 810},
        {"sucursal_canon": "SERRANIA", "usuarios_activos_actual": 300, "m2_sin_circulaciones": 500},
    ]
    svc.add_equivalentes_to_mart_rows(rows, report)
    assert rows[0]["socios_totales_eq"] == 1237
    assert rows[0]["ocupacion_total_eq"] == float(Decimal(1237) / 810)
    assert rows[1]["socios_totales_eq"] is None
    assert rows[1]["ocupacion_total_eq"] is None


def test_mes_sin_snapshots_no_muestra_cero(monkeypatch):
    _sources(monkeypatch, wellhub={}, totalpass={}, wh_visits={}, tp_visits={})
    report = svc.socios_equivalentes_por_fecha(date(2026, 8, 1))
    rows = [{"sucursal_canon": "SERRANIA", "usuarios_activos_actual": 200, "m2_sin_circulaciones": 600}]
    svc.add_equivalentes_to_mart_rows(rows, report)
    assert report["estado"] == "sin_corte"
    assert rows[0]["socios_wellhub_eq"] is None
    assert rows[0]["socios_totalpass_eq"] is None
    assert rows[0]["socios_totales_eq"] is None


def _temporal_report(cutoff, branches, *, wh="20.25", tp="10.25"):
    return {
        "fecha_corte": cutoff,
        "por_sucursal": {
            branch: {
                "socios_wellhub_eq": Decimal(wh),
                "socios_totalpass_eq": Decimal(tp),
                "socios_agregadoras_eq": Decimal(wh) + Decimal(tp),
            }
            for branch in branches
        },
    }


def _mart(branch, cutoff, ultra, m2):
    return dict(sucursal_canon=branch, source_business_date_desempeno=cutoff,
                usuarios_activos_actual=ultra, m2_sin_circulaciones=m2)


def test_preview_carries_last_compatible_total_and_occupation_not_current_ultra(monkeypatch):
    monkeypatch.setattr(svc, "enabled", lambda: True)
    old_report = _temporal_report("2026-12-10", ["A"])
    old = [_mart("A", "2026-12-10", 1100, 500)]
    svc.add_equivalentes_to_mart_rows(old, old_report)

    def previous(day, pending):
        assert day == date(2026, 12, 11)
        assert list(pending) == ["A"]
        yield old
        pytest.fail("Should stop after finding both indicators")

    monkeypatch.setattr(svc, "_iter_previous_compatible_rows", previous)
    rows = [_mart("A", "2026-12-11", 1200, 900)]
    svc.add_equivalentes_to_mart_rows(rows, old_report, track_date=date(2026, 12, 11),
                                    allow_last_valid=True)
    row = rows[0]
    assert row["usuarios_activos_actual"] == 1200
    assert row["socios_agregadoras_eq"] == 30.5
    assert row["socios_totales_eq"] == 1130.5
    assert row["equivalentes_presentados"]["socios_totales_eq"] == 1130
    assert row["equivalentes_decimales"]["socios_totales_eq"] == "1130.50"
    assert row["ocupacion_total_eq"] == float(Decimal("1130.50") / 500)
    assert row["equivalentes_ocupacion_m2"] == "500"
    assert row["equivalentes_total_corte"] == row["equivalentes_ocupacion_corte"] == "2026-12-10"
    assert row["equivalentes_total_arrastrado"] is True
    assert row["equivalentes_ocupacion_arrastrada"] is True


def test_fresh_cut_replaces_old_value_without_historical_lookup(monkeypatch):
    monkeypatch.setattr(svc, "enabled", lambda: True)

    def forbidden(*args):
        pytest.fail("Complete current cut must not query history")

    monkeypatch.setattr(svc, "_iter_previous_compatible_rows", forbidden)
    rows = [_mart("A", "2026-12-11", 1200, 900)]
    svc.add_equivalentes_to_mart_rows(
        rows, _temporal_report("2026-12-11", ["A"], wh="22", tp="11"),
        track_date=date(2026, 12, 11), allow_last_valid=True,
    )
    assert rows[0]["socios_totales_eq"] == 1233
    assert rows[0]["equivalentes_total_corte"] == "2026-12-11"
    assert rows[0]["equivalentes_total_arrastrado"] is False


def test_official_mismatch_stays_null_and_legacy_flag_is_unchanged(monkeypatch):
    monkeypatch.setattr(svc, "enabled", lambda: True)

    def forbidden(*args):
        pytest.fail("Official close must not query history")

    monkeypatch.setattr(svc, "_iter_previous_compatible_rows", forbidden)
    report = _temporal_report("2026-12-10", ["A"])
    rows = [_mart("A", "2026-12-11", 1200, 900)]
    svc.add_equivalentes_to_mart_rows(rows, report, track_date=date(2026, 12, 11))
    assert rows[0]["socios_totales_eq"] is None
    assert rows[0]["ocupacion_total_eq"] is None
    monkeypatch.setattr(svc, "enabled", lambda: False)
    svc.add_equivalentes_to_mart_rows(rows, report, track_date=date(2026, 12, 11),
                                    allow_last_valid=True)
    assert rows[0]["socios_totales_eq"] == 1230.5


def test_preview_can_carry_across_month_but_never_invent_missing_values(monkeypatch):
    monkeypatch.setattr(svc, "enabled", lambda: True)
    old_report = _temporal_report("2026-11-30", ["A", "B"], wh="0", tp="0")
    old = [_mart("A", "2026-11-30", 0, 500),
           _mart("B", "2026-11-30", 200, None)]
    svc.add_equivalentes_to_mart_rows(old, old_report)
    monkeypatch.setattr(svc, "_iter_previous_compatible_rows", lambda *args: iter([old]))
    rows = [_mart(branch, "2026-12-01", 500, 600) for branch in ("A", "B", "C")]
    svc.add_equivalentes_to_mart_rows(
        rows, {"fecha_corte": None, "por_sucursal": {}},
        track_date=date(2026, 12, 1), allow_last_valid=True,
    )
    a, b, c = rows
    assert a["socios_totales_eq"] == 0
    assert a["ocupacion_total_eq"] == 0
    assert a["equivalentes_total_corte"] == "2026-11-30"
    assert b["socios_totales_eq"] == 200
    assert b["ocupacion_total_eq"] is None
    assert c["socios_totales_eq"] is None and c["ocupacion_total_eq"] is None
    assert c["equivalentes_total_arrastrado"] is False


def test_independent_occupation_recovery_does_not_replace_a_new_valid_total(monkeypatch):
    monkeypatch.setattr(svc, "enabled", lambda: True)
    old = [_mart("A", "2026-12-10", 100, 200)]
    svc.add_equivalentes_to_mart_rows(old, _temporal_report("2026-12-10", ["A"]))
    monkeypatch.setattr(svc, "_iter_previous_compatible_rows", lambda *args: iter([old]))
    rows = [_mart("A", "2026-12-11", 150, None)]
    svc.add_equivalentes_to_mart_rows(
        rows, _temporal_report("2026-12-11", ["A"]),
        track_date=date(2026, 12, 11), allow_last_valid=True,
    )
    row = rows[0]
    assert row["socios_totales_eq"] == 180.5
    assert row["equivalentes_total_corte"] == "2026-12-11"
    assert row["equivalentes_total_arrastrado"] is False
    assert row["ocupacion_total_eq"] == float(Decimal("130.5") / 200)
    assert row["equivalentes_ocupacion_corte"] == "2026-12-10"
    assert row["equivalentes_ocupacion_arrastrada"] is True


def test_previous_lookup_uses_effective_versions_and_never_future_or_candidate_rows(monkeypatch):
    from sqlalchemy import Column, Date, Integer, String, create_engine
    from sqlalchemy.orm import declarative_base, sessionmaker
    from app.models import warehouse
    from app.warehouse.services import track_daily_query_version_service as versions

    base = declarative_base()

    class Mart(base):
        __tablename__ = "synthetic_mart"
        id = Column(Integer, primary_key=True)
        track_daily_version_id = Column(Integer, nullable=False)
        track_date = Column(Date, nullable=False)
        sucursal_canon = Column(String, nullable=False)
        usuarios_activos_actual = Column(Integer)
        m2_sin_circulaciones = Column(Integer)
        source_business_date_desempeno = Column(Date)

    engine = create_engine("sqlite://")
    base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        d8, d9, d10, d11, d12 = (date(2026, 12, n) for n in (8, 9, 10, 11, 12))
        session.add_all([
            Mart(track_daily_version_id=999, track_date=d10, sucursal_canon="A",
                 usuarios_activos_actual=9999, m2_sin_circulaciones=100,
                 source_business_date_desempeno=d10),
            Mart(track_daily_version_id=10, track_date=d10, sucursal_canon="A",
                 usuarios_activos_actual=1000, m2_sin_circulaciones=500,
                 source_business_date_desempeno=d8),
            Mart(track_daily_version_id=9, track_date=d9, sucursal_canon="A",
                 usuarios_activos_actual=900, m2_sin_circulaciones=400,
                 source_business_date_desempeno=d9),
            Mart(track_daily_version_id=12, track_date=d12, sucursal_canon="A",
                 usuarios_activos_actual=12000, m2_sin_circulaciones=100,
                 source_business_date_desempeno=d12),
        ])
        session.commit()
        Mart.query = session.query(Mart)
        monkeypatch.setattr(warehouse, "TrackDailyMartORM", Mart)
        monkeypatch.setattr(svc, "enabled", lambda: True)
        monkeypatch.setattr(svc, "load_config", lambda: dict(version=1))
        monkeypatch.setattr(svc, "resolve_factor", lambda *args: dict(divisor=Decimal(10), estimated=False))

        loaded = []
        def bundle(start, end, *, all_cutoffs):
            loaded.append((start, end, all_cutoffs))
            return {
                provider: dict(snapshots={d9: _snap(9), d10: _snap(10)},
                               visits={9: {"A": Decimal(100)}, 10: {"A": Decimal(200)}})
                for provider in ("wellhub", "totalpass")
            }

        monkeypatch.setattr(svc, "load_equivalent_sources", bundle)
        resolved = []
        def resolve(*, track_date):
            resolved.append(track_date)
            return SimpleNamespace(id=track_date.day)

        monkeypatch.setattr(versions, "resolve_preferred_track_daily_version", resolve)
        rows = [_mart("A", "2026-12-11", 1100, 600)]
        svc.add_equivalentes_to_mart_rows(rows, _temporal_report("2026-12-10", ["A"]),
                                        track_date=d11, allow_last_valid=True)
        assert resolved == [d10, d9]
        assert loaded == [(date(2026, 12, 1), d10, True)]
        assert rows[0]["socios_totales_eq"] == 920
        assert rows[0]["equivalentes_total_corte"] == "2026-12-09"
        assert rows[0]["ocupacion_total_eq"] == 2.3
    finally:
        session.close()
        engine.dispose()
