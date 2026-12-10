#  backend\app\warehouse\services\venta_total_repository.py


from __future__ import annotations

from calendar import monthrange
from dataclasses import asdict, is_dataclass
from datetime import date, datetime, timezone
import logging
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.warehouse import (
    VentaTotalSnapshotORM,
    VentaTotalSnapshotRowORM,
)
from app.warehouse.services.track_venta_total_agg_service import (
    ensure_venta_total_month_close_aggregate,
)


VENTA_TOTAL_REPORT_TYPE_KEY = "venta_total"
logger = logging.getLogger(__name__)


class VentaTotalRepositoryError(RuntimeError):
    """Error base del repository estructurado de Venta Total."""


def _reconcile_contact_center_purchases_best_effort(
    *,
    snapshot_id: int,
) -> None:
    try:
        from app.services.contact_center_service import (
            reconcile_contact_center_appointments_from_venta_total,
        )

        reconcile_contact_center_appointments_from_venta_total(
            snapshot_id=int(snapshot_id),
        )
    except Exception:
        db.session.rollback()
        logger.exception(
            "Contact Center purchase reconciliation failed "
            "after canonical Venta Total snapshot_id=%s",
            snapshot_id,
        )


def register_venta_total_repository(app) -> None:
    app.config["WAREHOUSE_VENTA_TOTAL_REPOSITORY"] = persist_venta_total_snapshot


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if is_dataclass(value):
        return asdict(value)
    raise ValueError("Se esperaba dict o dataclass serializable.")


def _ensure_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value

    if isinstance(value, datetime):
        return value.date()

    if isinstance(value, str):
        return date.fromisoformat(value)

    raise ValueError(f"No se pudo convertir a date: {value!r}")


def _ensure_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    if isinstance(value, str):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed

    if value is None:
        return _utc_now()

    raise ValueError(f"No se pudo convertir a datetime: {value!r}")


def _ensure_int(value: Any, *, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} no puede ser bool.")

    try:
        return int(value)
    except Exception as exc:
        raise ValueError(
            f"No se pudo convertir a int el campo {field_name!r}: {value!r}"
        ) from exc


def _ensure_decimal(value: Any, *, field_name: str) -> Decimal:
    try:
        return Decimal(str(value))
    except Exception as exc:
        raise ValueError(
            f"No se pudo convertir a Decimal el campo {field_name!r}: {value!r}"
        ) from exc


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_optional_text(value: Any) -> str | None:
    text_value = _normalize_text(value)
    return text_value or None


def _normalize_required_text(value: Any, *, field_name: str) -> str:
    text_value = _normalize_text(value)
    if not text_value:
        raise ValueError(f"El campo {field_name!r} es obligatorio.")
    return text_value

def _fetch_snapshot_by_id(
    *,
    snapshot_id: int | None,
) -> VentaTotalSnapshotORM | None:
    if snapshot_id is None:
        return None

    return VentaTotalSnapshotORM.query.filter_by(id=snapshot_id).first()

def _clear_all_existing_canonical_snapshots_for_day(
    *,
    business_date: date,
    snapshot_kind: str,
    exclude_snapshot_id: int | None = None,
) -> None:
    snapshots = (
        VentaTotalSnapshotORM.query.filter_by(
            business_date=business_date,
            snapshot_kind=snapshot_kind,
            is_canonical=True,
        )
        .all()
    )

    now = _utc_now()
    for snapshot in snapshots:
        if exclude_snapshot_id is not None and snapshot.id == exclude_snapshot_id:
            continue
        snapshot.is_canonical = False
        snapshot.updated_at = now

    db.session.flush()

