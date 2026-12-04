"""La republicación mensual no modifica cifras reales ni consulta Gasca."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
import inspect

import pytest

from app.models.warehouse import TrackDailyMartORM, TrackMonthlyTargetsRefreshJobORM
from app.warehouse.services import track_monthly_target_refresh_service as refresh


def _original_mart():
    return TrackDailyMartORM(
        track_date=date(2026, 12, 1),
        generation_mode="official_closed_day",
        sucursal_canon="VILLAS_DEL_REY",
        target_month=date(2026, 12, 1),
        meta_faycgo_mes=None,
        ingreso_real_base_mtd=Decimal("10000.25"),
        ingreso_real_agregadora_mtd=Decimal("500.10"),
        ingreso_real_total_mtd=Decimal("10500.35"),
        ingreso_real_mtd=Decimal("10500.35"),
        venta_tienda_real_mtd=Decimal("300.50"),
        usuarios_activos_actual=321,
        clientes_nuevos_real_mtd=12,
        reactivaciones_real_mtd=8,
        bajas_reales_mtd=3,
        nuevos_domiciliados_real_mtd=4,
        source_snapshot_id_ingresos=91,
        source_snapshot_id_desempeno=92,
        source_snapshot_id_nuevos=93,
        source_snapshot_id_domiciliados=94,
        source_snapshot_id_tienda=95,
    )


def _targets():
    return {
        "VILLAS_DEL_REY": SimpleNamespace(
            m2_sin_circulaciones=Decimal("111.00"),
            usuarios_inicio_mes=300,
            proyeccion_usuarios_cierre_mes=350,
            meta_faycgo_mes=Decimal("120000.00"),
            meta_clientes_nuevos_mes=20,
            meta_reactivaciones_mes=15,
            meta_bajas_mes=9,
            meta_nuevos_domiciliados_mes=10,
            meta_arpu_mes=Decimal("550.00"),
            meta_venta_tienda_mes=Decimal("12000.00"),
        )
    }


def test_copy_changes_only_targets_preserves_financial_values_and_lineage():
    old = _original_mart()
    targets = _targets()
    replacement = refresh._copy_mart_row(
        old,
        version_id=800,
        target_month=date(2026, 12, 1),
        targets=targets,
    )

    assert replacement.track_daily_version_id == 800
    assert replacement.meta_faycgo_mes == Decimal("120000.00")
    assert replacement.meta_arpu_mes == Decimal("550.00")
    assert old.meta_faycgo_mes is None

    for name in (
        "ingreso_real_base_mtd",
        "ingreso_real_agregadora_mtd",
        "ingreso_real_total_mtd",
        "ingreso_real_mtd",
        "venta_tienda_real_mtd",
        "usuarios_activos_actual",
        "clientes_nuevos_real_mtd",
        "reactivaciones_real_mtd",
        "bajas_reales_mtd",
        "nuevos_domiciliados_real_mtd",
        "source_snapshot_id_ingresos",
        "source_snapshot_id_desempeno",
        "source_snapshot_id_nuevos",
        "source_snapshot_id_domiciliados",
        "source_snapshot_id_tienda",
    ):
        assert getattr(replacement, name) == getattr(old, name)


def test_diff_is_idempotent_and_targets_only():
    original = _original_mart()
    values = refresh._target_values(original, _targets())
    assert refresh._needs_refresh(original, date(2026, 12, 1), values)
    replica = refresh._copy_mart_row(
        original, version_id=900, target_month=date(2026, 12, 1), targets=_targets()
    )
    assert not refresh._needs_refresh(replica, date(2026, 12, 1), values)


def test_missing_branch_clears_stale_targets_without_touching_reals():
    original = _original_mart()
    original.meta_faycgo_mes = Decimal("12000.00")
    replica = refresh._copy_mart_row(
        original, version_id=900, target_month=date(2026, 12, 1), targets={}
    )
    assert replica.meta_faycgo_mes is None
    assert replica.ingreso_real_total_mtd == original.ingreso_real_total_mtd


def test_month_normalized_and_excludes_datetime():
    assert refresh._month(date(2026, 2, 19)) == date(2026, 2, 1)
    with pytest.raises(ValueError):
        refresh._month("2026-02-01")


def test_queue_contract_and_no_gasca_dependency():
    fields = TrackMonthlyTargetsRefreshJobORM.__table__.columns
    assert {"desired_generation", "processing_generation", "status", "next_retry_at"} <= set(fields.keys())
    source = inspect.getsource(refresh)
    assert "run_gasca_report_job" not in source
    assert "refresh_track_source_ingresos_daily_for_date" not in source
    assert "replace_current_track_daily_version(" in source
    assert "capture_roster_for_version(" in source
