"""Read-only per-Monday cohort plan using persistent contact history."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.extensions import db
from app.models.marketing import MarketingChurnContactORM as Contact
from app.services.marketing_churn_eligibility import ChurnCandidate
from app.services.marketing_churn_preview_service import evaluate_monthly_churn
from app.services.marketing_churn_sequence import ContactHistory, next_contact
from app.services.marketing_churn_template_plan import inspect_template_cohorts


def _load_history(session: Any, member_ids: set[str]) -> dict[str, list[ContactHistory]]:
    grouped: dict[str, list[ContactHistory]] = defaultdict(list)
    ids = sorted(member_ids)
    for offset in range(0, len(ids), 1000):
        rows = session.query(
            Contact.member_id, Contact.business_date, Contact.episode_id,
            Contact.segment, Contact.stage, Contact.status,
        ).filter(Contact.member_id.in_(ids[offset:offset+1000])).all()
        for member, day, episode, segment, stage, status in rows:
            grouped[member].append(ContactHistory(day, episode, segment, stage, status))
    return grouped


@dataclass(frozen=True, slots=True)
class PlannedContact:
    candidate: ChurnCandidate
    stage: int


def evaluate_weekly_churn(*, business_date: date, date_to: date,
                         cadence: str | None = None, template_ids: dict[str, int] | None = None,
                         session: Any | None = None, fresh_expired_snapshot_ids: list[int] | None = None,
                         pilot: bool = False) -> tuple[dict, tuple[PlannedContact, ...]]:
    """Internal identity-only plan and public aggregate; neither authorizes sending."""
    active = db.session if session is None else session
    result, candidates = evaluate_monthly_churn(
        business_date=business_date, date_to=date_to, session=active,
        **({"fresh_expired_snapshot_ids": fresh_expired_snapshot_ids} if fresh_expired_snapshot_ids is not None else {}),
    )
    history = _load_history(active, {item.member_id for item in candidates})
    cohorts: dict[str, Counter] = defaultdict(Counter)
    blocked: Counter = Counter()
    planned: list[PlannedContact] = []
    for item in candidates:
        decision = next_contact(
            day=business_date, episode_id=item.episode_id, segment=item.segment,
            history=history.get(item.member_id, ()), cadence=cadence, pilot=pilot,
        )
        if decision.stage is None:
            blocked[decision.reason] += 1
        else:
            cohorts[item.branch_key][f"{item.segment}{decision.stage}"] += 1
            planned.append(PlannedContact(item, decision.stage))
    template_plan = (inspect_template_cohorts(cohorts=cohorts, template_ids=template_ids, session=active)
                     if template_ids is not None else None)
    return {
        **result,
        "template_plan": template_plan,
        "cadence": cadence,
        "sequence_cohorts": {branch: dict(sorted(counts.items())) for branch, counts in sorted(cohorts.items())},
        "sequence_blocked": dict(sorted(blocked.items())),
        "sequence_potential": sum(sum(counts.values()) for counts in cohorts.values()),
        "send_authorized": False,
        "dispatchable_count": 0,
    }, tuple(planned)


def preview_weekly_churn(**kwargs: Any) -> dict:
    """Public aggregate-only plan; never expose member IDs."""
    result, _ = evaluate_weekly_churn(**kwargs)
    return result