def _rows_from_parsed_snapshot(parsed_snapshot: Any) -> list[dict[str, Any]]:
    parsed_dict = _as_dict(parsed_snapshot)
    raw_rows = parsed_dict.get("rows") or []

    normalized_rows: list[dict[str, Any]] = []
    for raw_row in raw_rows:
        row = _as_dict(raw_row)

        normalized_rows.append(
            {
                "row_index": _ensure_int(
                    row.get("row_index"),
                    field_name="row_index",
                ),
                "fecha": _normalize_required_text(
                    row.get("fecha"),
                    field_name="fecha",
                ),
                "sucursal": _normalize_required_text(
                    row.get("sucursal"),
                    field_name="sucursal",
                ),
                "folio": _normalize_required_text(
                    row.get("folio"),
                    field_name="folio",
                ),
                "clave": _normalize_optional_text(row.get("clave")),
                "clave_producto": _normalize_optional_text(row.get("clave_producto")),
                "descripcion": _normalize_required_text(
                    row.get("descripcion"),
                    field_name="descripcion",
                ),
                "cantidad": _ensure_decimal(
                    row.get("cantidad"),
                    field_name="cantidad",
                ),
                "precio_unitario": _ensure_decimal(
                    row.get("precio_unitario"),
                    field_name="precio_unitario",
                ),
                "subtotal": _ensure_decimal(
                    row.get("subtotal"),
                    field_name="subtotal",
                ),
                "iva_importe": _ensure_decimal(
                    row.get("iva_importe"),
                    field_name="iva_importe",
                ),
                "iva_tasa": _ensure_decimal(
                    row.get("iva_tasa"),
                    field_name="iva_tasa",
                ),
                "total": _ensure_decimal(
                    row.get("total"),
                    field_name="total",
                ),
                "forma_pago": _normalize_required_text(
                    row.get("forma_pago"),
                    field_name="forma_pago",
                ),
                "estatus": _normalize_required_text(
                    row.get("estatus"),
                    field_name="estatus",
                ),
                "motivo": _normalize_optional_text(row.get("motivo")),
                "realizo_venta": _normalize_required_text(
                    row.get("realizo_venta"),
                    field_name="realizo_venta",
                ),
                "hora": _normalize_required_text(
                    row.get("hora"),
                    field_name="hora",
                ),
                "id_orden": _normalize_optional_text(row.get("id_orden")),
                "encuesta": _normalize_optional_text(row.get("encuesta")),
                "capturista": _normalize_optional_text(row.get("capturista")),
                "pin": _normalize_optional_text(row.get("pin")),
                "socio": _normalize_optional_text(row.get("socio")),
                "nuevo": _normalize_optional_text(row.get("nuevo")),
                "tipo": _normalize_optional_text(row.get("tipo")),
                "telefono": _normalize_optional_text(row.get("telefono")),
                "api": _normalize_optional_text(row.get("api")),
            }
        )

    return normalized_rows


def _fetch_existing_snapshot_by_upload(
    *,
    warehouse_upload_id: int,
) -> VentaTotalSnapshotORM | None:
    return (
        VentaTotalSnapshotORM.query.filter_by(
            warehouse_upload_id=warehouse_upload_id
        )
        .first()
    )


def _fetch_existing_canonical_snapshot_for_day(
    *,
    business_date: date,
    snapshot_kind: str,
) -> VentaTotalSnapshotORM | None:
    return (
        VentaTotalSnapshotORM.query.filter_by(
            business_date=business_date,
            snapshot_kind=snapshot_kind,
            is_canonical=True,
        )
        .order_by(VentaTotalSnapshotORM.id.desc())
        .first()
    )


def _insert_snapshot_header(
    *,
    warehouse_upload_id: int,
    report_type_key: str,
    business_date: date,
    captured_at: datetime,
    snapshot_kind: str,
    is_canonical: bool,
    row_count_detected: int,
    row_count_valid: int,
    row_count_rejected: int,
) -> VentaTotalSnapshotORM:
    now = _utc_now()

    snapshot = VentaTotalSnapshotORM(
        warehouse_upload_id=warehouse_upload_id,
        report_type_key=report_type_key,
        business_date=business_date,
        captured_at=captured_at,
        snapshot_kind=snapshot_kind,
        is_canonical=is_canonical,
        row_count_detected=row_count_detected,
        row_count_valid=row_count_valid,
        row_count_rejected=row_count_rejected,
        created_at=now,
        updated_at=now,
    )
    db.session.add(snapshot)
    db.session.flush()

    return snapshot


