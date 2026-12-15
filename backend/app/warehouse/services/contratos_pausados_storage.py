"""Internal RAW evidence; does not certify present contract status."""
from __future__ import annotations

from app.extensions import db
from app.models.warehouse import ContractPauseCaptureORM
from app.services.marketing_contract_pause_preview import identity_digest
from app.utils.warehouse_audit import log_warehouse_audit
from app.warehouse.services.contratos_pausados_extractor import PauseCapture
from app.warehouse.services.contratos_pausados_parser import PauseReportInvalid, parse_report
from app.warehouse.services.warehouse_document_upload_service import create_warehouse_document_upload

REPORT_TYPE = "contratos_pausados"


def persist_contract_pause_capture(capture: PauseCapture, *, actor_id: int) -> dict:
    """Store exact response bytes; called only by a trusted internal job."""
    report = capture.report
    verified = parse_report(capture.raw, date_from=report.date_from,
                            date_to=report.date_to, encoding=capture.encoding)
    if verified != report or capture.captured_at.utcoffset() is None:
        raise PauseReportInvalid("CAPTURE_EVIDENCE_INVALID")
    metadata = {
        "capture_kind": "GASCA_PAUSE_EVENTS",
        "captured_at": capture.captured_at.isoformat(),
        "encoding": capture.encoding,
        "sha256": report.sha256,
        "date_from": report.date_from.isoformat(),
        "date_to": report.date_to.isoformat(),
        "row_count": len(report.rows),
        "unique_member_count": len(report.reported_member_ids),
        "branch_count": len({r.branch_raw for r in report.rows}),
        "current_state_certified": False,
    }
    upload = create_warehouse_document_upload(
        report_type_key=REPORT_TYPE,
        original_filename=f"{REPORT_TYPE}_{report.date_from}_{report.date_to}.txt",
        content_type="application/octet-stream",
        file_bytes=capture.raw,
        uploaded_by_user_id=actor_id,
        date_from=report.date_from,
        date_to=report.date_to,
        audit_details=metadata,
        _internal_contract_pause=True,
    )
    # Every successful capture gets fresh evidence even when identical RAW is reused.
    try:
        members = sorted(report.reported_member_ids)
        snapshot = ContractPauseCaptureORM(
            warehouse_upload_id=upload["warehouse_upload_id"], actor_id=actor_id,
            captured_at=capture.captured_at, date_from=report.date_from, date_to=report.date_to,
            raw_sha256=report.sha256, identity_sha256=identity_digest(members),
            row_count=len(report.rows), member_count=len(members), member_ids=members,
        )
        db.session.add(snapshot)
        db.session.flush()
        capture_id = int(snapshot.id)
        metadata.update(capture_id=capture_id, identity_sha256=snapshot.identity_sha256)
        log_warehouse_audit(action="CONTRACT_PAUSE_CAPTURED", performed_by_user_id=actor_id,
                            upload_id=upload["warehouse_upload_id"], details=metadata)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {"warehouse_upload_id": upload["warehouse_upload_id"],
            "duplicate_detected": upload["duplicate_detected"], **metadata}
