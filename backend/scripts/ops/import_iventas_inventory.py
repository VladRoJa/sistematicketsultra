"""Import a completed, sanitized iVentas inventory export into an explicitly selected DB."""
import argparse
import os
from pathlib import Path
from sqlalchemy import create_engine
from app.services.marketing_iventas_inventory_snapshot import parse_inventory, store_inventory


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("file", type=Path)
    cli.add_argument("--expected-branches", type=int, required=True)
    cli.add_argument("--apply", action="store_true")
    args = cli.parse_args()
    raw = args.file.read_text(encoding="utf-8-sig")
    inventory = parse_inventory(raw)
    if inventory["branch_count"] != args.expected_branches:
        raise SystemExit("Unexpected branch coverage; nothing imported.")
    print("BRANCHES", inventory["branch_count"], "PAIRS", len(inventory["pairs"]),
          "OBSERVED_AT", inventory["observed_at"].isoformat())
    if not args.apply:
        print("Preview only; no database access.")
        return
    uri = os.environ.get("IVENTAS_COSTS_DATABASE_URI")
    if not uri:
        raise SystemExit("Set IVENTAS_COSTS_DATABASE_URI explicitly.")
    engine = create_engine(uri)
    try:
        with engine.begin() as conn:
            print("CREATED", store_inventory(conn, raw))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
