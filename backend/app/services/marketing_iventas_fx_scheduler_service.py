"""Opt-in daily FIX collection outside the web request."""
import logging
import os
from datetime import timedelta

from app.extensions import db
from app.services.marketing_iventas_costs_scheduler_service import candidate_periods
from app.services.marketing_iventas_fx_service import CDMX, fetch_fix, has_fix_capture, store_fix

LOGGER = logging.getLogger(__name__)
_NEXT_CYCLE_AT = None


def fx_capture_enabled():
    return os.getenv("IVENTAS_FX_AUTO_CAPTURE_ENABLED", "").strip().lower() in {"true","1","yes","on"}


def run_iventas_fx_capture_if_due(*, now, session=None, fetch=None):
    global _NEXT_CYCLE_AT
    if not fx_capture_enabled():
        return None
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone aware")
    now = now.astimezone(CDMX)
    if now.hour < 13 or (_NEXT_CYCLE_AT is not None and now < _NEXT_CYCLE_AT):
        return None
    _NEXT_CYCLE_AT = now + timedelta(minutes=15)
    token = (os.getenv("BANXICO_API_TOKEN") or "").strip()
    if not token:
        _NEXT_CYCLE_AT = now + timedelta(hours=6)
        LOGGER.warning("FIX capture enabled without Banxico token")
        return None
    session = db.session if session is None else session
    fetch = fetch_fix if fetch is None else fetch
    selected = None
    try:
        for start,end in candidate_periods(now.date()):
            if not has_fix_capture(session,start,end):
                selected = (start,end)
                break
        session.rollback()
        if selected is None:
            return None
        start,end = selected
        raw = fetch(token,start,end)
        created = store_fix(session,raw,start,end,observed_at=now)
        session.commit()
        LOGGER.info("FIX reference capture period=%s..%s created=%s",start,end,created)
        return created
    except Exception as exc:
        session.rollback()
        _NEXT_CYCLE_AT = now + timedelta(hours=6)
        LOGGER.warning("FIX reference capture failed period=%s error_type=%s",selected,type(exc).__name__)
        return None
    finally:
        session.remove() if hasattr(session,"remove") else session.close()
