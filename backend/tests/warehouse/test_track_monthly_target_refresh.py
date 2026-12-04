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



def test_republish_closed_version_uses_immutable_successor(monkeypatch):
    """One synthetic closed day: old mart stays untouched, no Gasca is called."""
    old = _original_mart()
    old.track_daily_version_id = 5563
    closed = SimpleNamespace(id=5563, version_type="cierre_canonico", base_version_id=5550)
    copied = []
    replaced_calls = []
    captured = []
    completed = []

    class FakeQuery:
        def __init__(self, rows):
            self.rows = rows

        def filter(self, *args, **kwargs):
            return self

        def filter_by(self, **kwargs):
            return self

        def order_by(self, *args):
            return self

        def all(self):
            return self.rows

    class FakeSession:
        def flush(self):
            pass

        def add_all(self, rows):
            copied.extend(rows)

    fake_queries = [
        (refresh.TrackDailyVersionORM, FakeQuery([closed])),
        (refresh.TrackDailyMartORM, FakeQuery([old])),
        (
            refresh.TrackBranchCatalogORM,
            FakeQuery([SimpleNamespace(sucursal_canon="VILLAS_DEL_REY", sucursal_id=8)]),
        ),
    ]
    # Flask-SQLAlchemy's inherited .query descriptor needs an app context
    # when accessed by monkeypatch. Shadow it directly, then restore safely.
    originals = [(model, model.__dict__.get("query")) for model, _ in fake_queries]
    for model, fake in fake_queries:
        setattr(model, "query", fake)
    try:
        monkeypatch.setattr(refresh, "db", SimpleNamespace(session=FakeSession()))
        monkeypatch.setattr(
            refresh,
            "get_current_track_daily_version",
            lambda **kwargs: SimpleNamespace(id=5550, status="success"),
        )

        def replace(**kwargs):
            replaced_calls.append(kwargs)
            return SimpleNamespace(id=5663)

        monkeypatch.setattr(refresh, "replace_current_track_daily_version", replace)
        monkeypatch.setattr(
            refresh, "capture_roster_for_version", lambda **kwargs: captured.append(kwargs)
        )
        monkeypatch.setattr(
            refresh, "mark_track_daily_version_success", lambda **kwargs: completed.append(kwargs)
        )

        result = refresh._republish_date(
            track_date=date(2026, 12, 1),
            target_month=date(2026, 12, 1),
            targets=_targets(),
            job_id=3,
            generation=2,
        )
        assert result["versions_republished"] == 1
        assert result["rows_copied"] == 1
        assert old.meta_faycgo_mes is None
        assert old.track_daily_version_id == 5563
        assert copied[0].track_daily_version_id == 5663
        assert copied[0].ingreso_real_total_mtd == old.ingreso_real_total_mtd
        assert copied[0].source_snapshot_id_ingresos == old.source_snapshot_id_ingresos
        assert replaced_calls[0]["version_type"] == "cierre_canonico"
        assert replaced_calls[0]["base_version_id"] == 5550
        assert replaced_calls[0]["trigger_source"] == "monthly_targets_publication"
        assert captured[0]["version_id"] == 5663
        assert completed[0]["version_id"] == 5663
    finally:
        for model, original in originals:
            if original is None:
                delattr(model, "query")
            else:
                setattr(model, "query", original)



def test_postgres_migration_seed_and_generation_coalescing():
    """Isolated PostgreSQL validates real upsert + in-flight revision semantics."""
    import importlib.util
    import os
    from datetime import datetime
    from pathlib import Path
    from zoneinfo import ZoneInfo

    import sqlalchemy as sa
    from flask import Flask
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.extensions import db

    url = os.getenv("TRACK_TARGETS_REFRESH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires explicitly isolated PostgreSQL URL")

    migration_path = (
        Path(__file__).resolve().parents[2]
        / "migrations/versions/trgm120426_track_target_refresh_jobs.py"
    )
    spec = importlib.util.spec_from_file_location("track_targets_refresh_migration", migration_path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    month = datetime.now(ZoneInfo("America/Tijuana")).date().replace(day=1)
    engine = sa.create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("""
                CREATE TABLE track_monthly_targets (
                    target_month DATE NOT NULL, is_active BOOLEAN NOT NULL
                )
            """)
            conn.exec_driver_sql("""
                CREATE TABLE track_daily_versions (
                    id BIGINT PRIMARY KEY, is_current BOOLEAN NOT NULL,
                    status TEXT NOT NULL, version_type TEXT NOT NULL
                )
            """)
            conn.exec_driver_sql("""
                CREATE TABLE track_daily_mart (
                    track_daily_version_id BIGINT,
                    target_month DATE,
                    meta_faycgo_mes NUMERIC
                )
            """)
            conn.execute(sa.text("""
                INSERT INTO track_monthly_targets VALUES (:month, TRUE)
            """), {"month": month})
            conn.exec_driver_sql("""
                INSERT INTO track_daily_versions
                    (id, is_current, status, version_type)
                VALUES (1, TRUE, 'success', 'cierre_canonico')
            """)
            conn.execute(sa.text("""
                INSERT INTO track_daily_mart
                    (track_daily_version_id, target_month, meta_faycgo_mes)
                VALUES (1, :month, NULL)
            """), {"month": month})
            migration.op = Operations(MigrationContext.configure(conn))
            migration.upgrade()
            assert conn.execute(sa.text("""
                SELECT desired_generation, status
                FROM track_monthly_targets_refresh_jobs
            """)).one() == (1, "pending")

        app = Flask("track_target_refresh_pg_test")
        app.config["SQLALCHEMY_DATABASE_URI"] = url
        db.init_app(app)
        with app.app_context():
            refresh.enqueue_monthly_targets_refresh(target_month=month)
            refresh.enqueue_monthly_targets_refresh(target_month=month)
            db.session.commit()
            row = db.session.execute(sa.text("""
                SELECT desired_generation, status
                FROM track_monthly_targets_refresh_jobs
            """)).one()
            assert row == (3, "pending")

            db.session.execute(sa.text("""
                UPDATE track_monthly_targets_refresh_jobs
                   SET status = 'running', processing_generation = 3
            """))
            refresh.enqueue_monthly_targets_refresh(target_month=month)
            db.session.commit()
            row = db.session.execute(sa.text("""
                SELECT desired_generation, processing_generation, status
                FROM track_monthly_targets_refresh_jobs
            """)).one()
            assert row == (4, 3, "running")
            db.session.remove()
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS track_monthly_targets_refresh_jobs CASCADE")
            conn.exec_driver_sql("DROP TABLE IF EXISTS track_daily_mart CASCADE")
            conn.exec_driver_sql("DROP TABLE IF EXISTS track_daily_versions CASCADE")
            conn.exec_driver_sql("DROP TABLE IF EXISTS track_monthly_targets CASCADE")
        engine.dispose()
