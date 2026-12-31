from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.services import marketing_scheduler_worker as worker
from app.services.marketing_iventas_period_service import (
    resolve_iventas_previous_month_reread,
)
from app.services.marketing_iventas_service import build_iventas_utc_period


@pytest.mark.parametrize("day", [1, 2, 3])
def test_first_three_days_resolve_full_previous_month(day):
    period = resolve_iventas_previous_month_reread(today=date(2027, 1, day))

    assert period.period_key == "IVENTAS-2026-12"
    assert (period.date_from, period.date_to) == (
        date(2026, 12, 1),
        date(2026, 12, 31),
    )
    # Mínimo que iVentas exige para responder view="leads".
    assert (
        build_iventas_utc_period(
            date_from=period.date_from, date_to=period.date_to
        ).from_iso_z
        == "2026-12-01T08:00:00.000Z"
    )


@pytest.mark.parametrize("today", [date(2027, 1, 4), date(2026, 12, 31)])
def test_other_days_do_not_reread(today):
    assert resolve_iventas_previous_month_reread(today=today) is None


def test_reread_handles_short_month():
    period = resolve_iventas_previous_month_reread(today=date(2027, 3, 1))

    assert period.date_to == date(2027, 2, 28)


def _install(monkeypatch, *, failing=()):
    calls = []

    def sync(**kwargs):
        calls.append(kwargs)
        if kwargs["period_key"] in failing:
            raise RuntimeError("503")
        return SimpleNamespace(
            sync_run_id=1,
            status="COMPLETED",
            is_canonical=True,
            branches_completed=26,
            branches_requested=26,
        )

    monkeypatch.setattr(worker, "sync_iventas_full_run", sync)
    monkeypatch.setattr(
        worker,
        "db",
        SimpleNamespace(
            session=SimpleNamespace(rollback=lambda: None, remove=lambda: None)
        ),
    )
    return calls


SLOT = datetime(2027, 1, 2, 8, 20, tzinfo=ZoneInfo("America/Tijuana"))


def _execute(**kwargs):
    return worker.execute_marketing_sync(
        business_date=SLOT.date(), run_meta=False, scheduler_slot_at=SLOT, **kwargs
    )


def test_january_syncs_december_first_and_without_slot(monkeypatch):
    calls = _install(monkeypatch)

    result = _execute()

    assert result.completed
    assert [call["period_key"] for call in calls] == [
        "IVENTAS-2026-12",
        "IVENTAS-2027-01",
    ]
    assert "scheduler_slot_at" not in calls[0]
    assert calls[1]["scheduler_slot_at"] == SLOT


def test_previous_month_failure_keeps_slot_pending_but_syncs_current(monkeypatch):
    calls = _install(monkeypatch, failing=("IVENTAS-2026-12",))

    result = _execute()

    assert len(calls) == 2
    assert result.iventas_completed is True
    assert result.iventas_previous_month_completed is False
    assert result.completed is False


def test_retry_can_run_only_previous_month(monkeypatch):
    calls = _install(monkeypatch)

    assert _execute(run_iventas=False).completed
    assert [call["period_key"] for call in calls] == ["IVENTAS-2026-12"]


def test_completed_previous_month_is_not_repeated_on_retry(monkeypatch):
    calls = _install(monkeypatch)

    assert _execute(run_iventas_previous_month=False).completed
    assert [call["period_key"] for call in calls] == ["IVENTAS-2027-01"]


def test_day_four_syncs_only_current_month(monkeypatch):
    calls = _install(monkeypatch)

    worker.execute_marketing_sync(business_date=date(2027, 1, 4), run_meta=False)

    assert [call["period_key"] for call in calls] == ["IVENTAS-2027-01"]
