"""Synthetic RAW registration and migration contract, never use live data."""
from datetime import date, datetime, timezone, timedelta
from importlib.util import spec_from_file_location, module_from_spec
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import os
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.models.warehouse import (
    WarehouseSourceORM as Source, WarehouseFamilyORM as Family,
    WarehouseOperationalRoleORM as Role, WarehouseReportTypeORM as ReportType,
    WarehouseUploadORM as Upload, WarehouseAuditLogORM as Audit,
    ContractPauseCaptureORM as Capture,
)
from app.services import marketing_contract_pause_gate as gate
from app.services.marketing_contract_pause_preview import identity_digest
from app.warehouse.services import contratos_pausados_storage as storage
from app.warehouse.services.contratos_pausados_extractor import PauseCapture
from app.warehouse.services.contratos_pausados_parser import HEADERS, parse_report, PauseReportInvalid
from app.warehouse.services.warehouse_document_upload_service import (
    create_warehouse_document_upload, WarehouseDocumentValidationError,
)

START = date(2026, 1, 1)
DAY = date(2026, 12, 14)
NOW = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)


def capture_fixture():
    cells = [""] * 22
    for i, v in {0:"CLUB A", 1:"123", 4:"03-01-2026", 17:"Pausa",
                 18:"30", 19:"03-02-2026", 20:"03-01-2026", 21:"42"}.items():
        cells[i] = v
    raw = ("<table id='Tabla56'><thead><tr>" +
           "".join("<th>"+v+"</th>" for v in HEADERS) + "</tr></thead><tbody><tr>" +
           "".join("<td>"+v+"</td>" for v in cells) + "</tr></tbody></table>").encode("iso-8859-1")
    report = parse_report(raw, date_from=START, date_to=DAY, encoding="iso-8859-1")
    return PauseCapture(raw, report, "iso-8859-1", NOW)


def test_internal_upload_requires_dedicated_service():
    with pytest.raises(WarehouseDocumentValidationError, match="captura interna"):
        create_warehouse_document_upload(report_type_key="contratos_pausados",
            original_filename="example.txt", file_bytes=b"fake", uploaded_by_user_id=47)


def test_capture_saves_exact_raw_and_minimal_index(monkeypatch):
    capture = capture_fixture()
    mock_session = Mock()
    def assign_id():
        mock_session.add.call_args.args[0].id = 19
    mock_session.flush.side_effect = assign_id
    monkeypatch.setattr(storage, "db", NS(session=mock_session))
    upload = Mock(return_value={"warehouse_upload_id":11,"duplicate_detected":True})
    audit = Mock()
    monkeypatch.setattr(storage, "create_warehouse_document_upload", upload)
    monkeypatch.setattr(storage, "log_warehouse_audit", audit)
    result = storage.persist_contract_pause_capture(capture, actor_id=47)
    assert upload.call_args.kwargs["file_bytes"] == capture.raw
    assert upload.call_args.kwargs["_internal_contract_pause"] is True
    record = mock_session.add.call_args.args[0]
    assert record.member_ids == ["42"]
    assert record.identity_sha256 == identity_digest(["42"])
    assert result["capture_id"] == 19 and result["duplicate_detected"] is True
    assert result["current_state_certified"] is False
    assert "member_ids" not in result and "member_ids" not in audit.call_args.kwargs["details"]
    mock_session.commit.assert_called_once()


def test_changed_raw_rejected_before_upload(monkeypatch):
    capture = capture_fixture()
    upload = Mock()
    monkeypatch.setattr(storage, "create_warehouse_document_upload", upload)
    tampered = PauseCapture(capture.raw + b" ", capture.report, capture.encoding, NOW)
    with pytest.raises(PauseReportInvalid, match="CAPTURE_EVIDENCE_INVALID"):
        storage.persist_contract_pause_capture(tampered, actor_id=47)
    upload.assert_not_called()


