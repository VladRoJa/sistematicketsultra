"""Database contract for read-only churn preview, synthetic data only."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timezone
import os
import uuid

import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.models.warehouse import (
    SociosActivosSnapshotORM as ActiveSnapshot,
    SociosActivosSnapshotRowORM as ActiveRow,
    SociosVencidosSnapshotORM as ExpiredSnapshot,
    SociosVencidosCarteraORM as Episode,
)
from app.models.marketing import MarketingCampaignV2BlacklistORM as Blacklist
from app.services.marketing_churn_preview_service import ChurnPreviewError, preview_monthly_churn

TODAY = date(2026, 11, 30)
END = date(2026, 11, 29)
PRIOR = date(2026, 10, 31)
NOW = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)


@contextmanager
def synthetic_session(url="sqlite:///:memory:"):
    parsed = make_url(url)
    is_pg = parsed.drivername.startswith("postgresql")
    if is_pg and (parsed.host not in {"localhost", "127.0.0.1"} or parsed.database != "churn_preview_ci"):
        raise AssertionError("Refusing non-isolated PostgreSQL connection")
    if not is_pg and url != "sqlite:///:memory:":
        raise AssertionError("Only an in-memory SQLite database is supported locally")
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                if is_pg:
                    assert int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000 == 16
                    schema = "churn_" + uuid.uuid4().hex
                    conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                    conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                else:
                    # Existing identity resolver uses PostgreSQL btrim.
                    conn.connection.driver_connection.create_function(
                        "btrim", 1, lambda v: v.strip() if v is not None else None, deterministic=True
                    )
                conn.exec_driver_sql("CREATE TABLE warehouse_uploads (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql("INSERT INTO warehouse_uploads VALUES (1),(2),(3),(4)")
                for model in (ActiveSnapshot, ActiveRow, ExpiredSnapshot, Episode, Blacklist):
                    model.__table__.create(conn)
                with Session(bind=conn, autoflush=False) as session:
                    yield session
            finally:
                transaction.rollback()
    finally:
        engine.dispose()


def seed(session):
    def put(model, **values):
        session.execute(sa.insert(model.__table__).values(**values))

    for ident, day, canonical, count in [(1, PRIOR, True, 2), (2, TODAY, True, 2), (4, PRIOR, False, 1)]:
        put(ActiveSnapshot, id=ident, warehouse_upload_id=ident, report_type_key="socios_activos",
            cutoff_date=day, captured_at=NOW, snapshot_kind="daily", is_canonical=canonical,
            row_count_valid=count, row_count_detected=count, row_count_rejected=0,
            created_at=NOW, updated_at=NOW)

    for ident, snap, member, branch, tariff, kpi in [
        (1,1,"9001","A","MENSUAL",True),
        (2,1,"9002","A","REWARDS",False),
        (3,2,"1003","B","MENSUAL",True),  # recovered even with changed branch and PIN
        (4,2,"9003","A","MENSUAL",True),
        (5,4,"9004","A","MENSUAL",False), # noncanonical conflicting source
    ]:
        put(ActiveRow, id=ident, snapshot_id=snap, row_index=ident, id_socio=member,
            pin=str(90000+ident), nombre="Synthetic", sucursal_raw=branch, tarifa=tariff,
            fecha_vencimiento_local=datetime(2026,12,31), fecha_vencimiento_date=date(2026,12,31),
            aplica_kpi_raw="Si" if kpi else "No", aplica_kpi=kpi,
            row_hash="a"*64, created_at=NOW, updated_at=NOW)

    put(ExpiredSnapshot, id=3, warehouse_upload_id=3, report_type_key="socios_vencidos",
        date_from=TODAY.replace(day=1), date_to=END, captured_at=NOW,
        row_count_detected=8, row_count_valid=8, row_count_rejected=0,
        row_storage_mode="CARTERA_ONLY", cartera_inserted_count=8,
        cartera_updated_count=0, cartera_existing_count=0, created_at=NOW, updated_at=NOW)

    for ident, tariff, debt, member, phone in [
        (1,"MENSUAL",0,"1001","6861000001"),
        (2,"MENSUAL",100,"1002","6861000002"),
        (3,"MENSUAL",0,"1003","6861000003"),
        (4,"REWARDS",0,"1004","6861000004"),
        (5,"MENSUAL",0,None,"6861000005"),
        (6,"MENSUAL",0,"1006","6861000006"),
        (7,"MENSUAL",0,"1007","6861000007"),
        (8,"MENSUAL",0,"1008","526861000007"),
    ]:
        put(Episode, id=ident, sucursal_raw="A", sucursal_key="A", pin=str(ident),
            id_socio=member, nombre="Synthetic", edad_status="MISSING",
            fecha_vencimiento_local=datetime(2026,11,29), fecha_vencimiento_date=END,
            tarifa=tariff, telefono_raw=phone, telefono_digits=phone, adeudo=debt,
            row_hash="b"*64, first_seen_at=NOW, last_seen_at=NOW,
            first_source_snapshot_id=3, last_source_snapshot_id=3)
    put(Blacklist, id=1, phone_mx10="6861000006", created_at=NOW)


def check_preview(url="sqlite:///:memory:"):
    with synthetic_session(url) as session:
        seed(session)
        result = preview_monthly_churn(business_date=TODAY, date_to=END, session=session)
        assert result["sources"]["kpi_snapshot_id"] == 1
        assert result["sources"]["current_active_snapshot_id"] == 2
        assert result["sources"]["coverage_snapshot_ids"] == [3]
        assert result["counts"] == {
            "ACTIVE_CONFIRMED": 1, "BLACKLISTED_PHONE": 1,
            "KPI_EXCLUDED": 1, "MISSING_MEMBER_ID": 1,
            "POTENTIAL_A": 1, "POTENTIAL_B": 1, "SHARED_PHONE": 2,
        }
        assert result["potential"] == 2 and result["dispatchable_count"] == 0
        assert result["send_authorized"] is False
        assert "6861000001" not in str(result)
        # The file ends on the 29th: never pretend to cover day 30.
        try:
            preview_monthly_churn(business_date=TODAY, date_to=TODAY, session=session)
        except ChurnPreviewError as exc:
            assert "coverage gap" in str(exc)
        else:
            raise AssertionError("Missing source day was accepted")
        # A noncanonical fallback cannot replace the official prior closing snapshot.
        session.execute(sa.update(ActiveSnapshot.__table__).where(ActiveSnapshot.id == 1).values(is_canonical=False))
        try:
            preview_monthly_churn(business_date=TODAY, date_to=END, session=session)
        except ChurnPreviewError as exc:
            assert "canonical active snapshot" in str(exc)
        else:
            raise AssertionError("Noncanonical closing snapshot was accepted")


def test_preview_sqlite_synthetic():
    check_preview()


def test_preview_postgresql_synthetic():
    import pytest
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    check_preview(url)

def test_id_socio_migration_postgresql_synthetic(monkeypatch):
    """Exercise real migration DDL and legacy row preservation on isolated PG16."""
    import pytest
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from migrations.versions import svchurn113026_id_socio as migration

    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    parsed = make_url(url)
    assert parsed.drivername.startswith("postgresql")
    assert parsed.host in {"localhost", "127.0.0.1"}
    assert parsed.database == "churn_preview_ci"
    engine = sa.create_engine(url)
    tables = ("socios_vencidos_snapshot_rows", "socios_vencidos_cartera")
    try:
        with engine.connect() as conn:
            transaction = conn.begin()
            try:
                assert int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000 == 16
                schema = "churn_migration_" + uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                for table in tables:
                    conn.exec_driver_sql(f"CREATE TABLE {table} (id BIGINT PRIMARY KEY, pin VARCHAR(64) NOT NULL)")
                    conn.exec_driver_sql(f"INSERT INTO {table} VALUES (1, 'legacy')")
                monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
                migration.upgrade()
                inspector = sa.inspect(conn)
                for table in tables:
                    columns = {c["name"]: c for c in inspector.get_columns(table)}
                    assert columns["id_socio"]["nullable"] is True
                    assert columns["id_socio"]["type"].length == 64
                    assert any(i["column_names"] == ["id_socio"] and not i["unique"]
                               for i in inspector.get_indexes(table))
                    assert conn.exec_driver_sql(f"SELECT pin, id_socio FROM {table}").one() == ("legacy", None)
                migration.downgrade()
                inspector = sa.inspect(conn)
                for table in tables:
                    assert {c["name"] for c in inspector.get_columns(table)} == {"id", "pin"}
                    assert conn.exec_driver_sql(f"SELECT pin FROM {table}").scalar_one() == "legacy"
            finally:
                transaction.rollback()
    finally:
        engine.dispose()
