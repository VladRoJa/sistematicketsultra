"""Operator-only RAW reconciliation; dry run unless --apply is explicit."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from app import create_app
from app.extensions import db
from app.models.warehouse import (
    SociosActivosSnapshotORM as Snapshot,
    SociosActivosSnapshotRowORM as Row,
    WarehouseUploadORM as Upload,
)
from app.utils.warehouse_audit import log_warehouse_audit
from app.warehouse.services.socios_activos_ingestion_service import _load_upload_document
from app.warehouse.services.socios_activos_parser import parse_socios_activos_xlsx
from app.warehouse.services.socios_activos_repository import _normalize_parsed_snapshot

ACTION = "ACTIVOS_FOOTER_RECONCILED"


def _counts(snapshot):
    return {name: getattr(snapshot, name) for name in (
        "row_count_detected", "row_count_valid", "row_count_rejected",
    )}


def validate_reconciliation(snapshot, parsed, persisted_rows):
    """Prove all originally valid rows match the RAW, without re-inserting them."""
    expected, after = _normalize_parsed_snapshot(parsed)
    ignored = parsed.data_quality_counts.get("ignored_non_business_rows", 0)
    before = _counts(snapshot)
    if after["row_count_rejected"] != 0 or ignored <= 0:
        raise RuntimeError("RAW must contain ignored non-business rows and zero genuine rejects")
    legacy = {**after, "row_count_detected": after["row_count_detected"] + ignored,
              "row_count_rejected": ignored}
    if before not in (legacy, after):
        raise RuntimeError("Snapshot counts do not match the verified old/new parser results")
    if len(persisted_rows) != len(expected):
        raise RuntimeError("Persisted row count differs from RAW")
    for actual, wanted in zip(persisted_rows, expected):
        if any(getattr(actual, key) != value for key, value in wanted.items()):
            # Never include member data in output or audit.
            raise RuntimeError("Persisted business content differs from RAW")
    return before, after, ignored


def reconcile_snapshot(snapshot_id, *, apply=False, actor_id=None):
    query = db.session.query(Snapshot).filter(Snapshot.id == snapshot_id)
    if apply:
        query = query.with_for_update()
    snapshot = query.one()
    if (snapshot.report_type_key != "socios_activos"
            or snapshot.snapshot_kind != "daily" or not snapshot.is_canonical):
        raise RuntimeError("Expected canonical daily Socios Activos snapshot")
    upload = db.session.get(Upload, snapshot.warehouse_upload_id)
    if upload is None:
        raise RuntimeError("Missing source upload")
    doc = _load_upload_document(warehouse_upload_id=upload.id)
    if (doc.report_type_key != snapshot.report_type_key
            or doc.cutoff_date != snapshot.cutoff_date):
        raise RuntimeError("RAW metadata differs from snapshot")
    data = doc.file_bytes if doc.file_bytes is not None else Path(doc.file_path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != upload.file_hash_sha256:
        raise RuntimeError("RAW SHA-256 mismatch")
    parsed = parse_socios_activos_xlsx(file_bytes=data)
    rows_query = db.session.query(Row).filter(Row.snapshot_id == snapshot.id).order_by(Row.row_index)
    if apply:
        rows_query = rows_query.with_for_update(read=True)
    before, after, ignored = validate_reconciliation(snapshot, parsed, rows_query.all())
    evidence = {
        "snapshot_id": int(snapshot.id), "warehouse_upload_id": int(upload.id),
        "cutoff_date": snapshot.cutoff_date.isoformat(), "raw_sha256": digest,
        "before": before, "after": after, "ignored_non_business_rows": ignored,
        "verified_business_rows": after["row_count_valid"], "business_rows_changed": 0,
    }
    if before == after:
        return {**evidence, "status": "ALREADY_RECONCILED"}
    if not apply:
        return {**evidence, "status": "DRY_RUN_READY"}
    if not isinstance(actor_id, int) or actor_id <= 0:
        raise RuntimeError("Valid configured Warehouse system actor required")
    snapshot.row_count_detected = after["row_count_detected"]
    snapshot.row_count_rejected = after["row_count_rejected"]
    snapshot.updated_at = datetime.now(timezone.utc)
    log_warehouse_audit(action=ACTION, performed_by_user_id=actor_id,
                        upload_id=upload.id, details=evidence)
    return {**evidence, "status": "RECONCILED"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot-id", type=int, action="append", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    ids = sorted(set(args.snapshot_id))
    if any(i <= 0 for i in ids):
        parser.error("Snapshot IDs must be positive")
    app = create_app()
    with app.app_context():
        try:
            actor = app.config.get("WAREHOUSE_INTERNAL_SYSTEM_USER_ID")
            results = [reconcile_snapshot(i, apply=args.apply, actor_id=actor) for i in ids]
            if args.apply:
                db.session.commit()
            else:
                db.session.rollback()
            print(json.dumps({"apply": args.apply, "results": results}, indent=2))
        except Exception:
            db.session.rollback()
            raise
        finally:
            db.session.remove()


if __name__ == "__main__":
    main()
