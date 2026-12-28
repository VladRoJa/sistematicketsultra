from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import json
import unittest

from scripts.ops.preflight_retention_historical_monthly import (
    METHOD, expected_cuts, read_evidence, assess_rows, validate_parsed, scan,
)

D = date.fromisoformat


def row(id="1", entry="2025-01-01", kpi=True):
    return SimpleNamespace(id_socio=id, aplica_kpi=kpi,
        fecha_ingreso_local=datetime.fromisoformat(entry),
        fecha_vencimiento_date=D("2026-12-31"), fecha_ultimo_pago_local=None)


def fixture(root, cutoff, future=0):
    p = root / f"socios_activos_{cutoff}.xlsx"
    p.write_bytes(b"synthetic " + str(cutoff).encode())
    stats = dict(rows=2, valid=2, detected=2, rejected=0, kpi=2,
                 missing_id=0, duplicate_id_rows=0, missing_entry=0,
                 payment_after_cutoff=0, expired_before_cutoff=0,
                 entry_after_cutoff=future,
                 review_reasons=["entry_after_cutoff"] if future else [])
    meta = dict(method=METHOD, cutoff=str(cutoff),
                captured_at="2026-12-03T12:00:00-08:00",
                historical_reconstruction=True, warehouse_published=False,
                sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                bytes=p.stat().st_size, profile=stats,
                status="REVIEW_REQUIRED" if future else "RAW_VALIDATED")
    p.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
    return p


class TestHistoricalEvidence(unittest.TestCase):
    def test_calendar(self):
        cuts = list(expected_cuts(D("2020-01-01"), D("2026-11-30")))
        self.assertEqual(len(cuts), 83)
        self.assertEqual(cuts[1], D("2020-02-29"))

    def test_recovered_cut_uses_explicit_retry(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            cutoff = D("2021-06-30")
            fixture(root, cutoff)
            with self.assertRaises(ValueError):
                read_evidence(root, cutoff)
            (root / "retry-01").mkdir()
            chosen = fixture(root / "retry-01", cutoff)
            self.assertEqual(read_evidence(root, cutoff).path, chosen)

    def test_future_entry_unknown_not_eligible(self):
        cutoff = D("2025-11-30")
        rows = [row(), row("2", "2025-12-05")]
        result = assess_rows(rows, cutoff)
        self.assertEqual((result["kpi"], result["eligible_kpi"],
                          result["future_entries_kpi"]), (2, 1, 1))

    def test_duplicate_id_fails(self):
        with self.assertRaises(ValueError):
            assess_rows([row(), row()], D("2025-11-30"))

    def test_manifest_mismatch_blocks(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            cutoff = D("2025-11-30")
            p = fixture(root, cutoff)
            p.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                read_evidence(root, cutoff)

    def test_parse_reconciliation(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            cutoff = D("2025-11-30")
            fixture(root, cutoff, future=1)
            e = read_evidence(root, cutoff)
            good = lambda **kw: SimpleNamespace(rows=[row(),row("2","2025-12-05")],
                  row_count_valid=2,row_count_rejected=0,row_count_detected=2)
            self.assertEqual(validate_parsed(e,good)["future_entries"],1)
            self.assertEqual(scan(root,[cutoff],good)[0]["state"],"PARTIAL")
            bad = lambda **kw: SimpleNamespace(rows=[row(),row("2")],
                  row_count_valid=2,row_count_rejected=0,row_count_detected=2)
            self.assertEqual(scan(root,[cutoff],bad)[0]["state"],"BLOCKED")

if __name__ == "__main__":
    unittest.main()
