"""GASCA contract-pause report parser. Reported events are not current state."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import re

from lxml import html

REPORT_PATH = "/Modulo/Reporte/ReporteCanceladosPausadosIncobrables"
HEADERS = (
    "Sucursal", "PIN", "Socio", "Fecha contratación", "Fecha inactivación",
    "Tipo", "Plan contratado", "Teléfono", "Correo", "Motivo",
    "Meses pagados", "Mes contratación", "Penalización", "Mes inactivación",
    "Semana", "Recepcionista contrató", "Recepcionista inactivó", "Estatus",
    "Tiempo de pausa", "Fecha reactivará", "Fecha solicitud", "IDSocio",
)


class PauseReportInvalid(ValueError):
    """Untrustworthy report; never interpret as zero pauses."""


@dataclass(frozen=True, slots=True)
class PauseRecord:
    member_id: str
    branch_raw: str
    pin: str
    start: date
    planned_return: date
    requested: date
    duration_days: int
    quality_flags: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PauseReport:
    sha256: str
    date_from: date
    date_to: date
    rows: tuple[PauseRecord, ...]

    @property
    def reported_member_ids(self) -> frozenset[str]:
        # Planned return is not evidence that a contract was released.
        return frozenset(row.member_id for row in self.rows)


def build_payload(date_from: date, date_to: date) -> dict[str, str]:
    if date_from > date_to:
        raise PauseReportInvalid("INVALID_RANGE")
    return {
        "idSucursal": "0", "fechaInicio": date_from.strftime("%m/%d/%Y"),
        "fechaFin": date_to.strftime("%m/%d/%Y"), "fechaInicioContratacion": "",
        "fechaFinContratacion": "", "domiciliado": "0", "idTarifa": "0",
        "motivo": "0", "estatusContrato": "2",
    }


def _text(element):
    return " ".join(element.text_content().split())


def _date(value: str) -> date:
    return datetime.strptime(value, "%d-%m-%Y").date()


def parse_report(raw: bytes, *, date_from: date, date_to: date,
                 encoding: str = "utf-8-sig") -> PauseReport:
    build_payload(date_from, date_to)
    if not re.search(rb"</table\s*>", raw, re.I):
        raise PauseReportInvalid("TABLE_INCOMPLETE")
    if encoding not in {"utf-8-sig", "iso-8859-1", "cp1252"}:
        raise PauseReportInvalid("UNSUPPORTED_ENCODING")
    try:
        doc = html.fromstring(raw.decode(encoding))
    except (UnicodeError, ValueError) as exc:
        raise PauseReportInvalid("INVALID_HTML") from exc
    tables = doc.xpath('//table[@id="Tabla56"]')
    if len(tables) != 1:
        raise PauseReportInvalid("TABLE_MISSING_OR_AMBIGUOUS")
    table = tables[0]
    if tuple(map(_text, table.xpath("./thead/tr/th"))) != HEADERS:
        raise PauseReportInvalid("UNEXPECTED_LAYOUT")
    bodies = table.xpath("./tbody")
    if len(bodies) != 1:
        raise PauseReportInvalid("BODY_MISSING_OR_AMBIGUOUS")
    rows = []
    for tr in bodies[0].xpath("./tr"):
        cells = list(map(_text, tr.xpath("./td")))
        if len(cells) != len(HEADERS):
            raise PauseReportInvalid("ROW_LAYOUT_INVALID")
        if cells[17].casefold() != "pausa":
            raise PauseReportInvalid("UNEXPECTED_STATUS")
        if not re.fullmatch(r"[0-9]+", cells[21]) or int(cells[21]) <= 0 or not cells[0]:
            raise PauseReportInvalid("MEMBER_ID_OR_BRANCH_INVALID")
        try:
            start, planned_return, requested = map(_date, (cells[4], cells[19], cells[20]))
            duration = int(cells[18])
        except ValueError as exc:
            raise PauseReportInvalid("INVALID_PAUSE_FIELDS") from exc
        if not date_from <= start <= date_to or duration < 0:
            raise PauseReportInvalid("INCONSISTENT_PAUSE_FIELDS")
        flags = ("RETURN_BEFORE_START",) if planned_return < start else ()
        rows.append(PauseRecord(str(int(cells[21])), cells[0], cells[1],
                                start, planned_return, requested, duration, flags))
    # Empty responses cannot authorize dispatch until the provider's empty
    # result and completeness semantics are independently verified.
    if not rows:
        raise PauseReportInvalid("EMPTY_RESULT_UNVERIFIED")
    return PauseReport(hashlib.sha256(raw).hexdigest(), date_from, date_to, tuple(rows))
