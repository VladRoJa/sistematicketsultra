"""Real PostgreSQL check for the immutable forecast emission migration."""
import importlib.util
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import DBAPIError


def test_forecast_emission_migration_and_guard():
    url = os.getenv("TRACK_TARGETS_REFRESH_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires explicitly isolated PostgreSQL URL")
    path = Path(__file__).resolve().parents[1] / "migrations/versions/trkfcst121126_income_forecast_emissions.py"
    spec = importlib.util.spec_from_file_location("forecast_emission_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(url)
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE SCHEMA forecast_emission_qa")
            conn.exec_driver_sql("SET LOCAL search_path TO forecast_emission_qa")
            conn.exec_driver_sql("""
                CREATE TABLE track_daily_versions(id bigint PRIMARY KEY, track_date date, status text);
                CREATE TABLE track_version_roster_snapshots(version_id bigint PRIMARY KEY, sealed_at_utc timestamptz);
                INSERT INTO track_daily_versions VALUES
                (1,'2026-12-11','running'),(2,'2026-12-11','running'),(3,'2026-12-11','success');
                INSERT INTO track_version_roster_snapshots VALUES (1,now()),(2,NULL),(3,now())
            """)
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
            columns = {column["name"] for column in sa.inspect(conn).get_columns("track_daily_versions")}
            assert {"income_forecast_origin_version_id", "income_forecast_policy_version",
                    "income_forecast_published_at_utc"} <= columns
            conn.exec_driver_sql("UPDATE track_daily_versions SET income_forecast_policy_version='remaining-median-3m-v1' WHERE id=1")
            with pytest.raises(DBAPIError), conn.begin_nested():
                conn.exec_driver_sql("UPDATE track_daily_versions SET income_forecast_published_at_utc=now() WHERE id=1")
            conn.exec_driver_sql("UPDATE track_daily_versions SET status='success',income_forecast_published_at_utc=now() WHERE id=1")
            for assignment in ("income_forecast_policy_version=NULL", "income_forecast_published_at_utc=NULL"):
                with pytest.raises(DBAPIError), conn.begin_nested():
                    conn.exec_driver_sql("UPDATE track_daily_versions SET "+assignment+" WHERE id=1")
            # Use an independent running version for the emission guard below.
            conn.exec_driver_sql("INSERT INTO track_daily_versions(id,track_date,status) VALUES (4,'2026-12-11','running')")
            conn.exec_driver_sql("INSERT INTO track_version_roster_snapshots VALUES (4,now())")
            conn.exec_driver_sql("UPDATE track_daily_versions SET income_forecast_origin_version_id=1 WHERE id=3")
            with pytest.raises(DBAPIError), conn.begin_nested():
                conn.exec_driver_sql("UPDATE track_daily_versions SET income_forecast_origin_version_id=99 WHERE id=3")
            def insert(version_id, day="2026-12-11"):
                conn.execute(sa.text("""
                    INSERT INTO track_income_forecast_emissions
                    VALUES (:id,CAST(:day AS date),now(),'test',repeat('a',64),'{}')
                """), {"id":version_id,"day":day})
            insert(4)
            for action in (
                lambda:insert(2), lambda:insert(3), lambda:insert(4),
                lambda:insert(4,"2026-12-12"),
                lambda:conn.exec_driver_sql("UPDATE track_income_forecast_emissions SET policy_version='changed'"),
                lambda:conn.exec_driver_sql("DELETE FROM track_income_forecast_emissions"),
            ):
                with pytest.raises(DBAPIError), conn.begin_nested():
                    action()
            assert conn.exec_driver_sql("SELECT count(*) FROM track_income_forecast_emissions").scalar_one() == 1
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
            assert conn.exec_driver_sql("SELECT to_regclass('track_income_forecast_emissions')").scalar_one() is None
            assert "income_forecast_origin_version_id" not in {c["name"] for c in sa.inspect(conn).get_columns("track_daily_versions")}
            conn.exec_driver_sql("DROP SCHEMA forecast_emission_qa CASCADE")
    finally:
        engine.dispose()
