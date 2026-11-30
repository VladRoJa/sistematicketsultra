"""Operator-only read-only preview; no provider or campaign writes."""
import argparse
import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app import create_app
from app.extensions import db
from app.services.marketing_churn_preview_service import preview_monthly_churn
from app.services.marketing_churn_weekly_plan import preview_weekly_churn
from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY
from app.services.marketing_churn_operational_gates import fresh_monthly_snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    parser.add_argument("--sequence-preview", action="store_true", help="Simulate proposed last-Monday cadence without writes")
    parser.add_argument("--template-ids", type=json.loads, help="Optional JSON stage-to-catalog-ID mapping for precheck")
    parser.add_argument("--fresh-expired", action="store_true", help="Require complete fresh weekly windows; no refresh or writes")
    parser.add_argument("--max-age-minutes", type=int, default=120, choices=range(15, 241))
    args = parser.parse_args()
    if args.template_ids is not None and (not args.sequence_preview or not isinstance(args.template_ids, dict)):
        parser.error("--template-ids requires --sequence-preview and a JSON object")
    today = datetime.now(ZoneInfo("America/Tijuana")).date()
    app = create_app()
    with app.app_context():
        try:
            source = {}
            if args.fresh_expired:
                if args.date_to != today:
                    parser.error("--fresh-expired requires today")
                ids, _ = fresh_monthly_snapshots(now=datetime.now(timezone.utc), max_age_minutes=args.max_age_minutes, session=db.session)
                source = {"fresh_expired_snapshot_ids": ids}
            if args.sequence_preview:
                result = preview_weekly_churn(business_date=today, date_to=args.date_to,
                                              cadence=CADENCE_LAST_MONDAY, template_ids=args.template_ids, **source)
            else:
                result = preview_monthly_churn(business_date=today, date_to=args.date_to, **source)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
