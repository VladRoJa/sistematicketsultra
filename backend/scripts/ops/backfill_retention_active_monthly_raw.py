"""Manual, RAW-only historical roster backfill. Never publishes or ingests.

Use a private mounted directory and the existing Gasca credentials/config.
A historical query is retrospective evidence, not an original daily snapshot.
"""
from __future__ import annotations

import argparse
from calendar import monthrange
from datetime import date, datetime
import hashlib
import json
import os
import re
from pathlib import Path
import time

TZ_NAME = "America/Tijuana"
METHOD = "gasca-socios-activos-retrospective-v1"


def local_now() -> datetime:
    import pytz  # Same timezone provider as the existing Gasca runner.
    return datetime.now(pytz.timezone(TZ_NAME))


def month_ends(start: str, end: str, *, today: date) -> list[date]:
    def month(value: str) -> date:
        result = date.fromisoformat(value + "-01")
        if result.strftime("%Y-%m") != value:
            raise ValueError("expected YYYY-MM")
        return result

    first, last = month(start), month(end)
    if first > last or first < date(2020, 1, 1):
        raise ValueError("invalid month range")
    result = []
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        cutoff = date(y, m, monthrange(y, m)[1])
        if cutoff >= today:
            raise ValueError("only completed past months are supported")
        result.append(cutoff)
        y, m = (y+1, 1) if m == 12 else (y, m+1)
    return result


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def profile(parsed, cutoff: date) -> dict:
    rows = parsed.rows
    ids = [r.id_socio for r in rows]
    distinct = set(ids)
    branches = {r.sucursal_raw for r in rows}
    result = {
        "rows": len(rows),
        "valid": parsed.row_count_valid,
        "detected": parsed.row_count_detected,
        "rejected": parsed.row_count_rejected,
        "kpi": sum(r.aplica_kpi for r in rows),
        "branches": len(branches),
        "missing_id": sum(not r.id_socio or not r.id_socio.strip() for r in rows),
        "duplicate_id_rows": len(ids)-len(distinct),
        "missing_entry": sum(r.fecha_ingreso_local is None for r in rows),
        "entry_after_cutoff": sum(r.fecha_ingreso_local is not None
                                  and r.fecha_ingreso_local.date() > cutoff for r in rows),
        "payment_after_cutoff": sum(r.fecha_ultimo_pago_local is not None
                                    and r.fecha_ultimo_pago_local.date() > cutoff for r in rows),
        "expired_before_cutoff": sum(r.fecha_vencimiento_date < cutoff for r in rows),
        "ids_sha256": hashlib.sha256(",".join(sorted(distinct)).encode()).hexdigest(),
    }
    problems = [
        key for key in ("rejected", "missing_id", "duplicate_id_rows",
                        "missing_entry", "entry_after_cutoff", "payment_after_cutoff",
                        "expired_before_cutoff") if result[key]
    ]
    if not rows or not branches:
        problems.append("empty_population")
    if result["rows"] != result["valid"] or result["detected"] != result["valid"] + result["rejected"]:
        problems.append("row_count_mismatch")
    result["review_reasons"] = problems
    return result


def verified_existing(raw: Path, manifest: Path, cutoff: date) -> dict:
    if not raw.is_file() or not manifest.is_file():
        raise ValueError("incomplete prior capture: review files before resuming")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (data.get("method") != METHOD or data.get("cutoff") != cutoff.isoformat()
            or data.get("status") != "RAW_VALIDATED"
            or data.get("sha256") != sha256_file(raw)):
        raise ValueError("existing capture not validated: manual review required")
    return data


def write_manifest(path: Path, data: dict) -> None:
    temp = path.with_suffix(".json.tmp")
    with temp.open("x", encoding="utf-8") as out:
        json.dump(data, out, indent=2, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    temp.replace(path)


class CaptureStageError(RuntimeError):
    def __init__(self, stage: str, cause: Exception):
        self.stage = stage
        self.reason = type(cause).__name__
        # Known errors from the runner have controlled messages; classify
        # without printing raw exception text or provider data.
        message = str(cause)
        if "no se encontró exactamente un campo" in message:
            self.reason = "CUTOFF_FIELD_NOT_FOUND"
        elif "no conservó" in message:
            self.reason = "CUTOFF_VALUE_CHANGED"
        elif "No se pudo seleccionar tipo de reporte" in message:
            self.reason = "REPORT_OPTION_NOT_FOUND"
        elif "no apareció una tabla exportable" in message:
            self.reason = "NO_EXPORTABLE_TABLE"
        super().__init__(stage, self.reason)


def matches_cutoff(value: str, cutoff: date) -> bool:
    # All requested cuts are month ends (day > 12), so numeric D/M vs M/D
    # is unambiguous. Never accept a different calendar date.
    if cutoff.day <= 12:
        return False
    value = value.strip()
    if not re.fullmatch(r"[0-9/.-]{6,10}", value):
        return False
    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d",
                "%m/%d/%y", "%d/%m/%y", "%d.%m.%Y", "%d-%m-%Y"):
        try:
            if datetime.strptime(value, fmt).date() == cutoff:
                return True
        except ValueError:
            pass
    return False


