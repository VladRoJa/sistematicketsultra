"""Explicit internal source refresh; never creates campaigns or sends messages."""
import argparse
import json
from datetime import date, datetime, timezone

from app import create_app
from app.extensions import db
from app.services.marketing_contract_pause_gate import TZ
from app.services.marketing_contract_pause_shared import refresh_marketing_pause


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date-to", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.date_to != datetime.now(timezone.utc).astimezone(TZ).date():
        parser.error("--date-to must be today in America/Tijuana")
    with create_app().app_context():
        try:
            evidence = refresh_marketing_pause(day=args.date_to, session=db.session)
            if evidence is None:
                parser.error("MARKETING_CONTRACT_PAUSE_MODE must be ENFORCE")
            print(json.dumps({"capture_id": evidence.capture_id,
                              "unique_member_count": len(evidence.member_ids),
                              "send_authorized": False}))
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
