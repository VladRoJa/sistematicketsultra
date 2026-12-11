from datetime import date
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

from openpyxl import load_workbook

from app.warehouse.services import track_excel_export_service as service


def _empty_forecast_histories(
    *,
    track_date,
    current_version,
    sucursal_canons,
):
    return {
        str(canon).strip().upper(): {
            "history": [],
            "missing_dates": [],
        }
        for canon in sucursal_canons
    }


def _fake_bajas_curve(*, target_month):
    assert target_month.day == 1
    return {
        "status": "available",
        "method": "chain_daily_median_share_of_month_close",
        "target_month": target_month,
        "history_end_exclusive": target_month,
        "points": {
            7: {
                "day": 7,
                "samples_count": 39,
                "p25": Decimal("0.345"),
                "median": Decimal("0.376"),
                "p75": Decimal("0.433"),
            },
            8: {
                "day": 8,
                "samples_count": 40,
                "p25": Decimal("0.345"),
                "median": Decimal("0.376"),
                "p75": Decimal("0.433"),
            },
            27: {
                "day": 27,
                "samples_count": 41,
                "p25": Decimal("0.839"),
                "median": Decimal("0.914"),
                "p75": Decimal("0.977"),
            },
        },
    }


def test_daily_mart_raw_includes_official_branch_income_projection(
    monkeypatch,
):
    row = SimpleNamespace(
        sucursal_canon="TEC_MXL",
        ingreso_real_total_mtd=Decimal("80000"),
        ingreso_real_mtd=Decimal("70000"),
    )

    resolved_version = SimpleNamespace(
        id=123,
        version_type="cierre_canonico",
        status="success",
        generated_at_utc=None,
        finished_at_utc=None,
        started_at_utc=None,
    )

    def fake_first_store_income_dates(sucursal_canons):
        assert sucursal_canons == ["TEC_MXL"]
        return {
            "TEC_MXL": date(2025, 8, 22),
        }

    def fake_projection(**kwargs):
        assert kwargs["sucursal_canon"] == "TEC_MXL"
        assert kwargs["target_month"] == date(2026, 8, 1)
        assert kwargs["cutoff_day"] == 27
        assert kwargs["current_income_mtd"] == Decimal("80000")
        assert kwargs["first_store_income_date"] == date(2025, 8, 22)

        return {
            "status": "available",
            "projected_close": "887460.2043673072",
        }

    monkeypatch.setattr(
        service,
        "load_first_store_income_dates_bulk",
        fake_first_store_income_dates,
    )
    monkeypatch.setattr(
        service,
        "build_branch_income_projection_summary",
        fake_projection,
    )
    monkeypatch.setattr(
        service,
        "build_bajas_historical_progress_curve",
        _fake_bajas_curve,
    )
    monkeypatch.setattr(
        service,
        "_load_operational_forecast_histories_bulk",
        _empty_forecast_histories,
    )

    excel_bytes = service.build_track_daily_mart_excel(
        track_date=date(2026, 8, 27),
        generation_mode="official_closed_day",
        resolved_version=resolved_version,
        rows=[row],
    )

    workbook = load_workbook(
        BytesIO(excel_bytes),
        data_only=False,
    )

    worksheet = workbook["Daily Mart Raw"]

    headers = {
        cell.value: cell.column
        for cell in worksheet[1]
    }

    assert "ingreso_proyectado_cierre" in headers
    assert "ingreso_proyeccion_status" in headers

    projection_value = worksheet.cell(
        row=2,
        column=headers["ingreso_proyectado_cierre"],
    ).value

    projection_status = worksheet.cell(
        row=2,
        column=headers["ingreso_proyeccion_status"],
    ).value

    assert projection_value == 887460.2043673072
    assert projection_status == "available"


