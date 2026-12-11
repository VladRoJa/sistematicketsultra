"""Read-only client for the Ultra Gym iVentas costs API."""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo


class IVentasCostsError(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def validate_period(start: date, end: date, *, today: date | None = None) -> None:
    today = today or datetime.now(ZoneInfo("America/Mexico_City")).date()
    if type(start) is not date or type(end) is not date:
        raise ValueError("Se requieren fechas sin hora.")
    if start < date(2026, 9, 1) or end < start or end > today or (end - start).days >= 31:
        raise ValueError("Rango de costos inv?lido (m?ximo 31 d?as, desde 2026-09-01).")


def fetch_iventas_costs_raw(api_key: str, start: date, end: date, *, branch: str = "all",
                           timeout: float = 90) -> str:
    """One bounded GET. No sends, no retry loops, no credential logging."""
    validate_period(start, end)
    if not api_key or not isinstance(branch, str) or not branch.strip():
        raise ValueError("Falta configuraci?n de lectura de costos.")
    url = "https://rest.iventas.mx/v1/integrations/costs?" + urlencode({
        "branch": branch, "from": start.isoformat(), "to": end.isoformat(),
    })
    req = Request(url, headers={"Authorization": "Bearer " + api_key, "Accept": "application/json"})
    try:
        with build_opener(_NoRedirect).open(req, timeout=timeout) as res:
            raw = res.read().decode("utf-8")
            payload = json.loads(raw, parse_float=Decimal)
    except HTTPError as exc:
        raise IVentasCostsError(f"iVentas costos HTTP {exc.code}") from None
    except (URLError, TimeoutError, ValueError):
        raise IVentasCostsError("No fue posible leer costos de iVentas.") from None
    if not isinstance(payload, dict):
        raise IVentasCostsError("Respuesta de costos incompatible.")
    return raw


def get_iventas_costs(api_key: str, start: date, end: date, *, branch: str = "all", timeout: float = 90) -> dict:
    return json.loads(fetch_iventas_costs_raw(api_key, start, end, branch=branch, timeout=timeout), parse_float=Decimal)
