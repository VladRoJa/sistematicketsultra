"""Manual, bounded provider collection; no send endpoint.

Run with an explicitly selected database and a separate read:costs API key.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import time
from datetime import date, datetime

from sqlalchemy import create_engine
from app.integrations.iventas.costs_client import fetch_iventas_costs_raw, validate_period
from app.services.marketing_iventas_consumption_snapshot import read_latest_observation, store_observation
from app.services.marketing_iventas_costs_scheduler_service import CDMX, candidate_periods, needs_capture


def collect_periods(engine, key, periods, *, backfill=False, now=None, fetch=None, sleep=None):
    now = now or datetime.now(CDMX)
    fetch = fetch or fetch_iventas_costs_raw
    sleep = sleep or time.sleep
    attempted = False
    results = []
    for start, end in periods:
        validate_period(start, end, today=now.date())
        if backfill:
            with engine.connect() as conn:
                latest = read_latest_observation(conn, start, end)
            if not needs_capture(latest, end, now):
                results.append((start, end, "SKIPPED", None))
                continue
        if attempted:
            sleep(65)
        attempted = True
        raw = fetch(key, start, end)
        with engine.begin() as conn:
            result = store_observation(conn, raw, start, end)
        results.append((start, end, "COMPLETE" if result["complete"] else "PARTIAL", result))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="start", type=date.fromisoformat)
    parser.add_argument("--to", dest="end", type=date.fromisoformat)
    parser.add_argument("--backfill", action="store_true", help="Current MTD and missing closed months")
    parser.add_argument("--prompt-key", action="store_true", help="Read credential in interactive terminal without echo")
    parser.add_argument("--apply", action="store_true", help="Persist in explicitly configured DB")
    args = parser.parse_args()
    if not args.apply:
        parser.error("Se requiere --apply para guardar una observacion.")
    if args.backfill and (args.start or args.end):
        parser.error("--backfill no se combina con fechas.")
    if not args.backfill and (not args.start or not args.end):
        parser.error("Especifica ambas fechas o --backfill.")
    db_url = os.environ.get("IVENTAS_COSTS_DATABASE_URI")
    if not db_url:
        parser.error("Configura la base destino explicita.")
    key = os.environ.get("IVENTAS_COSTS_API_KEY")
    if args.prompt_key:
        if not sys.stdin.isatty():
            parser.error("--prompt-key requiere una terminal interactiva.")
        key = getpass.getpass("Clave API iVentas read:costs: ").strip()
    if not key:
        parser.error("Configura la credencial especifica de costos.")
    now = datetime.now(CDMX)
    periods = candidate_periods(now.date()) if args.backfill else [(args.start, args.end)]
    engine = create_engine(db_url)
    try:
        for start, end, status, result in collect_periods(engine, key, periods, backfill=args.backfill, now=now):
            print(f"{start}..{end}: {status}", flush=True)
    except Exception as exc:
        print("Captura interrumpida; error_type=" + type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