def test_forecast_sheet_uses_source_cutoffs_and_hides_helper_columns(
    monkeypatch,
):
    row = SimpleNamespace(
        sucursal_canon="VILLAS_DEL_REY",
        usuarios_activos_actual=1206,
        meta_faycgo_mes=Decimal("774242.59"),
        ingreso_real_base_mtd=Decimal("137182"),
        ingreso_real_agregadora_mtd=Decimal("11528.64"),
        ingreso_real_mtd=Decimal("148710.64"),
        meta_clientes_nuevos_mes=114,
        clientes_nuevos_real_mtd=21,
        meta_reactivaciones_mes=118,
        reactivaciones_real_mtd=54,
        meta_bajas_mes=176,
        bajas_reales_mtd=119,
        meta_venta_tienda_mes=Decimal("65252.25"),
        venta_tienda_real_mtd=Decimal("15915"),
        source_business_date_ingresos=date(2026, 9, 8),
        source_business_date_agregadoras=date(2026, 9, 8),
        source_business_date_nuevos=date(2026, 9, 7),
        source_business_date_desempeno=date(2026, 9, 8),
        source_business_date_tienda=date(2026, 9, 7),
    )

    resolved_version = SimpleNamespace(
        id=456,
        version_type="preview",
        status="success",
        generated_at_utc=None,
        finished_at_utc=None,
        started_at_utc=None,
    )

    monkeypatch.setattr(
        service,
        "load_first_store_income_dates_bulk",
        lambda _sucursal_canons: {"VILLAS_DEL_REY": date(2020, 1, 1)},
    )
    monkeypatch.setattr(
        service,
        "build_branch_income_projection_summary",
        lambda **_kwargs: {"status": "available", "projected_close": "1"},
    )
    monkeypatch.setattr(
        service,
        "build_bajas_historical_progress_curve",
        _fake_bajas_curve,
    )
    monkeypatch.setattr(
        service,
        "_load_operational_forecast_histories_bulk",
        _empty_forecast_histories,
    )

    excel_bytes = service.build_track_daily_mart_excel(
        track_date=date(2026, 9, 9),
        generation_mode="manual_preview",
        resolved_version=resolved_version,
        rows=[row],
    )

    workbook = load_workbook(BytesIO(excel_bytes), data_only=False)

    assert workbook.sheetnames[0] == "Forecast"
    assert workbook.sheetnames[1] == service.SENSITIZED_FORECAST_SHEET
    worksheet = workbook["Forecast"]

    assert worksheet["B1"].value == "Track"
    assert worksheet["C1"].value == "A dia"
    assert worksheet["R1"].value == "2026-09-09"
    assert worksheet["V1"].value == "Actualización no disponible"
    for cell_address in ["AC1", "AE1", "AK1", "AM1", "AS1", "AU1", "BM1", "BN1"]:
        assert worksheet[cell_address].value is None

    assert worksheet["C4"].value == "VILLAS DEL REY"
    assert worksheet["W4"].value == "=IFERROR((T4/8)*22,0)+IFERROR((U4/8)*22,0)"
    assert worksheet["AF4"].value == "=IFERROR((AE4/7)*23,0)"
    assert worksheet["AN4"].value == "=IFERROR((AM4/8)*22,0)"
    assert worksheet["AV4"].value == "=IFERROR((AU4/Info!$F$25)-AU4,NA())"
    assert worksheet["BO4"].value == "=IFERROR((BN4/7)*23,0)"

    assert worksheet["X4"].value == "=V4+W4"
    assert worksheet["AG4"].value == "=AE4+AF4"
    assert worksheet["AO4"].value == "=AM4+AN4"
    assert worksheet["AW4"].value == "=AU4+AV4"
    assert worksheet["AY4"].value == "=AS4-AW4"
    assert worksheet["BP4"].value == "=BN4+BO4"

    for helper_column in ["W", "AF", "AN", "AV", "BO"]:
        assert worksheet.column_dimensions[helper_column].hidden is True

    for visible_column in [
        "B", "C", "R", "V", "X", "Y", "AC", "AE", "AG", "AH",
        "AK", "AM", "AO", "AP", "AS", "AU", "AW", "AX", "AY",
        "BM", "BN", "BP", "BQ",
    ]:
        assert worksheet.column_dimensions[visible_column].hidden is False

    assert worksheet.column_dimensions["D"].hidden is True
    assert worksheet.column_dimensions["T"].hidden is True
    assert worksheet.column_dimensions["U"].hidden is True

    metas_op = workbook["Metas OP"]
    assert metas_op["B2"].value is None
    assert metas_op["C2"].value == 9
    assert metas_op["S4"].value == "=(R4/30)*$C$2"

    info = workbook["Info"]
    info_values = {
        row[0].value: row[1].value
        for row in info.iter_rows(min_row=2, max_col=2)
    }
    assert info_values["Forecast bajas - método"] == (
        "Bajas MTD / mediana histórica del % acumulado vs cierre mensual, por día de corte"
    )
    assert info_values["Forecast bajas - método técnico"] == (
        "chain_daily_median_share_of_month_close"
    )

    assert info["D16"].value == (
        "Curva histórica de avance de bajas (% del cierre mensual)"
    )
    assert info["D17"].value == "Día"
    assert info["E17"].value == "Meses históricos"
    assert info["F17"].value == "Mediana aplicada"
    assert info["D25"].value == 8
    assert info["E25"].value == 40
    assert info["F25"].value == 0.376
    assert info["F25"].number_format == service.PERCENT_FORMAT
    assert info["G17"].value is None
    assert info["H17"].value is None


