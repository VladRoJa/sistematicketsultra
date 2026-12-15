"""Read-only report extraction using the established authenticated GASCA page."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from email.message import Message
from urllib.parse import urlsplit, urlunsplit

from app.warehouse.services.contratos_pausados_parser import (
    REPORT_PATH, PauseReport, PauseReportInvalid, build_payload, parse_report,
)


@dataclass(frozen=True, slots=True, repr=False)
class PauseCapture:
    raw: bytes
    report: PauseReport
    encoding: str
    captured_at: datetime


def fetch_contract_pauses(*, page, reportes_url: str, date_from: date,
                          date_to: date) -> PauseCapture:
    """Use browser-context cookies, without export clicks or another login."""
    payload = build_payload(date_from, date_to)
    origin = urlsplit(reportes_url)
    if origin.scheme != "https" or not origin.hostname or origin.username or origin.password:
        raise PauseReportInvalid("INVALID_REPORT_ORIGIN")
    url = urlunsplit((origin.scheme, origin.netloc, REPORT_PATH, "", ""))
    page.goto(reportes_url, timeout=120_000)
    response = page.request.post(
        url, form=payload,
        headers={"X-Requested-With": "XMLHttpRequest", "Referer": reportes_url},
        timeout=120_000, max_redirects=0,
    )
    try:
        if response.status != 200 or response.url != url:
            raise PauseReportInvalid("UNEXPECTED_HTTP_RESPONSE")
        content_type = response.headers.get("content-type", "").lower()
        if not content_type.startswith("text/html"):
            raise PauseReportInvalid("UNEXPECTED_CONTENT_TYPE")
        raw = response.body()
        message = Message()
        message["content-type"] = content_type
        charset = message.get_content_charset()
        encoding = {None: "utf-8-sig", "utf-8": "utf-8-sig",
                    "iso-8859-1": "iso-8859-1", "windows-1252": "cp1252"}.get(charset)
        if encoding is None:
            raise PauseReportInvalid("UNSUPPORTED_ENCODING")
        report = parse_report(raw, date_from=date_from, date_to=date_to, encoding=encoding)
        return PauseCapture(raw=raw, report=report, encoding=encoding,
                            captured_at=datetime.now(timezone.utc))
    finally:
        response.dispose()
