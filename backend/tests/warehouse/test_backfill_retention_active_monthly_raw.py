from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from scripts.ops.backfill_retention_active_monthly_raw import (
    METHOD, month_ends, profile, sha256_file, verified_existing, write_manifest,
    matches_cutoff, safe_date_value, set_historical_cutoff,
)

D = date.fromisoformat


def row(id="1", entry="2020-01-01", payment="2020-01-30", expiration="2020-02-01"):
    return SimpleNamespace(id_socio=id, sucursal_raw="TEST", aplica_kpi=True,
        fecha_ingreso_local=datetime.fromisoformat(entry) if entry else None,
        fecha_ultimo_pago_local=datetime.fromisoformat(payment) if payment else None,
        fecha_vencimiento_date=D(expiration))


def parsed(rows, rejected=0):
    return SimpleNamespace(rows=rows, row_count_valid=len(rows),
        row_count_rejected=rejected, row_count_detected=len(rows)+rejected)


class TestHistoricalActiveBackfill(unittest.TestCase):
    def test_83_months_and_leap(self):
        dates = month_ends("2020-01", "2026-11", today=D("2026-12-03"))
        self.assertEqual(len(dates), 83)
        self.assertEqual(dates[:2], [D("2020-01-31"), D("2020-02-29")])
        self.assertEqual(dates[-1], D("2026-11-30"))

    def test_open_month_and_invalid_range(self):
        for start,end in (("2026-12","2026-12"),("2019-12","2020-01"),
                          ("2020-02","2020-01"),("2020-1","2020-02")):
            with self.assertRaises(ValueError):
                month_ends(start,end,today=D("2026-12-03"))

    def test_month_end_date_formats(self):
        cutoff = D("2026-10-31")
        for value in ("10/31/2026", "31/10/2026", "2026-10-31", "10/31/26",
                      "31/10/26", "31.10.2026", "31-10-2026"):
            self.assertTrue(matches_cutoff(value, cutoff), value)
        for value in ("10/30/2026", "12/03/2026", "", "10/31/2025", "10/32/2026"):
            self.assertFalse(matches_cutoff(value, cutoff), value)
        self.assertFalse(matches_cutoff("01/02/2026", D("2026-01-02")))
        self.assertEqual(safe_date_value("unexpected text"), "<non_numeric>")

    def test_date_widget_normalization(self):
        class Field:
            value = ""
            def wait_for(self, **kwargs): pass
            def count(self): return 1
            def get_attribute(self, key): return "text"
            def fill(self, value): self.value = value
            def press(self, key):
                if key == "Tab":
                    self.value = "31/10/2026"
            def input_value(self): return self.value
        field = Field()
        set_historical_cutoff(SimpleNamespace(locator=lambda _: field), D("2026-10-31"))
        self.assertEqual(field.value, "31/10/2026")

    def test_good_profile(self):
        result = profile(parsed([row()]),D("2020-01-31"))
        self.assertEqual(result["review_reasons"],[])
        self.assertEqual(result["kpi"],1)

    def test_bad_profile(self):
        result = profile(parsed([row(), row(entry=None,payment="2020-02-01",
                    expiration="2020-01-30")], rejected=1), D("2020-01-31"))
        self.assertEqual(set(result["review_reasons"]),
                         {"duplicate_id_rows","missing_entry","payment_after_cutoff",
                          "expired_before_cutoff","rejected"})

    def test_empty(self):
        self.assertIn("empty_population",profile(parsed([]),D("2020-01-31"))["review_reasons"])

    def test_resume_hash_and_status(self):
        with TemporaryDirectory() as td:
            raw = Path(td)/"socios_activos_2020-01-31.xlsx"
            manifest = raw.with_suffix(".json")
            raw.write_bytes(b"synthetic")
            data = {"method":METHOD,"cutoff":"2020-01-31","status":"RAW_VALIDATED",
                    "sha256":sha256_file(raw),"profile":{"rows":1}}
            write_manifest(manifest,data)
            self.assertEqual(verified_existing(raw,manifest,D("2020-01-31")),data)
            raw.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verified_existing(raw,manifest,D("2020-01-31"))

    def test_missing_manifest(self):
        with TemporaryDirectory() as td:
            raw = Path(td)/"test.xlsx"
            raw.write_bytes(b"raw")
            with self.assertRaises(ValueError):
                verified_existing(raw,raw.with_suffix(".json"),D("2020-01-31"))

if __name__ == "__main__":
    unittest.main()