def test_bajas_forecast_formula_fails_closed_without_historical_reference():
    assert service._forecast_bajas_remaining_formula(
        value_column="AU",
        excel_row=4,
        progress_reference=None,
    ) == "=NA()"


def test_sensitized_forecast_matches_forecast_layout_and_keeps_formulas(
    monkeypatch,
):
    track_date = date(2026, 9, 18)
    row = SimpleNamespace(
        track_date=track_date,
        target_month=date(2026, 9, 1),
        sucursal_canon="VILLAS_DEL_REY",
        usuarios_activos_actual=1000,
        meta_faycgo_mes=Decimal("1200"),
        ingreso_real_total_mtd=Decimal("800"),
        ingreso_real_mtd=Decimal("800"),
        ingreso_real_base_mtd=Decimal("700"),
        ingreso_real_agregadora_mtd=Decimal("100"),
        meta_clientes_nuevos_mes=300,
        clientes_nuevos_real_mtd=100,
        meta_reactivaciones_mes=400,
        reactivaciones_real_mtd=200,
        meta_bajas_mes=70,
        bajas_reales_mtd=50,
        meta_venta_tienda_mes=Decimal("5000"),
        venta_tienda_real_mtd=Decimal("3000"),
        source_business_date_ingresos=track_date,
        source_business_date_agregadoras=track_date,
        source_business_date_nuevos=track_date,
        source_business_date_desempeno=track_date,
        source_business_date_tienda=track_date,
    )
    resolved_version = SimpleNamespace(
        id=3918,
        version_type="preview_operativo",
        status="success",
        generated_at_utc=None,
        finished_at_utc=None,
        started_at_utc=None,
    )

    history = [
        {
            "track_date": f"2026-09-{day:02d}",
            "track_daily_version_id": 3900 + day,
            "previous_track_date": f"2026-09-{day - 1:02d}",
            "days_since_previous": 1,
            "is_consecutive_previous_date": True,
            "metrics": {
                "clientes_nuevos": {"daily_delta": "10"},
                "reactivaciones": {"daily_delta": "8"},
                "tienda": {"daily_delta": "100"},
            },
        }
        for day in range(12, 19)
    ]

    monkeypatch.setattr(
        service,
        "load_first_store_income_dates_bulk",
        lambda _canons: {
            "VILLAS_DEL_REY": date(2020, 1, 1),
        },
    )
    monkeypatch.setattr(
        service,
        "build_branch_income_projection_summary",
        lambda **_kwargs: {
            "status": "available",
            "method": "existing_stable_historical_pace",
            "projected_close": "1000",
            "historical_progress_pct_at_cutoff": "80",
            "historical_months": 4,
            "confidence": "alta",
        },
    )
    monkeypatch.setattr(
        service,
        "build_bajas_historical_progress_curve",
        lambda **_kwargs: {
            "status": "available",
            "method": "chain_daily_median_share_of_month_close",
            "points": {
                18: {
                    "day": 18,
                    "samples_count": 42,
                    "p25": Decimal("0.45"),
                    "median": Decimal("0.50"),
                    "p75": Decimal("0.55"),
                }
            },
        },
    )
    monkeypatch.setattr(
        service,
        "_load_operational_forecast_histories_bulk",
        lambda **_kwargs: {
            "VILLAS_DEL_REY": {
                "history": history,
                "missing_dates": [],
            }
        },
    )

    excel_bytes = service.build_track_daily_mart_excel(
        track_date=track_date,
        generation_mode="manual_preview",
        resolved_version=resolved_version,
        rows=[row],
    )

    workbook = load_workbook(
        BytesIO(excel_bytes),
        data_only=False,
    )

    legacy = workbook["Forecast"]
    sensitized = workbook[service.SENSITIZED_FORECAST_SHEET]

    assert legacy["W4"].value == (
        "=IFERROR((T4/18)*12,0)+IFERROR((U4/18)*12,0)"
    )

    for address in (
        "B1",
        "C1",
        "R1",
        "V1",
        "B3",
        "C3",
        "R3",
        "V3",
        "X3",
        "Y3",
        "AC3",
        "AE3",
        "AG3",
        "AH3",
        "AK3",
        "AM3",
        "AO3",
        "AP3",
        "AS3",
        "AU3",
        "AW3",
        "AX3",
        "AY3",
        "BM3",
        "BN3",
        "BP3",
        "BQ3",
    ):
        assert sensitized[address].value == legacy[address].value

    assert {
        str(value) for value in sensitized.merged_cells.ranges
    } == {
        str(value) for value in legacy.merged_cells.ranges
    }

    for helper_column in ("W", "AF", "AN", "AV", "BO"):
        assert (
            sensitized.column_dimensions[helper_column].hidden
            == legacy.column_dimensions[helper_column].hidden
            == True
        )

    assert sensitized["R4"].value == 1200
    assert sensitized["T4"].value == 700
    assert sensitized["U4"].value == 100
    assert sensitized["V4"].value == "=T4+U4"
    assert sensitized["X4"].value == "=IFERROR(Info!$P$12,NA())"
    assert sensitized["W4"].value == "=IFERROR(X4-V4,NA())"
    assert sensitized["Y4"].value == "=IFERROR(X4-R4,NA())"

    assert sensitized["AC4"].value == 300
    assert sensitized["AE4"].value == 100
    assert sensitized["AF4"].value == (
        "=IFERROR(Info!$AG$4*Info!$AE$4,NA())"
    )
    assert sensitized["AG4"].value == "=AE4+AF4"
    assert sensitized["AH4"].value == "=AG4-AC4"

    assert sensitized["AK4"].value == 400
    assert sensitized["AM4"].value == 200
    assert sensitized["AN4"].value == (
        "=IFERROR(Info!$AI$4*Info!$AE$4,NA())"
    )
    assert sensitized["AO4"].value == "=AM4+AN4"
    assert sensitized["AP4"].value == "=AO4-AK4"

    assert sensitized["AS4"].value == 70
    assert sensitized["AU4"].value == 50
    assert sensitized["AV4"].value == (
        "=IFERROR((AU4/Info!$F$35)-AU4,NA())"
    )
    assert sensitized["AW4"].value == "=AU4+AV4"
    assert sensitized["AX4"].value == "=IFERROR(AW4/M4,0)"
    assert sensitized["AY4"].value == "=AS4-AW4"

    assert sensitized["BM4"].value == 5000
    assert sensitized["BN4"].value == 3000
    assert sensitized["BO4"].value == (
        "=IFERROR(Info!$AK$4*Info!$AE$4,NA())"
    )
    assert sensitized["BP4"].value == "=BN4+BO4"
    assert sensitized["BQ4"].value == "=BP4-BM4"

    total_row = next(
        row_idx
        for row_idx in range(1, sensitized.max_row + 1)
        if sensitized[f"C{row_idx}"].value == "TOTAL GENERAL"
    )
    assert str(sensitized[f"X{total_row}"].value).startswith("=SUM(")
    assert str(sensitized[f"AG{total_row}"].value).startswith("=SUM(")
    assert str(sensitized[f"AW{total_row}"].value).startswith("=SUM(")
    assert str(sensitized[f"BP{total_row}"].value).startswith("=SUM(")

    info = workbook["Info"]

    assert info["H12"].value == "VILLAS DEL REY"
    assert info["J12"].value == "existing_stable_historical_pace"
    assert info["M12"].value == 0.8
    assert info["P12"].value == "=IFERROR(L12/M12,NA())"
    assert info["R12"].value == "=IFERROR(P12-Q12,NA())"

    assert info["AD4"].value == "VILLAS DEL REY"
    assert str(info["AE4"].value).startswith("=DAY(EOMONTH(DATE(")
    assert str(info["AF4"].value).startswith("=COUNTIFS(")
    assert "AVERAGEIFS(" in str(info["AG4"].value)
    assert str(info["AH4"].value).startswith("=COUNTIFS(")
    assert "AVERAGEIFS(" in str(info["AI4"].value)
    assert str(info["AJ4"].value).startswith("=COUNTIFS(")
    assert "AVERAGEIFS(" in str(info["AK4"].value)


