"""Retention source PREVIEW (default), read-only observation or explicit queue."""
import argparse
import json
from datetime import date, datetime, timezone

from app import create_app
from app.extensions import db
from app.services.marketing_retention_preview_service import RetentionPreviewBlocked, TIJUANA
from app.services.marketing_retention_dispatch_service import run_dispatch, observe_dispatch, _require_actor
from app.services.marketing_retention_dispatch_evidence import capture_attendance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor-id", type=int, required=True)
    parser.add_argument("--cutoff", type=date.fromisoformat)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--attendance-only", action="store_true")
    modes.add_argument("--observe", action="store_true")
    modes.add_argument("--queue", action="store_true")
    parser.add_argument("--confirm-cutoff", type=date.fromisoformat)
    args = parser.parse_args()
    if args.attendance_only:
        if args.cutoff or args.confirm_cutoff:
            parser.error("--attendance-only uses current local date, not a cutoff")
    elif args.cutoff is None:
        parser.error("--cutoff is required")
    if args.queue and args.confirm_cutoff != args.cutoff:
        parser.error("--queue requires --confirm-cutoff with the identical date")
    if not args.queue and args.confirm_cutoff:
        parser.error("--confirm-cutoff requires --queue")
    with create_app().app_context():
        try:
            if args.attendance_only:
                scope = _require_actor(args.actor_id)
                day = datetime.now(timezone.utc).astimezone(TIJUANA).date()
                db.session.rollback()
                _, evidence = capture_attendance(day=day, scope=scope, session=db.session)
                result = {"status": "ATTENDANCE_CAPTURE_PREVIEW", "attendance": evidence,
                          "provider_requests": 0, "send_authorized": False}
            elif args.observe:
                result = observe_dispatch(cutoff=args.cutoff, actor=args.actor_id)
            else:
                result = run_dispatch(cutoff=args.cutoff, actor=args.actor_id, execute=args.queue)
            print(json.dumps(result, indent=2, ensure_ascii=False))
        except RetentionPreviewBlocked as exc:
            print(json.dumps({"status": "BLOCKED", "reason": str(exc), "new_send_authorized": False}))
            raise SystemExit(2) from None
        finally:
            db.session.rollback()
            db.session.remove()


if __name__ == "__main__":
    main()
