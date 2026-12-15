"""Synthetic fixtures; do not commit real GASCA member records."""
from datetime import date
from unittest import TestCase
from unittest.mock import Mock

from app.warehouse.services.contratos_pausados_parser import (
    HEADERS, REPORT_PATH, PauseReportInvalid, build_payload, parse_report,
)
from app.warehouse.services.contratos_pausados_extractor import fetch_contract_pauses
from app.services.marketing_contract_pause_preview import preview_pause_holds

START, END = date(2026, 1, 1), date(2026, 12, 14)
BASE = "https://example.invalid"
REPORT_URL = BASE + "/Modulo/Reporte"


def row(member="42", status="Pausa", end="03-02-2026"):
    values = [""] * 22
    for i, value in {
        0: "CLUB A", 1: "123", 4: "03-01-2026", 17: status,
        18: "30", 19: end, 20: "03-01-2026", 21: member,
    }.items():
        values[i] = value
    return "<tr>" + "".join("<td>" + x + "</td>" for x in values) + "</tr>"


def table(rows):
    return ('<table id="Tabla56"><thead><tr>' +
            "".join("<th>" + x + "</th>" for x in HEADERS) +
            "</tr></thead><tbody>" + rows + "</tbody></table>").encode()


def parse(raw):
    return parse_report(raw, date_from=START, date_to=END)


def page_with_response(raw, *, status=200, mime="text/html; charset=utf-8", url=None):
    page = Mock()
    response = page.request.post.return_value
    response.status = status
    response.url = url or BASE + REPORT_PATH
    response.headers = {"content-type": mime}
    response.body.return_value = raw
    return page, response


class ContractPauseTests(TestCase):
    def test_payload(self):
        self.assertEqual(build_payload(START, END), {
            "idSucursal": "0", "fechaInicio": "01/01/2026", "fechaFin": "12/14/2026",
            "fechaInicioContratacion": "", "fechaFinContratacion": "", "domiciliado": "0",
            "idTarifa": "0", "motivo": "0", "estatusContrato": "2",
        })

    def test_expired_planned_date_still_reported(self):
        self.assertEqual(parse(table(row())).reported_member_ids, {"42"})

    def test_dedup_preserves_events(self):
        report = parse(table(row() + row(end="03-03-2026")))
        self.assertEqual(len(report.rows), 2)
        self.assertEqual(report.reported_member_ids, {"42"})

    def test_login_response(self):
        with self.assertRaises(PauseReportInvalid):
            parse(b"<html>Login</html>")

    def test_truncated(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(row())[:-8])

    def test_wrong_status(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(row(status="Cancelado")))

    def test_empty(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(""))

    def test_bad_identity(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(row(member="")))

    def test_bad_date(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(row(end="invalid")))

    def test_bad_layout(self):
        with self.assertRaises(PauseReportInvalid):
            parse(table(row()).replace(b"IDSocio", b"Other"))

    def test_return_before_start_is_held(self):
        report = parse(table(row(end="02-01-2026")))
        self.assertEqual(report.rows[0].quality_flags, ("RETURN_BEFORE_START",))
        self.assertEqual(report.reported_member_ids, {"42"})

    def test_bad_range(self):
        with self.assertRaises(PauseReportInvalid):
            build_payload(END, START)

    def test_fetch_exact_request_and_dispose(self):
        raw = table(row())
        page, response = page_with_response(raw)
        result = fetch_contract_pauses(page=page, reportes_url=REPORT_URL,
                                       date_from=START, date_to=END)
        self.assertEqual(result.raw, raw)
        self.assertEqual(result.report.reported_member_ids, {"42"})
        page.request.post.assert_called_once_with(
            BASE + REPORT_PATH, form=build_payload(START, END),
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": REPORT_URL},
            timeout=120_000, max_redirects=0,
        )
        response.dispose.assert_called_once()

    def test_fetch_declared_latin1_preserves_raw(self):
        raw = table(row()).decode("utf-8").encode("iso-8859-1")
        page, response = page_with_response(raw, mime="text/html; charset=iso-8859-1")
        result = fetch_contract_pauses(page=page, reportes_url=REPORT_URL,
                                       date_from=START, date_to=END)
        self.assertEqual(result.raw, raw)
        self.assertEqual(result.encoding, "iso-8859-1")
        self.assertEqual(result.report.reported_member_ids, {"42"})

    def test_fetch_unsupported_encoding(self):
        page, response = page_with_response(table(row()), mime="text/html; charset=utf-16")
        with self.assertRaises(PauseReportInvalid):
            fetch_contract_pauses(page=page, reportes_url=REPORT_URL,
                                  date_from=START, date_to=END)
        response.dispose.assert_called_once()

    def test_http_error_redirect_and_wrong_type_fail(self):
        for kwargs in ({"status": 302}, {"status": 500}, {"mime": "application/json"},
                       {"url": BASE + "/Login"}):
            with self.subTest(kwargs=kwargs):
                page, response = page_with_response(table(row()), **kwargs)
                with self.assertRaises(PauseReportInvalid):
                    fetch_contract_pauses(page=page, reportes_url=REPORT_URL,
                                          date_from=START, date_to=END)
                response.dispose.assert_called_once()

    def test_preview_never_treats_absence_as_clearance(self):
        result = preview_pause_holds(["42", 42, "0042", "43", None, True, "4.2"],
                                     parse(table(row())))
        self.assertEqual((result.checked_count, result.held_count, result.unknown_count,
                          result.not_reported_count), (7, 3, 3, 1))