def test_migration_and_gate_postgresql_synthetic(monkeypatch, tmp_path):
    url = os.getenv("CHURN_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Dedicated synthetic PostgreSQL CI connection required")
    parsed = make_url(url)
    assert parsed.drivername.startswith("postgresql")
    assert parsed.host in {"localhost","127.0.0.1"} and parsed.database == "churn_preview_ci"
    engine = sa.create_engine(url)
    try:
        with engine.connect() as conn:
            tx = conn.begin()
            try:
                assert int(conn.exec_driver_sql("SHOW server_version_num").scalar()) // 10000 == 16
                schema = "pause_" + uuid.uuid4().hex
                conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
                conn.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
                conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
                conn.exec_driver_sql("INSERT INTO users VALUES (47)")
                conn.exec_driver_sql("CREATE TABLE track_daily_versions (id INTEGER PRIMARY KEY)")
                for model in (Source, Family, Role, ReportType, Upload, Audit):
                    model.__table__.create(conn)
                for model, vals in (
                    (Source,dict(id=1,key="gasca",label="Synthetic")),
                    (Family,dict(id=1,key="reportes_transaccionales",label="Synthetic")),
                    (Role,dict(id=1,key="FUENTE_PRINCIPAL",label="Synthetic")),
                    (ReportType,dict(id=1,key="socios_vencidos",label="Synthetic",
                        family_id=1,default_source_id=1,default_operational_role_id=1,
                        default_period_type="rango")),
                ):
                    conn.execute(sa.insert(model.__table__).values(**vals))
                conn.exec_driver_sql("SELECT setval(pg_get_serial_sequence('warehouse_report_types','id'), 1)")
                path = Path(__file__).resolve().parents[2] / "migrations/versions/pausecap121426_internal_gasca_pause_report.py"
                spec = spec_from_file_location("pause_migration_test", path)
                migration = module_from_spec(spec)
                spec.loader.exec_module(migration)
                monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
                migration.upgrade()
                assert sa.inspect(conn).has_table(Capture.__tablename__)
                migration.downgrade()
                assert not sa.inspect(conn).has_table(Capture.__tablename__)
                migration.upgrade()
                from app.warehouse.services import warehouse_document_upload_service as uploads
                # Exercise the real upload service and audit, not a fake RAW row.
                # Savepoint commits preserve the outer transaction and isolated schema.
                scoped = scoped_session(sessionmaker(bind=conn, join_transaction_mode="create_savepoint"))
                monkeypatch.setattr(storage.db, "session", scoped)
                monkeypatch.setattr(uploads, "_build_warehouse_storage_paths",
                    lambda **kw:(Path("synthetic"), tmp_path / kw["stored_filename"]))
                try:
                    session = scoped()
                    capture = capture_fixture()
                    saved = storage.persist_contract_pause_capture(capture,actor_id=47)
                    upload = session.get(Upload,saved["warehouse_upload_id"])
                    assert (tmp_path / upload.stored_filename).read_bytes() == capture.raw
                    assert upload.file_hash_sha256 == capture.report.sha256
                    again = storage.persist_contract_pause_capture(capture,actor_id=47)
                    assert again["duplicate_detected"]
                    assert again["warehouse_upload_id"] == saved["warehouse_upload_id"]
                    assert again["capture_id"] != saved["capture_id"]
                    policy = gate.PauseSettings("ENFORCE",START)
                    evidence = gate.load_pause_evidence(settings=policy, now=NOW+timedelta(minutes=1),
                        max_age_minutes=120, actor_id=47, session=session)
                    assert evidence.capture_id == again["capture_id"]
                    assert evidence.member_ids == {"42"}
                    session.rollback()
                    with pytest.raises(RuntimeError,match="refusing destructive downgrade"):
                        migration.downgrade()
                finally:
                    scoped.remove()
            finally:
                tx.rollback()
    finally:
        engine.dispose()
