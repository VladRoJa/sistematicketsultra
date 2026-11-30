from __future__ import annotations

from datetime import date, datetime, timezone

from flask import Flask
import pytest

import app.warehouse.services.socios_vencidos_ingestion_service as ingestion


CAPTURED_AT = datetime(2026, 8, 24, 8, 0, tzinfo=timezone.utc)


def _app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    return app


def _upload(**overrides):
    payload = {
        "warehouse_upload_id": 101,
        "report_type_key": "socios_vencidos",
        "original_filename": "socios-vencidos-ficticio.xlsx",
        "file_bytes": b"xlsx-ficticio",
        "captured_at": CAPTURED_AT,
        "period_type": "rango",
        "date_from": date(2026, 8, 23),
        "date_to": date(2026, 8, 23),
        "metadata": {"source": "test"},
    }
    payload.update(overrides)
    return payload


def test_ingestion_coordinates_loader_parser_and_range_repository():
    app = _app()
    parser_calls = []
    repository_calls = []

    app.config["WAREHOUSE_UPLOAD_LOADER"] = (
        lambda warehouse_upload_id: _upload(
            warehouse_upload_id=warehouse_upload_id
        )
    )

    def parser(**kwargs):
        parser_calls.append(kwargs)
        return {
            "rows": [],
            "row_count_detected": 0,
            "row_count_valid": 0,
            "row_count_rejected": 0,
            "data_quality_counts": {
                "invalid_edad": 10,
                "missing_edad": 2,
            },
        }

    def repository(**kwargs):
        repository_calls.append(kwargs)
        return {
            "status": "ingested",
            "snapshot_id": 91,
            "row_count_valid": 0,
            "row_count_rejected": 0,
            "rows_inserted": 0,
        }

    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = parser
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"] = repository

    with app.app_context():
        result = ingestion.ingest_socios_vencidos_upload(
            warehouse_upload_id=101,
            requested_by="test",
            ingestion_source="test_suite",
        )

    assert result["status"] == "ingested"
    assert result["data_quality_counts"] == {
        "invalid_edad": 10,
        "missing_edad": 2,
    }
    assert parser_calls[0]["file_bytes"] == b"xlsx-ficticio"
    assert repository_calls[0]["date_from"] == date(2026, 8, 23)
    assert repository_calls[0]["date_to"] == date(2026, 8, 23)
    assert "business_date" not in repository_calls[0]
    assert "snapshot_kind" not in repository_calls[0]


def test_ingestion_rejects_wrong_report_type():
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = (
        lambda **_: _upload(report_type_key="venta_total")
    )

    with app.app_context():
        with pytest.raises(
            ingestion.SociosVencidosUploadLoadError,
            match="no corresponde",
        ):
            ingestion.ingest_socios_vencidos_upload(
                warehouse_upload_id=101
            )


def test_ingestion_rejects_invalid_range():
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = (
        lambda **_: _upload(
            date_from=date(2026, 8, 24),
            date_to=date(2026, 8, 23),
        )
    )

    with app.app_context():
        with pytest.raises(
            ingestion.SociosVencidosUploadLoadError,
            match="posterior",
        ):
            ingestion.ingest_socios_vencidos_upload(
                warehouse_upload_id=101
            )


def test_ingestion_wraps_parser_failure():
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = lambda **_: _upload()

    def failing_parser(**_):
        raise ValueError("xlsx ficticio inválido")

    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = failing_parser

    with app.app_context():
        with pytest.raises(
            ingestion.SociosVencidosParseError,
            match="Falló el parser",
        ):
            ingestion.ingest_socios_vencidos_upload(
                warehouse_upload_id=101
            )


def _successful_parser(**_):
    return {
        "rows": [],
        "row_count_detected": 0,
        "row_count_valid": 0,
        "row_count_rejected": 0,
    }


def _successful_repository(**_):
    return {
        "status": "ingested",
        "snapshot_id": 91,
        "row_count_valid": 0,
        "row_count_rejected": 0,
    }


