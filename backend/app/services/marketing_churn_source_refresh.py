"""Sequential, resumable churn source refresh; no campaigns or messages."""
from datetime import date, datetime
import logging
from typing import Any, Callable

from app.services.marketing_churn_operational_gates import (
    TIJUANA, ChurnOperationalBlocked, fresh_expired_window,
    fresh_monthly_snapshots, monthly_expired_windows,
)
from app.warehouse.services.socios_vencidos_cartera_sync_service import sync_socios_vencidos_period
from app.warehouse.services.socios_vencidos_churn_range import CHURN_REFRESH_TRIGGER


LOGGER = logging.getLogger(__name__)


def refresh_monthly_expired_sources(*, day: date, clock: Callable[[], datetime],
                                    max_age_minutes: int, session: Any,
                                    requested_by: str) -> list[int]:
    for start, end in monthly_expired_windows(day):
        now = clock()
        if now.astimezone(TIJUANA).date() != day:
            raise ChurnOperationalBlocked("MONTHLY_EXPIRED_DAY_CHANGED")
        try:
            fresh_expired_window(start=start, end=end, now=now,
                                 max_age_minutes=max_age_minutes, session=session)
        except ChurnOperationalBlocked:
            session.rollback()
            LOGGER.info("Churn expired window refresh %s..%s", start, end)
            result = sync_socios_vencidos_period(
                date_from=start, date_to=end, run_mode="scheduled_daily",
                requested_by=requested_by, trigger_source=CHURN_REFRESH_TRIGGER,
            )
            session.expire_all()
            observed, _ = fresh_expired_window(
                start=start, end=end, now=clock(), max_age_minutes=max_age_minutes,
                session=session,
            )
            if observed != result.get("snapshot_id"):
                raise ChurnOperationalBlocked("MONTHLY_EXPIRED_REFRESH_NOT_CONFIRMED")
            LOGGER.info("Churn expired window verified %s..%s snapshot=%s", start, end, observed)
        finally:
            # Never retain a read transaction while starting the next download.
            session.rollback()
    now = clock()
    if now.astimezone(TIJUANA).date() != day:
        raise ChurnOperationalBlocked("MONTHLY_EXPIRED_DAY_CHANGED")
    ids, _ = fresh_monthly_snapshots(now=now, max_age_minutes=max_age_minutes, session=session)
    return ids