def _insert_snapshot_rows(
    *,
    snapshot_id: int,
    rows: list[dict[str, Any]],
) -> int:
    now = _utc_now()

    orm_rows = [
        VentaTotalSnapshotRowORM(
            snapshot_id=snapshot_id,
            row_index=row["row_index"],
            fecha=row["fecha"],
            sucursal=row["sucursal"],
            folio=row["folio"],
            clave=row["clave"],
            clave_producto=row["clave_producto"],
            descripcion=row["descripcion"],
            cantidad=row["cantidad"],
            precio_unitario=row["precio_unitario"],
            subtotal=row["subtotal"],
            iva_importe=row["iva_importe"],
            iva_tasa=row["iva_tasa"],
            total=row["total"],
            forma_pago=row["forma_pago"],
            estatus=row["estatus"],
            motivo=row["motivo"],
            realizo_venta=row["realizo_venta"],
            hora=row["hora"],
            id_orden=row["id_orden"],
            encuesta=row["encuesta"],
            capturista=row["capturista"],
            pin=row["pin"],
            socio=row["socio"],
            nuevo=row["nuevo"],
            tipo=row["tipo"],
            telefono=row["telefono"],
            api=row["api"],
            created_at=now,
            updated_at=now,
        )
        for row in rows
    ]

    db.session.add_all(orm_rows)
    db.session.flush()

    return len(orm_rows)


def _set_snapshot_canonical_state(
    *,
    snapshot: VentaTotalSnapshotORM,
    is_canonical: bool,
) -> None:
    snapshot.is_canonical = is_canonical
    snapshot.updated_at = _utc_now()
    db.session.flush()


def _clear_existing_canonical_snapshot(
    *,
    existing_snapshot: VentaTotalSnapshotORM | None,
) -> None:
    if existing_snapshot is None:
        return

    existing_snapshot.is_canonical = False
    existing_snapshot.updated_at = _utc_now()
    db.session.flush()


def _build_already_ingested_result(
    *,
    snapshot: VentaTotalSnapshotORM,
) -> dict[str, Any]:
    return {
        "status": "already_ingested",
        "was_idempotent": True,
        "snapshot_id": snapshot.id,
        "warehouse_upload_id": snapshot.warehouse_upload_id,
        "report_type_key": snapshot.report_type_key,
        "business_date": snapshot.business_date.isoformat(),
        "captured_at": snapshot.captured_at.isoformat(),
        "snapshot_kind": snapshot.snapshot_kind,
        "is_canonical": snapshot.is_canonical,
        "row_count_detected": snapshot.row_count_detected,
        "row_count_valid": snapshot.row_count_valid,
        "row_count_rejected": snapshot.row_count_rejected,
        "metadata": {
            "reason": "snapshot_already_exists_for_warehouse_upload_id",
        },
    }


def _apply_optional_advisory_lock(*, advisory_lock_key: int | None) -> None:
    if advisory_lock_key is None:
        return

    db.session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": int(advisory_lock_key)},
    )


