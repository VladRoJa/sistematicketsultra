"""Retrieve official historical reference FIX quotes; explicit DB and apply only."""
import argparse
import os
from datetime import datetime, timedelta
from sqlalchemy import create_engine
from app.services.marketing_iventas_costs_scheduler_service import candidate_periods
from app.services.marketing_iventas_fx_service import CDMX, fetch_fix, has_fix_capture, store_fix


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply",action="store_true")
    args=parser.parse_args()
    now=datetime.now(CDMX)
    end=now.date() if now.hour>=13 else now.date()-timedelta(days=1)
    periods=sorted(candidate_periods(end))
    if not args.apply:
        for start,finish in periods:
            print("PREVIEW",start,finish)
        return
    uri=os.environ.get("IVENTAS_COSTS_DATABASE_URI")
    token=(os.environ.get("BANXICO_API_TOKEN") or "").strip()
    if not uri or not token:
        raise SystemExit("Set IVENTAS_COSTS_DATABASE_URI and BANXICO_API_TOKEN explicitly")
    engine=create_engine(uri)
    try:
        for start,finish in periods:
            with engine.connect() as conn:
                exists=has_fix_capture(conn,start,finish)
            if exists:
                print("EXISTS",start,finish)
                continue
            try:
                raw=fetch_fix(token,start,finish)
                with engine.begin() as conn:
                    created=store_fix(conn,raw,start,finish)
                print("OK",start,finish,"CREATED",created)
            except Exception as exc:
                raise SystemExit("FIX capture failed: "+type(exc).__name__) from None
    finally:
        engine.dispose()


if __name__=="__main__":
    main()