def test_metas_op_socios_columns_preserve_layout_and_missing_values():
    """Extensión a la derecha: formulas existentes y nulos no son ceros."""
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    service._setup_track_sheet(
        worksheet=sheet,
        track_date=date(2026, 11, 11),
        generation_mode="manual_preview",
        days_in_month=30,
        resolved_version=SimpleNamespace(
            generated_at_utc=None, finished_at_utc=None, started_at_utc=None
        ),
    )
    sheet["D4"], sheet["M4"] = 810, 1200
    sheet["D5"], sheet["M5"] = 600, 300
    service._write_subtotal_row(
        worksheet=sheet, totals_row=6, label="Subtotales 1 GYMS",
        first_data_row=4, last_data_row=4,
    )
    service._write_subtotal_row(
        worksheet=sheet, totals_row=7, label="Subtotales Nuevos",
        first_data_row=5, last_data_row=5,
    )
    service._write_general_totals_row(
        worksheet=sheet, totals_row=8,
        base_totals_row=6, new_totals_row=7,
    )
    service._write_equivalencias_track(
        worksheet=sheet,
        base_rows=[SimpleNamespace(sucursal_canon="VILLA_VERDE")],
        new_rows=[SimpleNamespace(sucursal_canon="SERRANIA")],
        base_start_row=4, new_start_row=5,
        base_totals_row=6, new_totals_row=7, general_totals_row=8,
        equivalencias={
            "estado": "incompleto",
            "fecha_corte": "2026-11-11",
            "por_sucursal": {
                "VILLA_VERDE": {
                    "socios_wellhub_eq": Decimal("15.1"),
                    "socios_totalpass_eq": Decimal("8.833333333333333"),
                },
                "SERRANIA": {
                    "socios_wellhub_eq": Decimal("5.6"),
                    "socios_totalpass_eq": None,
                },
            },
        },
    )
    service._apply_track_sheet_formatting(worksheet=sheet, last_row=8)
    assert sheet["M3"].value == "Socios Ultra al 11 noviembre"
    assert sheet["H3"].value == "Ocupación Ultra 11 noviembre"
    assert [sheet[f"{col}3"].value for col in ("BC", "BD", "BE", "BF", "BG")] == [
        "Wellhub", "TotalPass", "Socios agregadoras", "Socios totales",
        "Ocupación total",
    ]
    assert "Eq" not in " ".join(str(sheet[f"{col}3"].value) for col in ("BC","BD","BE","BF","BG"))
    assert sheet["BC4"].value == 15.1
    assert sheet["BD4"].value > 8.83
    assert sheet["BD5"].value is None
    assert sheet["BE4"].value == '=IF(COUNT(BC4:BD4)=2,SUM(BC4:BD4),"")'
    assert sheet["BF4"].value == '=IF(AND(ISNUMBER(M4),ISNUMBER(BE4)),M4+BE4,"")'
    assert sheet["BG4"].value == '=IF(AND(ISNUMBER(BF4),D4>0),BF4/D4,"")'
    assert sheet["BD7"].value.startswith("=IF(COUNT(BD5:BD5)=ROWS(")
    assert sheet["BF8"].value.startswith("=IF(COUNT(BF6,BF7)=COUNT(D6,D7),")
    assert sheet["BG8"].value == '=IF(AND(ISNUMBER(BF8),D8>0),BF8/D8,"")'
    assert sheet["H4"].value is None or sheet["H4"].data_type in ("f", "n")
    assert sheet.auto_filter.ref == "B3:BG8"
    assert sheet["BC4"].number_format == service.SOCIOS_FORMAT
    assert sheet["BG4"].number_format == service.OCCUPANCY_DECIMAL_FORMAT
    assert "cobertura incompleta" in sheet["BC1"].value


