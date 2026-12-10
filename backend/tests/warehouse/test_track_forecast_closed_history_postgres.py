"""Synthetic PostgreSQL coverage of cumulative snapshots and month-end recovery."""
from datetime import date
import os
import uuid

from flask import Flask
import pytest
import sqlalchemy as sa

from app.extensions import db
from app.warehouse.services.track_forecast_service import _build_historical_curve
from app.warehouse.services.track_venta_total_agg_service import (
    aggregate_missing_venta_total_month_closes,
)


@pytest.fixture()
def closed_history_pg():
    url = os.getenv("M3C1_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires isolated PostgreSQL CI URL")
    schema = "forecast_history_" + uuid.uuid4().hex[:17]
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SQLALCHEMY_DATABASE_URI=url,
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"options": f"-csearch_path={schema}"}},
    )
    db.init_app(app)
    try:
        with app.app_context():
            for sql in (
                """CREATE TABLE venta_total_snapshots (
                    id integer PRIMARY KEY, business_date date NOT NULL,
                    captured_at timestamptz NOT NULL, report_type_key text NOT NULL,
                    snapshot_kind text NOT NULL, is_canonical boolean NOT NULL)""",
                """CREATE TABLE track_venta_total_daily_branch_agg (
                    snapshot_id integer NOT NULL, business_month date NOT NULL,
                    sale_date date NOT NULL, day_of_month integer NOT NULL,
                    sucursal_canon text NOT NULL, total numeric NOT NULL,
                    row_count integer, created_at timestamptz, updated_at timestamptz,
                    UNIQUE(snapshot_id, sale_date, sucursal_canon))""",
                """CREATE TABLE venta_total_snapshot_rows (
                    snapshot_id integer, fecha text, sucursal text,
                    total numeric, estatus text)""",
                """CREATE TABLE track_branch_aliases (
                    raw_branch_name text, sucursal_canon text,
                    source_family text, is_active boolean)""",
                """INSERT INTO venta_total_snapshots VALUES
                    (1,'2025-12-10','2025-12-10 12:00Z','venta_total','daily',true),
                    (2,'2025-12-31','2025-12-31 12:00Z','venta_total','daily',true),
                    (3,'2025-12-31','2025-12-31 13:00Z','venta_total','daily',true),
                    (4,'2025-12-31','2025-12-31 14:00Z','venta_total','daily',false),
                    (5,'2024-12-15','2024-12-15 12:00Z','venta_total','daily',true),
                    (6,'2026-12-31','2026-12-31 12:00Z','venta_total','daily',true)""",
                """INSERT INTO track_venta_total_daily_branch_agg
                    (snapshot_id,business_month,sale_date,day_of_month,sucursal_canon,total)
                    VALUES
                    (1,'2025-12-01','2025-12-01',1,'TEST_GYM',900),
                    (2,'2025-12-01','2025-12-01',1,'TEST_GYM',800),
                    (4,'2025-12-01','2025-12-01',1,'TEST_GYM',700),
                    (5,'2024-12-01','2024-12-01',1,'TEST_GYM',600)""",
                """INSERT INTO track_branch_aliases VALUES
                    ('TEST GYM','TEST_GYM','gasca_family',true)""",
                """INSERT INTO venta_total_snapshot_rows VALUES
                    (3,'01-12-25','TEST GYM',100,'ACTIVO'),
                    (3,'20-12-25','TEST GYM',300,'FACTURADO'),
                    (3,'20-12-25','TEST GYM',-20,'ACTIVO'),
                    (3,'01-12-25','TEST GYM',999,'CANCELADO')""",
            ):
                db.session.execute(sa.text(sql))
            db.session.commit()
            yield
            db.session.remove()
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


def test_latest_closure_only_and_recovery_idempotency(closed_history_pg):
    args = dict(target_month=date(2026, 12, 1), cutoff_day=10,
                scope="branch", branch="TEST_GYM")
    assert _build_historical_curve(**args)["historical_months"] == 0

    plan = aggregate_missing_venta_total_month_closes(before_date=date(2026, 12, 31))
    assert plan["status"] == "dry_run"
    assert plan["candidates"] == [{"snapshot_id": 3, "business_date": "2025-12-31"}]
    assert _build_historical_curve(**args)["historical_months"] == 0

    recovered = aggregate_missing_venta_total_month_closes(
        before_date=date(2026, 12, 31), dry_run=False,
    )
    assert recovered["results"][0]["rows_inserted"] == 2
    curve = _build_historical_curve(**args)
    assert curve["historical_months"] == 1
    assert curve["historical_month_total"] == 380
    assert curve["historical_mtd_total"] == 100
    assert curve["historical_progress_pct"] == pytest.approx(100 / 380)
    assert aggregate_missing_venta_total_month_closes(
        before_date=date(2026, 12, 31), dry_run=False,
    )["candidates"] == []
    assert db.session.execute(sa.text(
        "SELECT count(*) FROM track_venta_total_daily_branch_agg"
    )).scalar() == 6

def test_recovery_rejects_unmapped_source_branch(closed_history_pg):
    db.session.execute(sa.text("""
        INSERT INTO venta_total_snapshot_rows VALUES
        (3,'01-12-25','UNMAPPED',200,'ACTIVO')
    """))
    db.session.commit()
    result = aggregate_missing_venta_total_month_closes(
        before_date=date(2026, 12, 31), dry_run=False,
    )
    assert result["status"] == "partial"
    assert result["results"][0]["reason"] == "invalid_source_alias_coverage"
    assert db.session.execute(sa.text(
        "SELECT count(*) FROM track_venta_total_daily_branch_agg WHERE snapshot_id=3"
    )).scalar() == 0
