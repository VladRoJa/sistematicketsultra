"""Isolated structural migration QA. Never loads app config or a real DB."""
import importlib.util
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


@pytest.fixture
def database():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE users(id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("CREATE TABLE track_branch_catalog(sucursal_canon TEXT PRIMARY KEY)")
        for branch in sorted(migration.GO | migration.PENDING | {"UNKNOWN"}):
            conn.execute(sa.text("INSERT INTO track_branch_catalog VALUES (:b)"), {"b": branch})
        with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
            yield conn
    engine.dispose()


def test_seed_exact_roster_idempotent_and_reversible(database):
    migration.upgrade()
    assert migration.down_revision == "trgm120426"
    def count(table):
        return database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_" + table)).scalar_one()
    assert count("categories") == 7
    assert count("factors") == 7
    assert count("assignments") == 27 + 26 * 2
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id=2")).scalar_one() == 8
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id=7")).scalar_one() == 18
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_equivalent_assignments WHERE category_id IN (3,4,5)")).scalar_one() == 0
    migration.seed(database)
    assert count("assignments") == 79
    migration.downgrade()
    assert not any(t.startswith("track_equivalent_") for t in sa.inspect(database).get_table_names())
    assert database.execute(sa.text("SELECT COUNT(*) FROM track_branch_catalog")).scalar_one() == 27
    migration.upgrade()
    assert count("assignments") == 79


def test_constraints_and_history_preservation(database):
    migration.upgrade()
    with pytest.raises(sa.exc.IntegrityError):
        database.exec_driver_sql("DELETE FROM track_equivalent_categories WHERE id=1")
    with pytest.raises(sa.exc.IntegrityError):
        database.exec_driver_sql("UPDATE track_equivalent_factors SET divisor=0 WHERE category_id=1")
    with pytest.raises(sa.exc.IntegrityError):
        database.exec_driver_sql("UPDATE track_equivalent_assignments SET category_id=1 WHERE provider='totalpass'")
    database.exec_driver_sql("UPDATE track_equivalent_state SET version=2")
    migration.seed(database)
    assert database.exec_driver_sql("SELECT version FROM track_equivalent_state").scalar_one() == 2
    with pytest.raises(RuntimeError, match="auditoría"):
        migration.downgrade()