def test_metas_op_historical_totalpass_not_fabricated():
    from openpyxl import Workbook

    sheet = Workbook().active
    service._write_equivalencias_track(
        worksheet=sheet,
        base_rows=[SimpleNamespace(sucursal_canon="VILLAS_DEL_REY")],
        new_rows=[],
        base_start_row=4, new_start_row=5,
        base_totals_row=5, new_totals_row=6, general_totals_row=7,
        equivalencias={
            "estado": "parcial_tarifa_historica",
            "fecha_corte": "2025-01-31",
            "por_sucursal": {
                "VILLAS_DEL_REY": {
                    "socios_wellhub_eq": Decimal("32.5"),
                    "socios_totalpass_eq": None,
                }
            },
        },
    )
    assert sheet["BC4"].value == 32.5
    assert sheet["BD4"].value is None
    assert "sin tabulador histórico" in sheet["BC1"].value
    assert sheet["BE4"].value.startswith("=IF(COUNT(BC4:BD4)=2,")
    assert sheet["BD5"].value.startswith("=IF(COUNT(BD4:BD4)=ROWS(")
    assert sheet["BD6"].value is None



def test_forecast_cohort_subtotals_follow_track_membership(monkeypatch):
    track_date = date(2026, 11, 30)
    rows = [
        SimpleNamespace(
            sucursal_canon=canon,
            track_date=track_date,
            target_month=date(2026, 11, 1),
            usuarios_activos_actual=100,
            meta_faycgo_mes=Decimal("1000"),
            ingreso_real_base_mtd=Decimal("800"),
            ingreso_real_agregadora_mtd=Decimal("100"),
            ingreso_real_mtd=Decimal("900"),
            meta_clientes_nuevos_mes=10,
            clientes_nuevos_real_mtd=9,
            meta_reactivaciones_mes=10,
            reactivaciones_real_mtd=9,
            meta_bajas_mes=10,
            bajas_reales_mtd=9,
            meta_venta_tienda_mes=Decimal("100"),
            venta_tienda_real_mtd=Decimal("90"),
            source_business_date_ingresos=track_date,
            source_business_date_agregadoras=track_date,
            source_business_date_nuevos=track_date,
            source_business_date_desempeno=track_date,
            source_business_date_tienda=track_date,
        )
        for canon in reversed(service.TRACK_BRANCH_ORDER)
    ]
    version = SimpleNamespace(
        id=123,
        version_type="official_closed",
        status="success",
        generated_at_utc=None,
        finished_at_utc=None,
        started_at_utc=None,
    )
    monkeypatch.setattr(service, "load_first_store_income_dates_bulk", lambda _canons: {})
    monkeypatch.setattr(service, "build_branch_income_projection_summary", lambda **_kwargs: {})
    monkeypatch.setattr(service, "build_bajas_historical_progress_curve", _fake_bajas_curve)
    monkeypatch.setattr(service, "_load_operational_forecast_histories_bulk", _empty_forecast_histories)

    workbook = load_workbook(
        BytesIO(service.build_track_daily_mart_excel(
            track_date=track_date,
            generation_mode="manual_preview",
            resolved_version=version,
            rows=rows,
        )),
        data_only=False,
    )
    # Keep the regional layout unchanged, but aggregate the actual cohorts.
    new_rows = [29, 30, 35, 36, 37]
    base_rows = [*range(4, 10), *range(12, 19), *range(21, 25), 27, 28, 33, 34]
    assert len(base_rows) == 21
    for sheet_name in ("Forecast", service.SENSITIZED_FORECAST_SHEET):
        sheet = workbook[sheet_name]
        assert [sheet[f"C{i}"].value for i in new_rows] == [
            "SALTILLO VILLALTA", "SERRANIA", "INSURGENTES", "TLALNEPANTLA", "METEPEC",
        ]
        assert sheet["C33"].value == "SEND CHIH"
        assert sheet["C34"].value == "IXTAPALUCA"
        assert sheet["C40"].value == "Subtotales 21 GYMS"
        assert sheet["C41"].value == "Subtotales Nuevos"
        assert sheet["C42"].value == "TOTAL GENERAL"
        for col in service.FORECAST_SUM_COLUMNS:
            assert sheet[f"{col}40"].value == "=SUM(" + ",".join(f"{col}{i}" for i in base_rows) + ")"
            assert sheet[f"{col}41"].value == "=SUM(" + ",".join(f"{col}{i}" for i in new_rows) + ")"
            assert sheet[f"{col}42"].value == f"=SUM({col}40,{col}41)"
            assert sheet[f"{col}31"].value == f"=SUM({col}27:{col}30)"
            assert sheet[f"{col}38"].value == f"=SUM({col}33:{col}37)"
        for i in (40, 41, 42):
            assert sheet[f"AX{i}"].value == f"=IFERROR(AW{i}/M{i},0)"


