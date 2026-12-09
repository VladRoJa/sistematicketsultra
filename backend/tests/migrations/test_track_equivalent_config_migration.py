"""Isolated structural migration QA. Never loads app config or a real DB."""
import importlib.util
import os
from uuid import uuid4
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

path = Path(__file__).resolve().parents[2] / "migrations/versions/eqhist120926_track_equivalent_config.py"
spec = importlib.util.spec_from_file_location("eq_migration", path)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request):
    url = os.getenv("TRACK_EQUIVALENT_TEST_POSTGRES_URL") if request.param == "postgresql" else "sqlite:///:memory:"
    if not url:
        pytest.skip("Requires disposable PostgreSQL CI database")
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        if request.param == "postgresql":
            schema = "eq_qa_" + uuid4().hex
            conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
            conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
        else:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE users(id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE track_branch_catalog(sucursal_canon TEXT PRIMARY KEY)")
        for branch in sorted(migration.GO | migration.PENDING | {"UNKNOWN"}):
            conn.execute(sa.text("INSERT INTO track_branch_catalog VALUES (:b)"), {"b": branch})
        with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
            yield conn
        if request.param == "postgresql":
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
    engine.dispose()


def test_seed_exact_roster_idempotent_and_reversible(database):
    migration.upgrade()
    assert migration.down_revision == "trgm120426"
    def count(table):
        return database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_" + table)).scalar_one()
    assert count("categories") == 7
    assert count("factors") == 7
    assert count("assignments") == 27 + 26 * 2
    assert count("operating_months") == 3
    rows = database.execute(sa.text("SELECT branch, first_operating_month FROM track_equivalent_operating_months")).all()
    assert {row[0]: str(row[1]) for row in rows} == {
        b: "2026-01-01" for b in ("METEPEC", "SALTILLO_VILLALTA", "TLALNEPANTLA")
    }
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id=2")).scalar_one() == 8
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id=7")).scalar_one() == 18
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id IN (3,4,5)")).scalar_one() == 0
    migration.seed(database)
    assert count("assignments") == 79
    assert count("operating_months") == 3
    migration.downgrade()
    assert not any(t.startswith("track_equivalent_") for t in sa.inspect(database).get_table_names())
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_branch_catalog")).scalar_one() == 27
    migration.upgrade()
    assert count("assignments") == 79


def test_constraints_and_history_preservation(database):
    migration.upgrade()
    with pytest.raises(sa.exc.IntegrityError), database.begin_nested():
        database.exec_driver_sql("DELETE FROM track_equivalent_categories WHERE id=1")
    with pytest.raises(sa.exc.IntegrityError), database.begin_nested():
        database.exec_driver_sql("UPDATE track_equivalent_factors SET divisor=0 WHERE category_id=1")
    with pytest.raises(sa.exc.IntegrityError), database.begin_nested():
        database.exec_driver_sql("UPDATE track_equivalent_assignments SET category_id=1 WHERE provider='totalpass'")
    database.exec_driver_sql("UPDATE track_equivalent_state SET version=2")
    migration.seed(database)
    assert database.exec_driver_sql("SELECT version FROM track_equivalent_state").scalar_one() == 2
    with pytest.raises(RuntimeError, match="auditoría"):
        migration.downgrade()

def test_postgres_month_boundaries(database):
    if database.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-specific schema constraint")
    migration.upgrade()
    for table in ("factors", "assignments"):
        with pytest.raises(sa.exc.IntegrityError), database.begin_nested():
            database.exec_driver_sql(
                f"UPDATE track_equivalent_{table} SET effective_from='2025-01-02'"
            )

    with pytest.raises(sa.exc.IntegrityError), database.begin_nested():
        database.exec_driver_sql(
            "UPDATE track_equivalent_operating_months SET first_operating_month='2026-01-02'"
        )
