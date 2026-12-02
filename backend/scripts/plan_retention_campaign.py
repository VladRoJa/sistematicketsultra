"""Read-only template and Campaign V2 planning for prevention."""
import argparse
import json
from datetime import date

from app import create_app
from app.extensions import db
from app.services.marketing_retention_campaign_plan import campaign_plan, template_plan
from app.services.marketing_retention_preview_service import RetentionPreviewBlocked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor-id", type=int, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--template-only", action="store_true")
    mode.add_argument("--cutoff", type=date.fromisoformat)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--operational", action="store_true", help="Rehearse shared dispatch, quota and budget without writes")
    parser.add_argument("--stage", type=int, choices=range(1,5), default=1)
    args = parser.parse_args()
    if args.stage != 1 and not args.template_only:
        parser.error("--stage requires --template-only")
    if (args.live or args.operational) and args.template_only:
        parser.error("--live / --operational require --cutoff")
    with create_app().app_context():
        try:
            result = (template_plan(actor_id=args.actor_id, stage=args.stage) if args.template_only else
                      campaign_plan(cutoff=args.cutoff, actor_id=args.actor_id, live=args.live, operational=args.operational))
            print(json.dumps(result, indent=2, ensure_ascii=False))
        except RetentionPreviewBlocked as exc:
            print(json.dumps({"status": "BLOCKED", "reason": str(exc), "send_authorized": False}))
            raise SystemExit(2) from None
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
