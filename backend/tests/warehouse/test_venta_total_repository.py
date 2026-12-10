from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import os
import uuid

from flask import Flask
import sqlalchemy as sa
from app.extensions import db
from app.models.warehouse import VentaTotalSnapshotORM, VentaTotalSnapshotRowORM
from types import SimpleNamespace

import pytest

import app.warehouse.services.venta_total_repository as repository


def _parsed_row(
    *,
    telefono: object = "TEL-SINTETICO-001",
    api: object = "IVENTAS",
) -> dict[str, object]:
    return {
        "row_index": 0,
        "fecha": "2026-07-28",
        "sucursal": "SUCURSAL SINTETICA",
        "folio": "FOLIO-SINTETICO-001",
        "clave": "CLAVE-SINTETICA",
        "clave_producto": "PRODUCTO-SINTETICO",
        "descripcion": "DESCRIPCION SINTETICA",
        "cantidad": Decimal("1"),
        "precio_unitario": Decimal("100.00"),
        "subtotal": Decimal("100.00"),
        "iva_importe": Decimal("16.00"),
        "iva_tasa": Decimal("0.16"),
        "total": Decimal("116.00"),
        "forma_pago": "EFECTIVO",
        "estatus": "PAGADO",
        "motivo": None,
        "realizo_venta": "VENDEDOR SINTETICO",
        "hora": "10:30",
        "id_orden": "ORDEN-SINTETICA",
        "encuesta": None,
        "capturista": "CAPTURISTA SINTETICO",
        "pin": "PIN-SINTETICO",
        "socio": "SOCIO-SINTETICO",
        "nuevo": "NO",
        "tipo": "VENTA",
        "telefono": telefono,
        "api": api,
    }


class _FakeSession:
    def __init__(self) -> None:
        self.added_rows = []
        self.flush_calls = 0

    def add_all(self, rows) -> None:
        self.added_rows.extend(rows)

    def flush(self) -> None:
        self.flush_calls += 1


def test_repository_normalizes_optional_telefono_and_api():
    normalized_rows = repository._rows_from_parsed_snapshot(
        {
            "rows": [
                _parsed_row(
                    telefono="  TEL-SINTETICO-ESPACIOS  ",
                    api="  IVENTAS  ",
                ),
                {
                    key: value
                    for key, value in _parsed_row().items()
                    if key not in {"telefono", "api"}
                },
            ]
        }
    )

    assert normalized_rows[0]["telefono"] == "TEL-SINTETICO-ESPACIOS"
    assert normalized_rows[0]["api"] == "IVENTAS"
    assert normalized_rows[1]["telefono"] is None
    assert normalized_rows[1]["api"] is None


def test_insert_snapshot_rows_persists_telefono_and_api(
    monkeypatch: pytest.MonkeyPatch,
):
    fake_session = _FakeSession()
    monkeypatch.setattr(
        repository,
        "db",
        SimpleNamespace(session=fake_session),
    )

    normalized_rows = repository._rows_from_parsed_snapshot(
        {"rows": [_parsed_row()]}
    )

    inserted_count = repository._insert_snapshot_rows(
        snapshot_id=91,
        rows=normalized_rows,
    )

    assert inserted_count == 1
    assert fake_session.flush_calls == 1
    assert fake_session.added_rows[0].telefono == "TEL-SINTETICO-001"
    assert fake_session.added_rows[0].api == "IVENTAS"

@pytest.mark.parametrize("day,kind,canonical", [
    (date(2026, 12, 30), "daily", True),
    (date(2026, 12, 31), "daily", False),
    (date(2026, 12, 31), "preview", True),
])
def test_other_uploads_do_not_prepare_month_close(monkeypatch, day, kind, canonical):
    def unexpected(*args):
        pytest.fail("Unexpected month-close aggregation")
    monkeypatch.setattr(repository, "ensure_venta_total_month_close_aggregate", unexpected)
    repository._prepare_month_close_forecast(SimpleNamespace(
        id=1, business_date=day, snapshot_kind=kind, is_canonical=canonical,
        report_type_key="venta_total",
    ))


