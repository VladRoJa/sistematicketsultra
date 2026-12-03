"""Explicit one-day churn pilot; normal Monday schedule stays in PREVIEW."""
import argparse
from datetime import datetime
import json

from app import create_app
from app.extensions import db
from app.services.marketing_churn_operational_gates import TIJUANA, churn_settings
from app.warehouse.jobs.churn_monthly_iventas_job import run_churn_monday


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-date", required=True)
    parser.add_argument("--retry-empty-run-id", type=int)
    args = parser.parse_args()
    day = datetime.now(TIJUANA).date()
    if args.confirm_date != day.isoformat():
        parser.error("Confirm the actual local date")
    settings = churn_settings(day)
    if not settings or settings.mode != "SEND" or not settings.pilot_limit:
        parser.error("No authorized pilot for today")
    with create_app().app_context():
        try:
            print(json.dumps(run_churn_monday(retry_empty_run_id=args.retry_empty_run_id), indent=2))
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