def _resolve_canonicality_decision(
    *,
    business_date: date,
    snapshot_kind: str,
    captured_at: datetime,
    row_count_valid: int,
    row_count_rejected: int,
    canonicality_resolver: Callable[..., dict[str, Any] | None] | None,
) -> dict[str, Any]:
    existing_canonical = _fetch_existing_canonical_snapshot_for_day(
        business_date=business_date,
        snapshot_kind=snapshot_kind,
    )

    existing_canonical_snapshot_id = (
        existing_canonical.id if existing_canonical else None
    )

    # Si hay resolver externo, lo respetamos
    if canonicality_resolver is not None:
        resolved = canonicality_resolver(
            business_date=business_date,
            snapshot_kind=snapshot_kind,
            existing_canonical_snapshot=existing_canonical,
            report_type_key=VENTA_TOTAL_REPORT_TYPE_KEY,
            captured_at=captured_at,
            row_count_valid=row_count_valid,
            row_count_rejected=row_count_rejected,
        )

        if resolved:
            return {
                "is_canonical": bool(resolved.get("is_canonical", False)),
                "replace_existing_canonical": bool(
                    resolved.get("replace_existing_canonical", False)
                ),
                "existing_canonical_snapshot_id": existing_canonical_snapshot_id,
                "reason": resolved.get("reason") or "resolver_provided_decision",
            }

    # Regla default mínima operativa:
    # 1) menor row_count_rejected
    # 2) mayor row_count_valid
    # 3) mayor captured_at
    if existing_canonical is None:
        return {
            "is_canonical": True,
            "replace_existing_canonical": False,
            "existing_canonical_snapshot_id": None,
            "reason": "auto_first_snapshot_for_day",
        }

    incoming_is_better = (
        row_count_rejected < existing_canonical.row_count_rejected
        or (
            row_count_rejected == existing_canonical.row_count_rejected
            and row_count_valid > existing_canonical.row_count_valid
        )
        or (
            row_count_rejected == existing_canonical.row_count_rejected
            and row_count_valid == existing_canonical.row_count_valid
            and captured_at > existing_canonical.captured_at
        )
    )

    if incoming_is_better:
        return {
            "is_canonical": True,
            "replace_existing_canonical": True,
            "existing_canonical_snapshot_id": existing_canonical_snapshot_id,
            "reason": "auto_better_snapshot_for_day",
        }

    return {
        "is_canonical": False,
        "replace_existing_canonical": False,
        "existing_canonical_snapshot_id": existing_canonical_snapshot_id,
        "reason": "auto_existing_canonical_kept",
    }


def _prepare_month_close_forecast(snapshot: VentaTotalSnapshotORM) -> None:
    """Keep month-end derived data and canonical publication atomic.

    Ordinary daily cuts, staging and preview uploads are unaffected.
    """
    business_date = snapshot.business_date
    if (not snapshot.is_canonical or snapshot.snapshot_kind != "daily"
            or snapshot.report_type_key != VENTA_TOTAL_REPORT_TYPE_KEY
            or business_date.day != monthrange(business_date.year, business_date.month)[1]):
        return

    result = ensure_venta_total_month_close_aggregate(int(snapshot.id))
    if result["status"] not in {"ok", "already_aggregated"}:
        raise VentaTotalRepositoryError(
            f"Venta Total month-end forecast aggregate failed: snapshot_id={snapshot.id}, "
            f"reason={result.get('reason', result['status'])}"
        )


