from datetime import date

from app.services import marketing_churn_weekly_plan as service
from app.services.marketing_churn_eligibility import ChurnCandidate
from app.services.marketing_churn_sequence import CADENCE_LAST_MONDAY, ContactHistory


def test_weekly_plan_uses_same_candidates_and_never_exposes_identity(monkeypatch):
    day = date(2026, 11, 30)
    candidates = (
        ChurnCandidate(1, "1001", "A", "A"),
        ChurnCandidate(2, "1002", "A", "A"),
        ChurnCandidate(3, "1003", "B", "B"),
        ChurnCandidate(4, "1004", "B", "B"),
    )
    monkeypatch.setattr(service, "evaluate_monthly_churn", lambda **kw: ({"potential": 4}, candidates))
    monkeypatch.setattr(service, "_load_history", lambda *args: {
        "1001": [ContactHistory(date(2026, 11, 23), 1, "A", 1, "SUBMITTED")],
        "1003": [ContactHistory(date(2026, 11, 23), 30, "A", 1, "REVIEW_REQUIRED")],
        "1004": [ContactHistory(day, 40, "A", 1, "RESERVED")],
    })
    result = service.preview_weekly_churn(business_date=day, date_to=day,
                                          cadence=CADENCE_LAST_MONDAY, session=object())
    assert result["sequence_cohorts"] == {"A": {"A1": 1, "A2": 1}}
    assert result["sequence_blocked"] == {"ALREADY_RESERVED_THIS_MONDAY": 1, "PREVIOUS_CONTACT_UNRESOLVED": 1}
    assert result["sequence_potential"] == 2
    assert result["send_authorized"] is False and result["dispatchable_count"] == 0
    assert "1001" not in str(result)
    result = service.preview_weekly_churn(business_date=day, date_to=day, session=object())
    assert result["sequence_potential"] == 0
    assert result["sequence_blocked"] == {"CADENCE_NOT_CONFIRMED": 4}
