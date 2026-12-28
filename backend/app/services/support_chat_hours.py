"""Reloj del chat: solo avanza mientras los gimnasios están abiertos."""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


GYM_TIMEZONE = ZoneInfo("America/Tijuana")
AUTO_CLOSE_AFTER = timedelta(hours=12)

_WEEKDAY = (time(5), time(23))
# Índice = datetime.weekday(): lunes 0 … domingo 6.
GYM_HOURS = (*(_WEEKDAY,) * 5, (time(6), time(15)), (time(10), time(16)))


def add_open_time(start: datetime, amount: timedelta) -> datetime:
    """Momento (UTC) en que se acumula ``amount`` de gimnasio abierto desde ``start``."""
    if start.tzinfo is None:
        raise ValueError("start requiere zona horaria.")
    if amount <= timedelta(0):
        raise ValueError("amount debe ser positivo.")

    # Se compara en UTC para que el cambio de horario no sume ni quite tiempo.
    cursor = start.astimezone(timezone.utc)
    day = start.astimezone(GYM_TIMEZONE).date()
    remaining = amount
    while True:
        opens, closes = (
            datetime.combine(day, moment, GYM_TIMEZONE).astimezone(timezone.utc)
            for moment in GYM_HOURS[day.weekday()]
        )
        cursor = max(cursor, opens)
        if cursor < closes:
            available = closes - cursor
            if remaining <= available:
                return cursor + remaining
            remaining -= available
        day += timedelta(days=1)
