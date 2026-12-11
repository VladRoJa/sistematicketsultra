"""Isolated PostgreSQL migration and FIX persistence integration."""
import json
import os
import runpy
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.marketing_iventas_fx_service import store_fix, read_period_fix


def test_fix_migration_and_persistence():
    uri = os.getenv("IVENTAS_FX_TEST_DATABASE_URI")
    if not uri:
        pytest.skip("Isolated PostgreSQL CI service not configured")
    url = make_url(uri)
    assert url.host == "127.0.0.1" and url.database == "iventas_fx_test"
    migration = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                               "migrations/versions/ivfx121126_fix_snapshots.py"))
    engine = create_engine(uri)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                assert conn.execute(text("SELECT current_database()")).scalar_one() == "iventas_fx_test"
                assert conn.execute(text("SELECT to_regclass('marketing_iventas_fix_snapshots')")).scalar_one() is None
                with Operations.context(MigrationContext.configure(conn)):
                    migration["upgrade"]()
                    migration["downgrade"]()
                    migration["upgrade"]()
                start, end = date(2026,12,1), date(2026,12,6)
                at = datetime(2026,12,7,20,tzinfo=timezone.utc)
                raw = json.dumps({"bmx":{"series":[{"idSerie":"SF43718","datos":[
                    {"fecha":"30/11/2026","dato":"17.0000"},
                    {"fecha":"01/12/2026","dato":"18.0000"},
                    {"fecha":"02/12/2026","dato":"19.0000"},
                    {"fecha":"03/12/2026","dato":"18.0000"},
                    {"fecha":"04/12/2026","dato":"17.0000"}]}]}})
                assert store_fix(conn,raw,start,end,observed_at=at)
                assert not store_fix(conn,raw,start,end,observed_at=at)
                assert read_period_fix(conn,start,date(2026,12,2))["rate"] == "18.50000000"
                assert read_period_fix(conn,date(2026,12,5),end)["rate"] == "17.00000000"
                assert read_period_fix(conn,start,date(2026,12,7)) is None
            finally:
                tx.rollback()
    finally:
        engine.dispose()