def safe_date_value(value: str) -> str:
    return value if re.fullmatch(r"[0-9/ ._-]{0,20}", value) else "<non_numeric>"


def set_historical_cutoff(page, cutoff: date) -> None:
    field = page.locator("#txtFechaFn input")
    field.wait_for(state="visible", timeout=20_000)
    if field.count() != 1:
        raise ValueError("no se encontró exactamente un campo de corte")
    kind = field.get_attribute("type") or "text"
    formats = ("%Y-%m-%d",) if kind == "date" else (
        "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d", "%m/%d/%y", "%d/%m/%y"
    )
    for fmt in formats:
        candidate = cutoff.strftime(fmt)
        field.fill(candidate)
        field.press("Tab")
        actual = field.input_value().strip()
        print(f"{cutoff} DATE_INPUT expected={candidate} actual={safe_date_value(actual)}",
              flush=True)
        if matches_cutoff(actual, cutoff):
            return
    # Date masks sometimes require individual keyboard events rather than fill.
    if kind != "date":
        for fmt in ("%m/%d/%Y", "%d/%m/%Y"):
            candidate = cutoff.strftime(fmt)
            field.click()
            field.press("Control+a")
            field.press("Backspace")
            field.press_sequentially(candidate, delay=60)
            field.press("Tab")
            actual = field.input_value().strip()
            print(f"{cutoff} DATE_KEYS expected={candidate} actual={safe_date_value(actual)}",
                  flush=True)
            if matches_cutoff(actual, cutoff):
                return
    raise ValueError("el campo de corte no conservó la fecha solicitada")


def download(page, runtime, cutoff: date, path: Path, runner) -> None:
    # Deliberately separate from the current-only daily runner. Never override
    # its guard, contractual path, daily metadata or canonical promotion.
    stage = "navigate"
    try:
        page.goto(runtime.reportes_url, timeout=120_000)
        page.wait_for_load_state("networkidle")
        stage = "select_report"
        runner._seleccionar_tipo_reporte(page, "Reporte Socios Activos")
        stage = "set_cutoff"
        set_historical_cutoff(page, cutoff)
        stage = "generate"
        runner._click_boton_generar(page)
        stage = "wait_table"
        runner._esperar_tabla_socios_activos(page=page, timeout_seconds=120)
        stage = "verify_cutoff"
        actual = page.locator("#txtFechaFn input").input_value().strip()
        if not matches_cutoff(actual, cutoff):
            print(f"{cutoff} DATE_AFTER_GENERATE actual={safe_date_value(actual)}", flush=True)
            raise ValueError("el campo de corte no conservó la fecha solicitada")
        stage = "download"
        runner._descargar_excel_desde_tabla(page=page, nombre_reporte="Reporte Socios Activos",
                                           destination_path=path)
        runner._validate_socios_activos_downloaded_xlsx(path)
    except Exception as exc:
        raise CaptureStageError(stage, exc) from exc


