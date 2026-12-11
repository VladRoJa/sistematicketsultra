"""MR-01 historical source gate. No database, no provider, no writes.

Validate selected RAW evidence before any Warehouse publication. The two
explicit recovery cuts prefer retry-01; originals are never modified.
"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
from typing import Callable

METHOD = "gasca-socios-activos-retrospective-v1"
REPORT_TYPE = "socios_activos_historical_monthly"
SNAPSHOT_KIND = "historical_monthly"
RECOVERED = frozenset({date(2021, 6, 30), date(2024, 5, 31)})


@dataclass(frozen=True, slots=True)
class RawEvidence:
    cutoff: date
    path: Path
    captured_at: datetime
    sha256: str
    status: str
    rows: int
    kpi: int
    future_entries: int


def expected_cuts(start: date, end: date):
    if start > end or start.day != 1 or end.day != monthrange(end.year, end.month)[1]:
        raise ValueError("expected first day and final month end")
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield date(y, m, monthrange(y, m)[1])
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_evidence(root: Path, cutoff: date) -> RawEvidence:
    directory = root / "retry-01" if cutoff in RECOVERED else root
    path = directory / f"socios_activos_{cutoff.isoformat()}.xlsx"
    manifest = path.with_suffix(".json")
    if not path.is_file() or not manifest.is_file() or path.is_symlink() or manifest.is_symlink():
        raise ValueError("missing or unsafe selected evidence")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("selected evidence outside root")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (data.get("method") != METHOD or data.get("cutoff") != cutoff.isoformat()
            or data.get("historical_reconstruction") is not True
            or data.get("warehouse_published") is not False
            or data.get("sha256") != digest(path)
            or data.get("bytes") != path.stat().st_size):
        raise ValueError("manifest provenance or integrity mismatch")
    captured = datetime.fromisoformat(data["captured_at"])
    if captured.utcoffset() is None or captured.date() <= cutoff:
        raise ValueError("invalid retrospective capture timestamp")
    stats = data["profile"]
    status = data["status"]
    reasons = stats["review_reasons"]
    future = stats["entry_after_cutoff"]
    if status == "RAW_VALIDATED":
        if reasons or future:
            raise ValueError("inconsistent validated status")
    elif status == "REVIEW_REQUIRED":
        if reasons != ["entry_after_cutoff"] or not future > 0:
            raise ValueError("unresolved issue beyond future entry")
    else:
        raise ValueError("unrecognized evidence status")
    for key in ("rows", "valid", "detected", "rejected", "kpi", "missing_id",
                "duplicate_id_rows", "missing_entry", "payment_after_cutoff",
                "expired_before_cutoff", "entry_after_cutoff"):
        if type(stats[key]) is not int or stats[key] < 0:
            raise ValueError("invalid manifest count")
    if not (0 < stats["rows"] == stats["valid"] == stats["detected"]
            and stats["kpi"] <= stats["rows"] and future <= stats["rows"]):
        raise ValueError("inconsistent row counts")
    if any(stats[key] for key in ("rejected", "missing_id", "duplicate_id_rows",
                                  "missing_entry", "payment_after_cutoff",
                                  "expired_before_cutoff")):
        raise ValueError("unresolved data quality issue")
    return RawEvidence(cutoff, path, captured, data["sha256"], status,
                       stats["rows"], stats["kpi"], future)


def assess_rows(rows, cutoff: date) -> dict:
    """Preserve raw facts; future entry is UNKNOWN, not a cancellation."""
    ids = set()
    counts = dict(rows=0, kpi=0, future_entries=0, future_entries_kpi=0,
                  eligible_kpi=0, eligible_non_kpi=0)
    for row in rows:
        if (not row.id_socio or row.id_socio in ids
                or row.fecha_ingreso_local is None
                or row.fecha_vencimiento_date < cutoff
                or (row.fecha_ultimo_pago_local is not None
                    and row.fecha_ultimo_pago_local.date() > cutoff)):
            raise ValueError("row identity or chronology is not eligible for staging")
        ids.add(row.id_socio)
        counts["rows"] += 1
        counts["kpi"] += int(row.aplica_kpi)
        if row.fecha_ingreso_local.date() > cutoff:
            counts["future_entries"] += 1
            counts["future_entries_kpi"] += int(row.aplica_kpi)
        else:
            counts["eligible_kpi" if row.aplica_kpi else "eligible_non_kpi"] += 1
    return counts


def validate_parsed(evidence: RawEvidence, parse: Callable) -> dict:
    # Read bytes once and validate the exact payload passed to the parser.
    payload = evidence.path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != evidence.sha256:
        raise ValueError("raw changed after selection")
    parsed = parse(file_bytes=payload)
    counts = assess_rows(parsed.rows, evidence.cutoff)
    if (parsed.row_count_rejected != 0
            or parsed.row_count_detected != evidence.rows
            or parsed.row_count_valid != evidence.rows
            or counts["rows"] != evidence.rows
            or counts["kpi"] != evidence.kpi
            or counts["future_entries"] != evidence.future_entries):
        raise ValueError("manifest does not match parsed evidence")
    return counts


def scan(root: Path, cuts, parse: Callable) -> list[dict]:
    results = []
    hashes = set()
    for cutoff in cuts:
        try:
            evidence = read_evidence(root, cutoff)
            if evidence.sha256 in hashes:
                raise ValueError("duplicate file across cuts")
            counts = validate_parsed(evidence, parse)
            hashes.add(evidence.sha256)
            results.append({"cutoff": cutoff.isoformat(),
                            "state": "PARTIAL" if evidence.future_entries else "RAW_READY",
                            "source": "retry-01" if cutoff in RECOVERED else "original",
                            **counts})
        except Exception as exc:
            # No exception text, paths, identities or raw rows in output.
            results.append({"cutoff": cutoff.isoformat(), "state": "BLOCKED",
                            "reason": type(exc).__name__})
    return results


def main() -> int:
    import argparse
    from collections import Counter
    from app.warehouse.services.socios_activos_parser import parse_socios_activos_xlsx
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True)
    p.add_argument("--start", default="2020-01")
    p.add_argument("--end", default="2026-11")
    a = p.parse_args()
    start = date.fromisoformat(a.start + "-01")
    last = date.fromisoformat(a.end + "-01")
    end = last.replace(day=monthrange(last.year, last.month)[1])
    results = scan(Path(a.root), expected_cuts(start, end), parse_socios_activos_xlsx)
    for result in results:
        print(json.dumps(result, sort_keys=True), flush=True)
    summary = dict(Counter(r["state"] for r in results))
    print("SUMMARY " + json.dumps(summary, sort_keys=True), flush=True)
    return 2 if summary.get("BLOCKED") else 0


if __name__ == "__main__":
    raise SystemExit(main())
