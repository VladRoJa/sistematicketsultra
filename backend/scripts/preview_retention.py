"""Operator-only PREVIEW and frozen-cohort followup; no message dispatch."""
import argparse
import json
from datetime import date

from app import create_app
from app.extensions import db
from app.services.marketing_retention_preview_service import (
    RetentionPreviewBlocked, evaluate_followup, preview_retention,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", type=date.fromisoformat, required=True)
    parser.add_argument("--actor-id", type=int, required=True)
    parser.add_argument("--persist", action="store_true", help="Store a PREVIEW cohort, never create a campaign")
    parser.add_argument("--followup", type=int, choices=(7, 15, 30), help="Store follow-up for an existing PREVIEW")
    args = parser.parse_args()
    if args.followup is not None and not args.persist:
        parser.error("--followup requires --persist")
    with create_app().app_context():
        try:
            if args.followup:
                result = evaluate_followup(cutoff=args.cutoff, horizon=args.followup, actor_id=args.actor_id)
            else:
                result = preview_retention(cutoff=args.cutoff, actor_id=args.actor_id, persist=args.persist)
            print(json.dumps(result, indent=2, ensure_ascii=False))
        except RetentionPreviewBlocked as exc:
            print(json.dumps({"status": "BLOCKED", "reason": str(exc), "send_authorized": False}))
            raise SystemExit(2) from None
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
