from datetime import datetime, timedelta, timezone

import pytest

from app.services.support_chat_hours import AUTO_CLOSE_AFTER, GYM_TIMEZONE, add_open_time


def _local(*parts):
    return datetime(*parts, tzinfo=GYM_TIMEZONE)


@pytest.mark.parametrize("start, expected", [
    # Lunes 6:00: caben las 12 horas el mismo día.
    (_local(2026, 12, 28, 6), _local(2026, 12, 28, 18)),
    # Lunes 20:00: 3 h el lunes y 9 h desde las 5:00 del martes.
    (_local(2026, 12, 28, 20), _local(2026, 12, 29, 14)),
    # Lunes 23:30, ya cerrado: empieza a contar el martes a las 5:00.
    (_local(2026, 12, 28, 23, 30), _local(2026, 12, 29, 17)),
    # Viernes 22:00: 1 h viernes, 9 h sábado, 2 h domingo desde las 10:00.
    (_local(2027, 1, 1, 22), _local(2027, 1, 3, 12)),
    # Domingo 15:00: 1 h domingo y 11 h desde las 5:00 del lunes.
    (_local(2027, 1, 3, 15), _local(2027, 1, 4, 16)),
    # Justo al cierre del sábado no queda tiempo de ese día.
    (_local(2027, 1, 2, 15), _local(2027, 1, 4, 11)),
])
def test_only_open_hours_count(start, expected):
    assert add_open_time(start, AUTO_CLOSE_AFTER) == expected


def test_deadline_is_utc_and_crosses_daylight_saving():
    # Tijuana adelanta el reloj el domingo 14 de marzo de 2027 a las 2:00.
    deadline = add_open_time(_local(2027, 3, 13, 14), timedelta(hours=8))
    assert deadline == _local(2027, 3, 15, 6)
    assert deadline.tzinfo == timezone.utc


def test_rejects_ambiguous_input():
    with pytest.raises(ValueError):
        add_open_time(datetime(2026, 12, 28, 6), AUTO_CLOSE_AFTER)
    with pytest.raises(ValueError):
        add_open_time(_local(2026, 12, 28, 6), timedelta(0))