def promote_venta_total_snapshot_canonical(
    *,
    snapshot_id: int,
    expected_business_date: date | datetime | str | None = None,
    expected_snapshot_kind: str | None = "daily",
    auto_commit: bool = False,
) -> dict[str, Any]:
    """
    Promueve explícitamente un snapshot Venta Total como canónico.

    Este método representa una decisión explícita de negocio, por lo que
    no aplica la heurística automática basada en cantidad de filas.

    Todos los snapshots del mismo business_date + snapshot_kind se bloquean
    FOR UPDATE antes de cambiar canonicalidad.
    """
    try:
        normalized_snapshot_id = int(snapshot_id)
    except Exception as exc:
        raise VentaTotalRepositoryError(
            f"snapshot_id inválido: {snapshot_id!r}"
        ) from exc

    if normalized_snapshot_id <= 0:
        raise VentaTotalRepositoryError(
            "snapshot_id debe ser un entero positivo."
        )

    snapshot_probe = VentaTotalSnapshotORM.query.filter_by(
        id=normalized_snapshot_id
    ).one_or_none()

    if snapshot_probe is None:
        raise VentaTotalRepositoryError(
            "No existe snapshot Venta Total con "
            f"id={normalized_snapshot_id}."
        )

    if snapshot_probe.report_type_key != VENTA_TOTAL_REPORT_TYPE_KEY:
        raise VentaTotalRepositoryError(
            "El snapshot solicitado no corresponde a venta_total. "
            f"snapshot_id={normalized_snapshot_id} "
            f"report_type_key={snapshot_probe.report_type_key!r}."
        )

    if expected_business_date is not None:
        normalized_expected_business_date = _ensure_date(
            expected_business_date
        )

        if snapshot_probe.business_date != normalized_expected_business_date:
            raise VentaTotalRepositoryError(
                "business_date inesperado para promoción canónica. "
                f"snapshot_id={normalized_snapshot_id} "
                f"esperado={normalized_expected_business_date.isoformat()} "
                f"real={snapshot_probe.business_date.isoformat()}."
            )

    if expected_snapshot_kind is not None:
        normalized_expected_snapshot_kind = str(
            expected_snapshot_kind
        ).strip()

        if (
            snapshot_probe.snapshot_kind
            != normalized_expected_snapshot_kind
        ):
            raise VentaTotalRepositoryError(
                "snapshot_kind inesperado para promoción canónica. "
                f"snapshot_id={normalized_snapshot_id} "
                f"esperado={normalized_expected_snapshot_kind!r} "
                f"real={snapshot_probe.snapshot_kind!r}."
            )

    snapshots_for_day = (
        VentaTotalSnapshotORM.query.filter_by(
            business_date=snapshot_probe.business_date,
            snapshot_kind=snapshot_probe.snapshot_kind,
        )
        .order_by(VentaTotalSnapshotORM.id.asc())
        .with_for_update()
        .all()
    )

    snapshot = next(
        (
            candidate
            for candidate in snapshots_for_day
            if candidate.id == normalized_snapshot_id
        ),
        None,
    )

    if snapshot is None:
        raise VentaTotalRepositoryError(
            "El snapshot desapareció durante la promoción canónica. "
            f"snapshot_id={normalized_snapshot_id}."
        )

    replaced_snapshot_ids = []

    now = _utc_now()

    for candidate in snapshots_for_day:
        if candidate.id == snapshot.id:
            continue

        if candidate.is_canonical:
            candidate.is_canonical = False
            candidate.updated_at = now
            replaced_snapshot_ids.append(candidate.id)

    # Flush intermedio deliberado:
    # primero quitamos canonicalidad al snapshot anterior para respetar
    # cualquier índice único parcial de canonicalidad.
    db.session.flush()

    snapshot.is_canonical = True
    snapshot.updated_at = now

    db.session.flush()

    try:
        _prepare_month_close_forecast(snapshot)
        if auto_commit:
            db.session.commit()
    except Exception:
        # For auto_commit=False the enclosing Track close owns rollback.
        if auto_commit:
            db.session.rollback()
        raise

    return {
        "status": "promoted",
        "snapshot_id": snapshot.id,
        "business_date": snapshot.business_date.isoformat(),
        "snapshot_kind": snapshot.snapshot_kind,
        "is_canonical": True,
        "replaced_snapshot_ids": replaced_snapshot_ids,
    }