def test_metas_op_uses_carried_totals_and_original_occupation_not_current_ultra():
    from openpyxl import Workbook

    sheet = Workbook().active
    base = [SimpleNamespace(sucursal_canon="A", usuarios_activos_actual=1200,
                            m2_sin_circulaciones=900)]
    new = [SimpleNamespace(sucursal_canon="B", usuarios_activos_actual=500,
                           m2_sin_circulaciones=400)]
    projected = {
        "A": dict(equivalentes_decimales=dict(
            socios_wellhub_eq="20.25", socios_totalpass_eq="10.25",
            socios_agregadoras_eq="30.50", socios_totales_eq="1130.50"),
            equivalentes_total_corte="2026-12-10", equivalentes_ocupacion_corte="2026-12-10",
            equivalentes_total_arrastrado=True, equivalentes_ocupacion_arrastrada=True,
            equivalentes_ocupacion_numerador="1130.50", equivalentes_ocupacion_m2="500"),
        "B": dict(equivalentes_decimales=dict(
            socios_wellhub_eq="4.5", socios_totalpass_eq="5.5",
            socios_agregadoras_eq="10", socios_totales_eq="510"),
            equivalentes_total_corte="2026-12-10", equivalentes_ocupacion_corte="2026-12-10",
            equivalentes_total_arrastrado=False, equivalentes_ocupacion_arrastrada=False,
            equivalentes_ocupacion_numerador="510", equivalentes_ocupacion_m2="400"),
    }
    service._write_equivalencias_track(
        worksheet=sheet, base_rows=base, new_rows=new,
        base_start_row=4, new_start_row=5,
        base_totals_row=6, new_totals_row=7, general_totals_row=8,
        equivalencias=dict(estado="completo", fecha_corte="2026-12-10",
                           config_version=1, mart_equivalentes=projected),
    )
    assert sheet["BF4"].value == 1130
    assert sheet["BG4"].value == float(Decimal("1130.50") / 500)
    assert sheet["BF8"].value == 1640
    assert sheet["BG8"].value == float(Decimal("1640.50") / 900)
    assert "2026-12-10" in sheet["BF4"].comment.text
    assert "último corte válido" in sheet["BC1"].value
