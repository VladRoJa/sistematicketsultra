"""Explicit operator-only Warehouse refresh; no campaign creation or dispatch."""
import argparse
import json
import logging
from datetime import date, datetime, timezone

from app import create_app
from app.extensions import db
from app.services.marketing_churn_operational_gates import TIJUANA
from app.services.marketing_churn_source_refresh import refresh_monthly_expired_sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    parser.add_argument("--max-age-minutes", type=int, default=120, choices=range(15, 241))
    args = parser.parse_args()
    clock = lambda: datetime.now(timezone.utc)
    if args.date_to != clock().astimezone(TIJUANA).date():
        parser.error("--date-to must be today in America/Tijuana")
    logging.basicConfig(level=logging.INFO)
    with create_app().app_context():
        try:
            ids = refresh_monthly_expired_sources(
                day=args.date_to, clock=clock, max_age_minutes=args.max_age_minutes,
                session=db.session, requested_by="operator_churn_refresh",
            )
            print(json.dumps({"fresh_expired_snapshot_ids": ids, "send_authorized": False}))
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
