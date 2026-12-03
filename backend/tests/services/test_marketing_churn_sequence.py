from datetime import date

from app.services.marketing_churn_sequence import (
    CADENCE_LAST_MONDAY, ContactHistory, next_contact,
)

def decide(day, history=(), episode=1, segment="A", cadence=CADENCE_LAST_MONDAY):
    return next_contact(day=date.fromisoformat(day), episode_id=episode,
                        segment=segment, history=history, cadence=cadence)

def contact(day, stage=1, status="SUBMITTED", episode=1, segment="A"):
    return ContactHistory(date.fromisoformat(day), episode, segment, stage, status)

def test_first_contact_and_segment_switch():
    assert decide("2026-11-30").stage == 1
    h = [contact("2026-11-02"), contact("2026-11-09", 2)]
    assert decide("2026-11-16", h).stage == 3
    assert decide("2026-11-16", h, segment="B").stage == 1
    assert decide("2026-11-16", h, episode=2).stage == 1
    h.append(contact("2026-11-16", segment="B"))
    assert decide("2026-11-23", h).stage == 3

def test_five_mondays_hold_closing_template():
    h = [contact("2026-11-02"), contact("2026-11-09", 2), contact("2026-11-16", 3)]
    assert decide("2026-11-23", h).stage == 3
    h.append(contact("2026-11-23", 3))
    assert decide("2026-11-30", h).stage == 4
    assert decide("2026-11-30", h[:1]).stage == 2

def test_uncertain_and_same_day_block_across_episodes():
    for state in ("RESERVED", "LINKED", "REVIEW_REQUIRED"):
        assert decide("2026-11-30", [contact("2026-11-23", status=state)], episode=2).reason == "PREVIOUS_CONTACT_UNRESOLVED"
    assert decide("2026-11-30", [contact("2026-11-30", status="NOT_SENT")], episode=2, segment="B").reason == "ALREADY_RESERVED_THIS_MONDAY"
    assert decide("2026-11-30", [contact("2026-11-23", status="NOT_SENT")]).stage == 1

def test_cadence_not_assumed_and_non_monday():
    assert decide("2026-11-30", cadence=None).reason == "CADENCE_NOT_CONFIRMED"
    assert decide("2026-12-01").reason == "NOT_MONDAY"
    assert decide("2026-11-23", [contact("2026-11-30")]).reason == "INVALID_HISTORY"


def test_pilot_first_contact_and_next_monday_cooldown():
    day = date(2026, 12, 3)
    args = dict(day=day, episode_id=1, segment="A", cadence=CADENCE_LAST_MONDAY)
    assert next_contact(**args, history=()).reason == "NOT_MONDAY"
    assert next_contact(**args, history=(), pilot=True).stage == 1
    h = [contact("2026-12-03")]
    assert decide("2026-12-07", h, episode=2, segment="B").reason == "PILOT_CONTACT_COOLDOWN"
    assert decide("2026-12-07").stage == 1
    assert decide("2026-12-14", h).stage == 2
    assert decide("2026-12-21", h + [contact("2026-12-14", 2)]).stage == 3
    assert decide("2026-12-28", h + [contact("2026-12-14", 2), contact("2026-12-21", 3)]).stage == 4
    assert decide("2026-12-07", [contact("2026-12-03", status="NOT_SENT")]).stage == 1
    assert decide("2026-12-07", [contact("2026-12-03", status="REVIEW_REQUIRED")]).reason == "PREVIOUS_CONTACT_UNRESOLVED"
    assert next_contact(**args, history=[contact("2026-12-03")], pilot=True).stage is None
    assert next_contact(**args, history=[contact("2026-11-30")], pilot=True).stage is None
