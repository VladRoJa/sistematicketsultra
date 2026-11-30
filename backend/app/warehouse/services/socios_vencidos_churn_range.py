"""Civil-date contract for the empirically verified Gasca churn report."""
from datetime import date, timedelta

CHURN_REFRESH_TRIGGER = "churn_monthly_refresh"


def churn_request_metadata(start: date, end: date) -> dict[str, str | int]:
    """Actual business dates stay unchanged; only the Gasca form shifts."""
    return {
        "gasca_requested_date_from": (start + timedelta(days=1)).isoformat(),
        "gasca_requested_date_to": (end + timedelta(days=1)).isoformat(),
        "gasca_request_date_offset_days": 1,
    }