def persist_venta_total_snapshot(
    *,
    warehouse_upload_id: int,
    report_type_key: str,
    business_date: date | datetime | str,
    captured_at: datetime | str | None,
    snapshot_kind: str,
    parsed_snapshot: Any,
    canonicality_resolver: Callable[..., dict[str, Any] | None] | None = None,
    advisory_lock_key: int | None = None,
) -> dict[str, Any]:
    if report_type_key != VENTA_TOTAL_REPORT_TYPE_KEY:
        raise VentaTotalRepositoryError(
            f"report_type_key inválido para Venta Total: {report_type_key!r}"
        )

    business_date_value = _ensure_date(business_date)
    captured_at_value = _ensure_datetime(captured_at)
    parsed_snapshot_dict = _as_dict(parsed_snapshot)
    normalized_rows = _rows_from_parsed_snapshot(parsed_snapshot)

    row_count_detected = _ensure_int(
        parsed_snapshot_dict.get("row_count", len(normalized_rows)),
        field_name="row_count",
    )
    row_count_valid = _ensure_int(
        parsed_snapshot_dict.get("row_count_valid", len(normalized_rows)),
        field_name="row_count_valid",
    )
    row_count_rejected = _ensure_int(
        parsed_snapshot_dict.get("row_count_rejected", 0),
        field_name="row_count_rejected",
    )

    if not normalized_rows:
        raise VentaTotalRepositoryError(
            "No se puede persistir un snapshot Venta Total sin rows válidas."
        )

    try:
        _apply_optional_advisory_lock(advisory_lock_key=advisory_lock_key)

        existing_snapshot = _fetch_existing_snapshot_by_upload(
            warehouse_upload_id=warehouse_upload_id
        )
        if existing_snapshot is not None:
            db.session.rollback()
            return _build_already_ingested_result(snapshot=existing_snapshot)

        canonicality_decision = _resolve_canonicality_decision(
            business_date=business_date_value,
            snapshot_kind=snapshot_kind,
            captured_at=captured_at_value,
            row_count_valid=row_count_valid,
            row_count_rejected=row_count_rejected,
            canonicality_resolver=canonicality_resolver,
        )

        snapshot = _insert_snapshot_header(
            warehouse_upload_id=warehouse_upload_id,
            report_type_key=report_type_key,
            business_date=business_date_value,
            captured_at=captured_at_value,
            snapshot_kind=snapshot_kind,
            is_canonical=bool(canonicality_decision["is_canonical"]),
            row_count_detected=row_count_detected,
            row_count_valid=row_count_valid,
            row_count_rejected=row_count_rejected,
        )

        rows_inserted = _insert_snapshot_rows(
            snapshot_id=snapshot.id,
            rows=normalized_rows,
        )

        if canonicality_decision["replace_existing_canonical"]:
            _clear_all_existing_canonical_snapshots_for_day(
                business_date=business_date_value,
                snapshot_kind=snapshot_kind,
                exclude_snapshot_id=snapshot.id,
            )

            _set_snapshot_canonical_state(
                snapshot=snapshot,
                is_canonical=True,
            )
            
        _prepare_month_close_forecast(snapshot)
        db.session.commit()

        if (
            snapshot.is_canonical
            and snapshot.snapshot_kind == "daily"
        ):
            _reconcile_contact_center_purchases_best_effort(
                snapshot_id=int(snapshot.id),
            )

        return {
            "status": "ingested",
            "was_idempotent": False,
            "snapshot_id": snapshot.id,
            "warehouse_upload_id": snapshot.warehouse_upload_id,
            "report_type_key": snapshot.report_type_key,
            "business_date": snapshot.business_date.isoformat(),
            "captured_at": snapshot.captured_at.isoformat(),
            "snapshot_kind": snapshot.snapshot_kind,
            "is_canonical": snapshot.is_canonical,
            "row_count_detected": snapshot.row_count_detected,
            "row_count_valid": snapshot.row_count_valid,
            "row_count_rejected": snapshot.row_count_rejected,
            "rows_inserted": rows_inserted,
            "metadata": {
                "canonicality_reason": canonicality_decision["reason"],
                "existing_canonical_snapshot_id": canonicality_decision[
                    "existing_canonical_snapshot_id"
                ],
            },
        }

    except IntegrityError as exc:
        db.session.rollback()

        existing_snapshot = _fetch_existing_snapshot_by_upload(
            warehouse_upload_id=warehouse_upload_id
        )
        if existing_snapshot is not None:
            return _build_already_ingested_result(snapshot=existing_snapshot)

        raise VentaTotalRepositoryError(
            "Falló la persistencia estructurada de Venta Total por conflicto de integridad."
        ) from exc

    except Exception as exc:
        db.session.rollback()
        if isinstance(exc, VentaTotalRepositoryError):
            raise
        raise VentaTotalRepositoryError(
            "Falló la persistencia estructurada de Venta Total."
        ) from exc