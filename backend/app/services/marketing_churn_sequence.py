"""Pure weekly sequence rules. No writes, no dispatch, no provider calls."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable

CONTACT_STATES = frozenset({"RESERVED", "LINKED", "SUBMITTED", "NOT_SENT", "REVIEW_REQUIRED"})
UNRESOLVED_STATES = frozenset({"RESERVED", "LINKED", "REVIEW_REQUIRED"})
CADENCE_LAST_MONDAY = "LAST_MONDAY_V1"


@dataclass(frozen=True, slots=True)
class ContactHistory:
    business_date: date
    episode_id: int
    segment: str
    stage: int
    status: str


@dataclass(frozen=True, slots=True)
class SequenceDecision:
    reason: str
    stage: int | None = None


def next_contact(*, day: date, episode_id: int, segment: str,
                 history: Iterable[ContactHistory], cadence: str | None,
                 pilot: bool = False) -> SequenceDecision:
    """History is for one member, including other episodes and prior months.

    The close-of-month cadence is an explicit policy, not silently activated.
    """
    if day.weekday() != 0 and not pilot:
        return SequenceDecision("NOT_MONDAY")
    if pilot and day.weekday() == 0:
        return SequenceDecision("PILOT_MONDAY_FORBIDDEN")
    if cadence != CADENCE_LAST_MONDAY:
        return SequenceDecision("CADENCE_NOT_CONFIRMED")
    if segment not in {"A", "B"}:
        raise ValueError("Invalid churn segment")
    rows = tuple(history)
    if any(row.status not in CONTACT_STATES or row.business_date > day
           or row.segment not in {"A", "B"} or not 1 <= row.stage <= 4 for row in rows):
        return SequenceDecision("INVALID_HISTORY")
    if any(row.business_date == day for row in rows):
        return SequenceDecision("ALREADY_RESERVED_THIS_MONDAY")
    if any(row.status in UNRESOLVED_STATES for row in rows):
        return SequenceDecision("PREVIOUS_CONTACT_UNRESOLVED")
    if any(row.status == "SUBMITTED" and (pilot or row.business_date.weekday() != 0)
           and timedelta(0) <= day - row.business_date < timedelta(days=7) for row in rows):
        return SequenceDecision("PILOT_CONTACT_COOLDOWN")
    accepted = sum(row.status == "SUBMITTED" and row.episode_id == episode_id
                   and row.segment == segment for row in rows)
    if pilot and accepted:
        return SequenceDecision("PILOT_FIRST_CONTACT_ONLY")
    if accepted < 3:
        return SequenceDecision("POTENTIAL", accepted + 1)
    last_monday = (day + timedelta(days=7)).month != day.month
    return SequenceDecision("POTENTIAL", 4 if last_monday else 3)