def test_successful_ingestion_deletes_source_after_repository(tmp_path):
    source = tmp_path / "socios-vencidos.xlsx"
    source.write_bytes(b"xlsx")
    events = []
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = lambda **_: _upload(
        file_path=str(source), file_bytes=None
    )
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = _successful_parser

    def repository(**_):
        events.append("repository")
        return _successful_repository()

    def marker(**_):
        events.append("marker")

    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"] = repository
    app.config[
        "WAREHOUSE_SOCIOS_VENCIDOS_SOURCE_DELETION_MARKER"
    ] = marker

    with app.app_context():
        result = ingestion.ingest_socios_vencidos_upload(
            warehouse_upload_id=101
        )

    assert events == ["repository", "marker"]
    assert source.exists() is False
    assert result["source_file_deleted"] is True
    assert result["cleanup_warning"] is None


def test_parser_failure_preserves_source(tmp_path):
    source = tmp_path / "socios-vencidos.xlsx"
    source.write_bytes(b"xlsx")
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = lambda **_: _upload(
        file_path=str(source), file_bytes=None
    )
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = lambda **_: (_ for _ in ()).throw(
        ValueError("parser failure")
    )

    with app.app_context(), pytest.raises(ingestion.SociosVencidosParseError):
        ingestion.ingest_socios_vencidos_upload(warehouse_upload_id=101)

    assert source.exists() is True


def test_repository_failure_preserves_source(tmp_path):
    source = tmp_path / "socios-vencidos.xlsx"
    source.write_bytes(b"xlsx")
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = lambda **_: _upload(
        file_path=str(source), file_bytes=None
    )
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = _successful_parser
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"] = lambda **_: (_ for _ in ()).throw(
        RuntimeError("db failure")
    )

    with app.app_context(), pytest.raises(ingestion.SociosVencidosPersistError):
        ingestion.ingest_socios_vencidos_upload(warehouse_upload_id=101)

    assert source.exists() is True


def test_cleanup_failure_keeps_committed_result_visible(tmp_path, monkeypatch):
    source = tmp_path / "socios-vencidos.xlsx"
    source.write_bytes(b"xlsx")
    app = _app()
    app.config["WAREHOUSE_UPLOAD_LOADER"] = lambda **_: _upload(
        file_path=str(source), file_bytes=None
    )
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"] = _successful_parser
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"] = _successful_repository

    monkeypatch.setattr(
        ingestion.Path,
        "unlink",
        lambda self: (_ for _ in ()).throw(OSError("locked")),
    )
    with app.app_context():
        result = ingestion.ingest_socios_vencidos_upload(
            warehouse_upload_id=101
        )

    assert result["status"] == "ingested"
    assert result["source_file_deleted"] is False
    assert "locked" in result["cleanup_warning"]
    assert source.exists() is True

@pytest.mark.parametrize("day", [date(2026,8,22),date(2026,8,24),None])
def test_churn_outside_civil_range_blocks_before_repository(tmp_path,day):
    app=_app()
    source=tmp_path/"raw.xlsx"
    source.write_bytes(b"xlsx")
    app.config["WAREHOUSE_UPLOAD_LOADER"]=lambda **kw:_upload(file_path=str(source),file_bytes=None)
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"]=lambda **kw:{"rows":[{"fecha_vencimiento_date":day}]}
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"]=lambda **kw:pytest.fail("must preserve cartera")
    with app.app_context(),pytest.raises(ingestion.SociosVencidosParseError,match="CHURN_EXPIRED_ROWS_OUTSIDE_RANGE"):
        ingestion.ingest_socios_vencidos_upload(warehouse_upload_id=101,ingestion_source="churn_monthly_refresh")
    assert source.is_file()


@pytest.mark.parametrize("trigger,day", [
    ("churn_monthly_refresh",date(2026,8,23)),
    ("legacy",date(2026,8,22)),
])
def test_churn_civil_range_guard_does_not_change_legacy_ingest(trigger,day):
    app=_app()
    calls=[]
    app.config["WAREHOUSE_UPLOAD_LOADER"]=lambda **kw:_upload()
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_PARSER"]=lambda **kw:{"rows":[{"fecha_vencimiento_date":day}]}
    def persist(**kw):
        calls.append(kw)
        return _successful_repository()
    app.config["WAREHOUSE_SOCIOS_VENCIDOS_REPOSITORY"]=persist
    with app.app_context():
        ingestion.ingest_socios_vencidos_upload(warehouse_upload_id=101,ingestion_source=trigger)
    assert len(calls)==1
    assert calls[0]["date_from"]==date(2026,8,23)==calls[0]["date_to"]
