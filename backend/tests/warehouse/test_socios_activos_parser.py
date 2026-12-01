from datetime import date, datetime
from decimal import Decimal
from io import BytesIO

import pandas as pd
import pytest

from app.warehouse.services.socios_activos_parser import (
    EXPECTED_SOCIOS_ACTIVOS_COLUMNS,
    SociosActivosLayoutError,
    parse_socios_activos_xlsx,
)


def _valid_row(
    *,
    row_number=1,
    aplica_kpi="Si",
):
    return [
        row_number,
        123,
        "PERSONA PRUEBA",
        datetime(2026, 8, 20, 10, 30, 0),
        datetime(2026, 9, 20, 23, 59, 59),
        "SUCURSAL TEST",
        "MENSUAL",
        599,
        datetime(2025, 1, 15, 8, 0, 0),
        686,
        "6861234567",
        datetime(2026, 1, 2, 12, 0, 0),
        aplica_kpi,
        "persona@example.com",
        987654,
    ]


def _build_xlsx_bytes(
    rows,
    *,
    headers=None,
):
    effective_headers = list(
        headers
        or EXPECTED_SOCIOS_ACTIVOS_COLUMNS
    )

    width = len(effective_headers)

    matrix = [
        [
            "Reporte Socios Activos",
            *([None] * (width - 1)),
        ],
        effective_headers,
        *rows,
    ]

    df = pd.DataFrame(matrix)

    buffer = BytesIO()

    df.to_excel(
        buffer,
        index=False,
        header=False,
    )

    return buffer.getvalue()


def test_parse_socios_activos_valid_row():
    result = parse_socios_activos_xlsx(
        file_bytes=_build_xlsx_bytes(
            [_valid_row()]
        )
    )

    assert result.report_type_key == "socios_activos"
    assert result.row_count_detected == 1
    assert result.row_count_valid == 1
    assert result.row_count_rejected == 0

    row = result.rows[0]

    assert row.row_index == 0
    assert row.source_row_number == 1

    assert row.id_socio == "987654"
    assert row.pin == "123"
    assert row.sucursal_raw == "SUCURSAL TEST"

    assert (
        row.fecha_vencimiento_date
        == date(2026, 9, 20)
    )

    assert (
        row.importe_tarifa
        == Decimal("599")
    )

    assert row.lada_raw == "686"
    assert row.telefono_raw == "6861234567"
    assert row.telefono_digits == "6861234567"

    assert row.aplica_kpi_raw == "Si"
    assert row.aplica_kpi is True

    assert row.email_raw == "persona@example.com"

    assert len(row.row_hash) == 64


def test_parse_socios_activos_preserves_non_kpi_active_member():
    result = parse_socios_activos_xlsx(
        file_bytes=_build_xlsx_bytes(
            [
                _valid_row(
                    aplica_kpi="No"
                ),
            ]
        )
    )

    assert result.row_count_valid == 1

    row = result.rows[0]

    assert row.aplica_kpi_raw == "No"
    assert row.aplica_kpi is False

    assert (
        result.data_quality_counts[
            "aplica_kpi_no"
        ]
        == 1
    )


def test_parse_socios_activos_rejects_unknown_aplica_kpi():
    invalid = _valid_row(
        row_number=2,
        aplica_kpi="Tal vez",
    )

    result = parse_socios_activos_xlsx(
        file_bytes=_build_xlsx_bytes(
            [
                _valid_row(),
                invalid,
            ]
        )
    )

    assert result.row_count_detected == 2
    assert result.row_count_valid == 1
    assert result.row_count_rejected == 1

    assert (
        result.rejected_rows[0].reason
        == "invalid_aplica_kpi"
    )


def test_parse_socios_activos_ignores_generated_footer():
    footer = [
        None,
        "Reporte generado: 25/08/2026",
        *([None] * 13),
    ]

    result = parse_socios_activos_xlsx(
        file_bytes=_build_xlsx_bytes(
            [
                _valid_row(),
                footer,
            ]
        )
    )

    assert result.row_count_detected == 1
    assert result.row_count_valid == 1
    assert result.row_count_rejected == 0
    assert not result.rejected_rows
    assert result.data_quality_counts["ignored_non_business_rows"] == 1


def test_parse_socios_activos_requires_exact_contractual_layout():
    headers = list(
        EXPECTED_SOCIOS_ACTIVOS_COLUMNS
    )

    headers[-1] = "ID Socios"

    with pytest.raises(
        SociosActivosLayoutError
    ):
        parse_socios_activos_xlsx(
            file_bytes=_build_xlsx_bytes(
                [_valid_row()],
                headers=headers,
            )
        )

def test_only_blank_and_standalone_footer_are_ignored():
    width=len(EXPECTED_SOCIOS_ACTIVOS_COLUMNS)
    blank=[None]*width
    footer=["  REPORTE GENERADO: 30/11/2026  "]+[None]*(width-1)
    partial=[None]*width
    partial[0]=2  # source row number alone is still a malformed business row
    mixed=footer.copy()
    mixed[-1]=123456
    malformed=_valid_row(row_number=3,aplica_kpi="Tal vez")
    result=parse_socios_activos_xlsx(file_bytes=_build_xlsx_bytes([
        _valid_row(),blank,footer,partial,mixed,malformed,
    ]))
    assert result.row_count_detected==4
    assert result.row_count_valid==1 and result.row_count_rejected==3
    assert result.data_quality_counts["ignored_non_business_rows"]==2
    assert result.row_count_detected==result.row_count_valid+result.row_count_rejected
    assert "invalid_aplica_kpi" in {r.reason for r in result.rejected_rows}


def test_footer_text_in_a_valid_member_row_does_not_drop_member():
    member=_valid_row()
    member[2]="Reporte generado: nombre sintetico"
    result=parse_socios_activos_xlsx(file_bytes=_build_xlsx_bytes([member]))
    assert result.row_count_valid==1 and result.row_count_rejected==0
    assert "ignored_non_business_rows" not in result.data_quality_counts
