"""No provider calls; operator reconciliation tests use synthetic RAW only."""
from dataclasses import replace
from datetime import date
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pandas as pd
import pytest

from app.models.warehouse import SociosActivosSnapshotORM, SociosActivosSnapshotRowORM
from app.warehouse.services.socios_activos_parser import (
    EXPECTED_SOCIOS_ACTIVOS_COLUMNS, parse_socios_activos_xlsx,
)
from app.warehouse.services.socios_activos_repository import _normalize_parsed_snapshot
from scripts.ops import reconcile_socios_activos_footer as service


def fixture():
    row=[1,123,"Synthetic",date(2026,11,1),date(2026,12,1),"BRANCH",
         "MENSUAL",599,date(2026,1,1),686,"6861000001",date(2026,1,1),
         "Si","synthetic@example.com",987654]
    matrix=[list(EXPECTED_SOCIOS_ACTIVOS_COLUMNS),row,
            ["Reporte generado: 30/11/2026"]+[None]*14]
    buffer=BytesIO()
    pd.DataFrame(matrix).to_excel(buffer,index=False,header=False)
    data=buffer.getvalue()
    parsed=parse_socios_activos_xlsx(file_bytes=data)
    expected,_=_normalize_parsed_snapshot(parsed)
    snapshot=NS(id=56,warehouse_upload_id=123,cutoff_date=date(2026,11,30),
                report_type_key="socios_activos",snapshot_kind="daily",is_canonical=True,
                row_count_detected=2,row_count_valid=1,row_count_rejected=1)
    return data,parsed,snapshot,[NS(**r) for r in expected]


def test_validated_footer_reconciliation_and_idempotency():
    _,parsed,snapshot,rows=fixture()
    before,after,ignored=service.validate_reconciliation(snapshot,parsed,rows)
    assert before["row_count_rejected"]==1 and after["row_count_rejected"]==0
    assert before["row_count_valid"]==after["row_count_valid"]==1
    assert after["row_count_detected"]==1 and ignored==1
    snapshot.row_count_detected=1
    snapshot.row_count_rejected=0
    assert service.validate_reconciliation(snapshot,parsed,rows)[:2]==(after,after)


@pytest.mark.parametrize("mutation",["count","row_count","row_hash","member_data","genuine_reject","no_footer"])
def test_reconciliation_refuses_unproved_metadata_changes(mutation):
    _,parsed,snapshot,rows=fixture()
    if mutation=="count":
        snapshot.row_count_detected=3
    elif mutation=="row_count":
        rows=[]
    elif mutation=="row_hash":
        rows[0].row_hash="f"*64
    elif mutation=="member_data":
        rows[0].aplica_kpi=False
    elif mutation=="genuine_reject":
        parsed=replace(parsed,row_count_detected=2,row_count_rejected=1)
    elif mutation=="no_footer":
        parsed=replace(parsed,data_quality_counts={})
    with pytest.raises(RuntimeError):
        service.validate_reconciliation(snapshot,parsed,rows)


def test_operator_dry_run_and_apply_are_separate_and_audited(monkeypatch):
    data,_,snapshot,rows=fixture()
    upload=NS(id=123,file_hash_sha256=sha256(data).hexdigest())
    session=Mock()
    snap_query=Mock()
    snap_query.filter.return_value=snap_query
    snap_query.with_for_update.return_value=snap_query
    snap_query.one.return_value=snapshot
    row_query=Mock()
    row_query.filter.return_value=row_query
    row_query.order_by.return_value=row_query
    row_query.with_for_update.return_value=row_query
    row_query.all.return_value=rows
    session.query.side_effect=lambda model: snap_query if model is SociosActivosSnapshotORM else row_query
    session.get.return_value=upload
    monkeypatch.setattr(service,"db",NS(session=session))
    monkeypatch.setattr(service,"_load_upload_document",lambda **kw:NS(
        report_type_key="socios_activos",cutoff_date=snapshot.cutoff_date,file_bytes=data))
    audit=Mock()
    monkeypatch.setattr(service,"log_warehouse_audit",audit)
    dry=service.reconcile_snapshot(56)
    assert dry["status"]=="DRY_RUN_READY" and snapshot.row_count_rejected==1
    audit.assert_not_called()
    upload.file_hash_sha256="f"*64
    with pytest.raises(RuntimeError,match="SHA-256"):
        service.reconcile_snapshot(56,apply=True,actor_id=1)
    audit.assert_not_called()
    upload.file_hash_sha256=sha256(data).hexdigest()
    with pytest.raises(RuntimeError,match="actor"):
        service.reconcile_snapshot(56,apply=True)
    assert snapshot.row_count_rejected==1
    applied=service.reconcile_snapshot(56,apply=True,actor_id=1)
    assert applied["status"]=="RECONCILED"
    assert snapshot.row_count_valid==1 and snapshot.row_count_detected==1 and snapshot.row_count_rejected==0
    assert snapshot.id==56 and snapshot.is_canonical
    assert audit.call_args.kwargs["action"]==service.ACTION
    assert audit.call_args.kwargs["details"]["business_rows_changed"]==0
    assert service.reconcile_snapshot(56,apply=True,actor_id=1)["status"]=="ALREADY_RECONCILED"
    audit.assert_called_once()
    session.commit.assert_not_called()  # CLI owns transaction
