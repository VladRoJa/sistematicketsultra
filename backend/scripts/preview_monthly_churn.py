"""Operator-only read-only preview; no provider or campaign writes."""
import argparse
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import create_app
from app.extensions import db
from app.services.marketing_churn_preview_service import preview_monthly_churn


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("America/Tijuana")).date()
    app = create_app()
    with app.app_context():
        try:
            result = preview_monthly_churn(business_date=today, date_to=args.date_to)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