@pytest.fixture
def publication_pg(monkeypatch):
    url = os.getenv("M3C1_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Requires isolated PostgreSQL CI URL")
    schema = "venta_publication_" + uuid.uuid4().hex[:17]
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    app = Flask(__name__ + schema)
    app.config.update(
        TESTING=True, SQLALCHEMY_DATABASE_URI=url,
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"options": f"-csearch_path={schema}"}},
    )
    db.init_app(app)
    monkeypatch.setattr(repository, "_reconcile_contact_center_purchases_best_effort", lambda **_: None)
    try:
        with app.app_context():
            db.session.execute(sa.text("CREATE TABLE warehouse_uploads (id integer PRIMARY KEY)"))
            db.session.execute(sa.text("INSERT INTO warehouse_uploads VALUES (1),(2),(3),(4),(5)"))
            db.session.commit()
            VentaTotalSnapshotORM.__table__.create(bind=db.engine)
            VentaTotalSnapshotRowORM.__table__.create(bind=db.engine)
            for sql in (
                """CREATE TABLE track_branch_aliases (
                    raw_branch_name text, sucursal_canon text, source_family text, is_active boolean
                )""",
                """CREATE TABLE track_venta_total_daily_branch_agg (
                    snapshot_id integer NOT NULL, business_month date NOT NULL,
                    sale_date date NOT NULL, day_of_month integer NOT NULL,
                    sucursal_canon text NOT NULL, total numeric NOT NULL,
                    row_count integer, created_at timestamptz, updated_at timestamptz,
                    UNIQUE(snapshot_id, sale_date, sucursal_canon)
                )""",
                """INSERT INTO track_branch_aliases VALUES
                    ('SUCURSAL SINTETICA','TEST_GYM','gasca_family',true)""",
            ):
                db.session.execute(sa.text(sql))
            db.session.commit()
            yield
            db.session.remove()
    finally:
        with engine.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


def _publish(upload, *, day=date(2025, 12, 31), staging=False, branch="SUCURSAL SINTETICA"):
    row = _parsed_row()
    row.update(fecha="01-12-25", sucursal=branch, estatus="ACTIVO")
    kwargs = {}
    if staging:
        kwargs["canonicality_resolver"] = lambda **_: {
            "is_canonical": False, "replace_existing_canonical": False,
        }
    return repository.persist_venta_total_snapshot(
        warehouse_upload_id=upload, report_type_key="venta_total",
        business_date=day, captured_at=datetime(2026, 1, upload, tzinfo=timezone.utc),
        snapshot_kind="daily", parsed_snapshot={"rows": [row]}, **kwargs,
    )


def _derived(snapshot_id):
    return db.session.execute(sa.text("""
        SELECT total FROM track_venta_total_daily_branch_agg WHERE snapshot_id=:id
    """), {"id": snapshot_id}).scalars().all()


def test_direct_publication_materializes_once_and_replacement_preserves_history(publication_pg):
    first = _publish(1)["snapshot_id"]
    assert _derived(first) == [Decimal("116.00")]
    assert _publish(1)["status"] == "already_ingested"
    assert _derived(first) == [Decimal("116.00")]
    partial = _publish(2, day=date(2025, 12, 30))["snapshot_id"]
    assert _derived(partial) == []
    replacement = _publish(3)["snapshot_id"]
    assert _derived(replacement) == [Decimal("116.00")]
    assert _derived(first) == [Decimal("116.00")]
    assert not db.session.get(VentaTotalSnapshotORM, first).is_canonical
    assert db.session.get(VentaTotalSnapshotORM, replacement).is_canonical


def test_staged_promotion_has_no_independent_commit(publication_pg):
    first = _publish(1)["snapshot_id"]
    staged = _publish(2, staging=True)["snapshot_id"]
    assert _derived(staged) == []
    repository.promote_venta_total_snapshot_canonical(snapshot_id=staged, auto_commit=False)
    assert _derived(staged) == [Decimal("116.00")]
    db.session.rollback()
    assert _derived(staged) == []
    assert db.session.get(VentaTotalSnapshotORM, first).is_canonical
    assert not db.session.get(VentaTotalSnapshotORM, staged).is_canonical
    repository.promote_venta_total_snapshot_canonical(snapshot_id=staged, auto_commit=True)
    assert _derived(staged) == [Decimal("116.00")]
    repository.promote_venta_total_snapshot_canonical(snapshot_id=staged, auto_commit=True)
    assert _derived(staged) == [Decimal("116.00")]


def test_invalid_alias_keeps_previous_canonical_and_raw_upload(publication_pg):
    first = _publish(1)["snapshot_id"]
    with pytest.raises(repository.VentaTotalRepositoryError, match="invalid_source_alias_coverage"):
        _publish(2, branch="UNMAPPED")
    assert db.session.get(VentaTotalSnapshotORM, first).is_canonical
    assert VentaTotalSnapshotORM.query.filter_by(warehouse_upload_id=2).first() is None
    assert db.session.execute(sa.text("SELECT id FROM warehouse_uploads WHERE id=2")).scalar() == 2
    staged = _publish(3, staging=True, branch="UNMAPPED")["snapshot_id"]
    with pytest.raises(repository.VentaTotalRepositoryError, match="invalid_source_alias_coverage"):
        repository.promote_venta_total_snapshot_canonical(snapshot_id=staged, auto_commit=True)
    assert not db.session.get(VentaTotalSnapshotORM, staged).is_canonical
    assert db.session.get(VentaTotalSnapshotORM, first).is_canonical
    assert _derived(staged) == []
