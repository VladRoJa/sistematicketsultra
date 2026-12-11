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
    assert "capture_roster_for_version(" not in source



def test_postgres_republish_all_month_versions_and_defer_running():
    """Actual PostgreSQL writes, historical/preview resolver and idempotence."""
    import os
    from datetime import datetime, timedelta, timezone
    from zoneinfo import ZoneInfo
    import sqlalchemy as sa
    from flask import Flask
    from app.extensions import db
    from app.models.warehouse import TrackDailyVersionORM, TrackMonthlyTargetORM
    from app.warehouse.services.track_daily_version_service import create_track_daily_version
    from app.warehouse.services.track_daily_query_version_service import resolve_effective_track_daily_version

    url = os.getenv("TRACK_TARGETS_REFRESH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires explicitly isolated PostgreSQL URL")

    today = datetime.now(ZoneInfo("America/Tijuana")).date()
    month = today.replace(day=1)
    past = today - timedelta(days=1)
    past_month = past.replace(day=1)
    engine = sa.create_engine(url)
    # This test uses its own schema; never drop tables belonging to another test.
    schema = "track_target_refresh_integration"
    test_url = sa.engine.make_url(url).update_query_dict(
        {"options": "-csearch_path=" + schema}
    )
    test_engine = sa.create_engine(test_url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA " + schema)
        with test_engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE track_branch_catalog (sucursal_canon TEXT PRIMARY KEY)")
            conn.exec_driver_sql("INSERT INTO track_branch_catalog VALUES ('VILLAS_DEL_REY')")
            TrackDailyVersionORM.__table__.create(conn)
            conn.exec_driver_sql("""
                CREATE UNIQUE INDEX uq_track_daily_versions_current_per_day_type
                ON track_daily_versions (track_date, version_type) WHERE is_current = true
            """)
            TrackDailyMartORM.__table__.create(conn)
            TrackMonthlyTargetORM.__table__.create(conn)
            TrackMonthlyTargetsRefreshJobORM.__table__.create(conn)

        app = Flask("track_target_refresh_integration")
        app.config["SQLALCHEMY_DATABASE_URI"] = test_url.render_as_string(hide_password=False)
        db.init_app(app)
        with app.app_context():
            def make_version(day, kind, real, base=None):
                version = create_track_daily_version(
                    track_date=day, version_type=kind, status="success",
                    generated_at_utc=datetime.now(timezone.utc),
                    base_version_id=base, trigger_source="test_original",
                )
                row = _original_mart()
                row.track_date = day
                row.target_month = day.replace(day=1)
                row.generation_mode = "manual_preview" if kind == "preview_operativo" else "official_closed_day"
                row.track_daily_version_id = version.id
                row.ingreso_real_total_mtd = Decimal(real)
                db.session.add(row)
                db.session.flush()
                return version.id, row.id

            base_id, base_row = make_version(past, "base_nocturna_canonica", "10000.00")
            close_id, close_row = make_version(past, "cierre_canonico", "10500.35", base_id)
            preview_id, preview_row = make_version(today, "preview_operativo", "25000.25")
            # A manual reclose already queued must remain untouched.
            pending = create_track_daily_version(
                track_date=past, version_type="cierre_canonico", status="pending",
                base_version_id=base_id, replaces_version_id=close_id,
                is_current=False, trigger_source="test_pending",
            )
            pending_id = pending.id
            for target_month in {month, past_month}:
                db.session.add(TrackMonthlyTargetORM(
                    target_month=target_month, sucursal_canon="VILLAS_DEL_REY",
                    **vars(_targets()["VILLAS_DEL_REY"]), is_active=True,
                ))
            refresh.enqueue_monthly_targets_refresh(target_month=past_month)
            db.session.commit()

            first = refresh.process_next_monthly_targets_refresh()
            assert first["status"] == "deferred"
            assert first["dates_deferred"] == 1
            assert db.session.get(TrackDailyVersionORM, pending_id).status == "pending"
            assert db.session.get(TrackDailyVersionORM, close_id).is_current

            # Simulate the already queued job completing independently (no external service).
            db.session.get(TrackDailyVersionORM, pending_id).status = "failed"
            refresh.enqueue_monthly_targets_refresh(target_month=past_month)
            db.session.commit()
            second = refresh.process_next_monthly_targets_refresh()
            assert second["status"] == "completed"

            if month != past_month:
                refresh.enqueue_monthly_targets_refresh(target_month=month)
                db.session.commit()
                assert refresh.process_next_monthly_targets_refresh()["status"] == "completed"

            for day, mode, original_id, original_row_id in (
                (past, "official_closed_day", close_id, close_row),
                (today, "manual_preview", preview_id, preview_row),
            ):
                version = resolve_effective_track_daily_version(
                    track_date=day, generation_mode=mode, today=today,
                )
                assert version is not None and version.id != original_id
                row = TrackDailyMartORM.query.filter_by(track_daily_version_id=version.id).one()
                old = db.session.get(TrackDailyMartORM, original_row_id)
                assert old.meta_faycgo_mes is None
                assert row.meta_faycgo_mes == Decimal("120000.00")
                assert row.ingreso_real_total_mtd == old.ingreso_real_total_mtd
                assert row.source_snapshot_id_ingresos == old.source_snapshot_id_ingresos
                assert version.replaces_version_id == original_id
                assert version.income_forecast_origin_version_id == original_id
                if original_id == close_id:
                    assert version.base_version_id == base_id

            count = TrackDailyVersionORM.query.count()
            refresh.enqueue_monthly_targets_refresh(target_month=past_month)
            db.session.commit()
            assert refresh.process_next_monthly_targets_refresh()["versions_republished"] == 0
            assert TrackDailyVersionORM.query.count() == count
            db.session.remove()
    finally:
        test_engine.dispose()
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA IF EXISTS " + schema + " CASCADE")
        engine.dispose()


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