def run(args, cutoffs: list[date]) -> int:
    # Linux container is the supported execution environment.
    import fcntl
    from flask import Flask
    from app.warehouse.services import gasca_single_report_runner_impl as runner
    from app.warehouse.services.socios_activos_parser import parse_socios_activos_xlsx

    os.umask(0o077)
    root = Path(args.output).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise ValueError("output directory must be private (chmod 700)")
    with (root / ".backfill.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seen: dict[str, str] = {}
        for manifest in sorted(root.glob("socios_activos_*.json")):
            try:
                cutoff = date.fromisoformat(manifest.stem.removeprefix("socios_activos_"))
                prior = verified_existing(manifest.with_suffix(".xlsx"), manifest, cutoff)
                fingerprint = prior["profile"]["ids_sha256"]
                if fingerprint in seen and seen[fingerprint] != cutoff.isoformat():
                    raise RuntimeError("conflicting validated population fingerprints")
                seen[fingerprint] = cutoff.isoformat()
            except (ValueError, KeyError, OSError):
                # Review artifacts are not eligible as verified evidence.
                continue

        pending = []
        failed = []
        skipped = 0
        for cutoff in cutoffs:
            raw = root / f"socios_activos_{cutoff.isoformat()}.xlsx"
            manifest = raw.with_suffix(".json")
            if raw.exists() or manifest.exists() or raw.with_suffix(".partial.xlsx").exists() or manifest.with_suffix(".json.tmp").exists():
                try:
                    prior = verified_existing(raw, manifest, cutoff)
                    print(f"{cutoff} SKIP_VERIFIED rows={prior['profile']['rows']}", flush=True)
                    skipped += 1
                except (ValueError, KeyError, OSError):
                    print(f"{cutoff} REVIEW_EXISTING; preserved", flush=True)
                    failed.append(cutoff.isoformat())
            else:
                pending.append((cutoff, raw, manifest))
        if args.pilot:
            pilot = date.fromisoformat(args.pilot)
            if pilot not in cutoffs:
                raise ValueError("pilot must be a requested month end")
            if pilot.isoformat() in failed:
                print("PILOT_BLOCKED: existing evidence needs review", flush=True)
                return 2
            pending.sort(key=lambda item: (item[0] != pilot, item[0]))
        if not pending:
            print(f"SUMMARY validated=0 skipped={skipped} pending={len(failed)} dates={failed}", flush=True)
            return 2 if failed else 0

        successes = 0
        consecutive_failures = 0
        with Flask("retention_historical_raw").app_context():
            runtime = runner._resolve_runtime_config()
            runtime.show_browser = False
            with runner._authenticated_page(runtime) as page:
                for cutoff, raw, manifest in pending:
                    partial = raw.with_suffix(".partial.xlsx")
                    started = local_now()
                    status = "FAILED"
                    reason = "unknown"
                    try:
                        download(page, runtime, cutoff, partial, runner)
                        partial.chmod(0o600)
                        partial.replace(raw)
                        parsed = parse_socios_activos_xlsx(file_path=str(raw))
                        stats = profile(parsed, cutoff)
                        previous = seen.get(stats["ids_sha256"])
                        if previous and previous != cutoff.isoformat():
                            stats["review_reasons"].append("identical_population_other_cutoff")
                        status = "REVIEW_REQUIRED" if stats["review_reasons"] else "RAW_VALIDATED"
                        meta = {
                            "method": METHOD, "cutoff": cutoff.isoformat(),
                            "capture_started_at": started.isoformat(),
                            "captured_at": local_now().isoformat(),
                            "sha256": sha256_file(raw), "bytes": raw.stat().st_size,
                            "status": status, "profile": stats,
                            "historical_reconstruction": True,
                            "warehouse_published": False,
                        }
                        write_manifest(manifest, meta)
                        print(f"{cutoff} {status} rows={stats['rows']} kpi={stats['kpi']} "
                              f"branches={stats['branches']} reasons={stats['review_reasons']}", flush=True)
                        if status == "RAW_VALIDATED":
                            seen[stats["ids_sha256"]] = cutoff.isoformat()
                            successes += 1
                    except Exception as exc:
                        status = "FAILED"
                        reason = (f"{exc.stage}:{exc.reason}" if isinstance(exc, CaptureStageError)
                                  else type(exc).__name__)
                        print(f"{cutoff} FAILED {reason}; review private artifacts", flush=True)
                        # Append safe failure metadata; do not overwrite raw or manifests.
                        with (root / "failures.jsonl").open("a", encoding="utf-8") as out:
                            out.write(json.dumps({"cutoff": cutoff.isoformat(), "at": local_now().isoformat(),
                                                  "reason": reason})+"\n")
                    if status != "RAW_VALIDATED":
                        failed.append(cutoff.isoformat())
                        consecutive_failures = consecutive_failures + 1 if status == "FAILED" else 0
                        if args.pilot == cutoff.isoformat():
                            print("PILOT_FAILED: range not started", flush=True)
                            return 2
                        if consecutive_failures >= 5:
                            print("STOP_SYSTEMIC: five consecutive execution failures; resume after diagnosis", flush=True)
                            break
                    else:
                        consecutive_failures = 0
                    time.sleep(args.pause)
        not_attempted = len(cutoffs)-skipped-successes-len(failed)
        print(f"SUMMARY validated={successes} skipped={skipped} pending={len(failed)} "
              f"not_attempted={not_attempted} dates={failed}", flush=True)
        return 2 if failed or not_attempted else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2020-01")
    parser.add_argument("--end", default="2026-11")
    parser.add_argument("--output", required=True)
    parser.add_argument("--pause", type=float, default=10)
    parser.add_argument("--pilot", help="month-end YYYY-MM-DD to validate before the rest")
    parser.add_argument("--execute", action="store_true", help="explicitly authorize downloads")
    args = parser.parse_args()
    try:
        cutoffs = month_ends(args.start, args.end, today=local_now().date())
        if not 5 <= args.pause <= 300:
            raise ValueError("pause must be 5–300 seconds")
        print(f"RAW ONLY: {len(cutoffs)} cortes {cutoffs[0]} .. {cutoffs[-1]}", flush=True)
        if not args.execute:
            print("PLAN ONLY: no login, downloads or writes")
            return 0
        return run(args, cutoffs)
    except (ValueError, OSError) as exc:
        # Only controlled validation strings; avoid file contents.
        print(f"BLOCKED: {type(exc).__name__}; review arguments/private directory", flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
