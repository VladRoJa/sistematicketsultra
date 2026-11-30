from contextlib import nullcontext
from datetime import date, datetime as real_datetime

import pytest
from flask import Flask

from app.warehouse.services import gasca_single_report_runner_impl as runner


class _FixedDateTime(real_datetime):
    @classmethod
    def now(cls, tz=None):
        value = cls(2026, 8, 24, 12, 0, 0)

        if tz is not None:
            return tz.localize(value)

        return value


class _FakePage:
    def goto(self, *args, **kwargs):
        return None

    def wait_for_load_state(self, *args, **kwargs):
        return None


class _FakeLoadingLocator:
    @property
    def first(self):
        return self

    def wait_for(self, *args, **kwargs):
        raise runner.PlaywrightTimeoutError("loader not observed")


class _FakeRowsLocator:
    def count(self):
        return 17


class _FakeWaitPage:
    def __init__(self):
        self.waited_selectors = []
        self.located_selectors = []

    def get_by_text(self, *args, **kwargs):
        return _FakeLoadingLocator()

    def wait_for_selector(self, selector, *args, **kwargs):
        self.waited_selectors.append(selector)

    def locator(self, selector):
        self.located_selectors.append(selector)
        return _FakeRowsLocator()


def _build_runtime():
    return runner.GascaRuntimeConfig(
        user="test",
        password="test",
        login_url="https://example.test/login",
        reportes_url="https://example.test/reportes",
        show_browser=False,
        timezone_name="America/Tijuana",
    )


@pytest.mark.parametrize(
    ("date_from", "date_to", "message"),
    [
        (None, date(2026, 8, 23), "date_from es requerido"),
        (date(2026, 8, 23), None, "date_to es requerido"),
        (
            date(2026, 8, 24),
            date(2026, 8, 23),
            "date_from no puede ser posterior",
        ),
        (
            date(2026, 8, 23),
            date(2026, 8, 25),
            "date_to no puede ser una fecha futura",
        ),
    ],
)
def test_socios_vencidos_rejects_invalid_ranges(
    monkeypatch,
    date_from,
    date_to,
    message,
):
    monkeypatch.setattr(runner, "datetime", _FixedDateTime)

    with pytest.raises(runner.GascaSingleReportRunnerError, match=message):
        runner._validate_socios_vencidos_date_range(
            runtime=_build_runtime(),
            date_from=date_from,
            date_to=date_to,
        )


def test_socios_vencidos_downloads_raw_without_generic_cleanup(
    monkeypatch,
    tmp_path,
):
    captured = {}
    artifact_path = tmp_path / "socios_vencidos.xlsx"

    monkeypatch.setattr(runner, "datetime", _FixedDateTime)
    monkeypatch.setattr(
        runner,
        "_seleccionar_tipo_reporte",
        lambda page, report_name: captured.setdefault(
            "report_name",
            report_name,
        ),
    )

    def fake_fill_dates(*, page, fecha_inicio, fecha_fin):
        captured["fecha_inicio"] = fecha_inicio
        captured["fecha_fin"] = fecha_fin

    monkeypatch.setattr(
        runner,
        "_rellenar_fechas_rango_simple",
        fake_fill_dates,
    )
    monkeypatch.setattr(
        runner,
        "_click_boton_generar",
        lambda page: None,
    )
    monkeypatch.setattr(
        runner,
        "_esperar_tabla_socios_vencidos",
        lambda **kwargs: 17,
    )
    monkeypatch.setattr(
        runner,
        "_resolve_contractual_output_path",
        lambda **kwargs: artifact_path,
    )

    def fake_download(*, destination_path, **kwargs):
        destination_path.write_bytes(b"fake-xlsx")

    monkeypatch.setattr(
        runner,
        "_descargar_excel_desde_tabla",
        fake_download,
    )
    monkeypatch.setattr(
        runner,
        "_limpiar_excel_inplace",
        lambda *args, **kwargs: pytest.fail(
            "socios_vencidos no debe usar la limpieza genérica"
        ),
    )

    app = Flask(__name__)
    with app.app_context():
        returned_path, metadata = runner._run_socios_vencidos_report(
            page=_FakePage(),
            runtime=_build_runtime(),
            date_from=date(2026, 8, 23),
            date_to=date(2026, 8, 23),
        )

    assert returned_path == artifact_path
    assert captured == {
        "report_name": "Reporte Socios Vencidos",
        "fecha_inicio": date(2026, 8, 23),
        "fecha_fin": date(2026, 8, 23),
    }
    assert metadata["date_from"] == "2026-08-23"
    assert metadata["date_to"] == "2026-08-23"
    assert metadata["branch_scope"] == "unfiltered"
    assert metadata["approximate_row_count"] == 17
    assert metadata["raw_file_preserved"] is True


def test_socios_vencidos_waits_for_visible_rows_only():
    page = _FakeWaitPage()
    app = Flask(__name__)

    with app.app_context():
        row_count = runner._esperar_tabla_socios_vencidos(
            page=page,
            timeout_seconds=1,
        )

    assert row_count == 17
    assert page.waited_selectors == [
        "table tbody tr:visible",
        "button:has-text('Exportar')",
    ]
    assert page.located_selectors == [
        "table tbody tr:visible",
    ]


def test_run_gasca_single_report_dispatches_explicit_date_range(
    monkeypatch,
    tmp_path,
):
    captured = {}
    artifact_path = tmp_path / "socios_vencidos.xlsx"
    artifact_path.write_bytes(b"fake-xlsx")

    monkeypatch.setattr(runner, "datetime", _FixedDateTime)
    monkeypatch.setattr(
        runner,
        "_resolve_runtime_config",
        _build_runtime,
    )
    monkeypatch.setattr(
        runner,
        "_authenticated_page",
        lambda runtime: nullcontext(_FakePage()),
    )

    def fake_run(*, page, runtime, date_from, date_to, trigger_source=None):
        captured["date_from"] = date_from
        captured["date_to"] = date_to
        captured["trigger_source"] = trigger_source
        return artifact_path, {
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
        }

    monkeypatch.setattr(
        runner,
        "_run_socios_vencidos_report",
        fake_run,
    )

    app = Flask(__name__)
    with app.app_context():
        result = runner.run_gasca_single_report(
            report_type_key=runner.SOCIOS_VENCIDOS_REPORT_TYPE_KEY,
            run_mode="manual_retry",
            snapshot_kind="daily",
            trigger_source="churn_monthly_refresh",
            date_from=date(2026, 8, 23),
            date_to=date(2026, 8, 23),
        )

    assert captured == {
        "date_from": date(2026, 8, 23),
        "date_to": date(2026, 8, 23),
        "trigger_source": "churn_monthly_refresh",
    }
    assert result["report_type_key"] == "socios_vencidos"
    assert result["metadata"]["date_from"] == "2026-08-23"
    assert result["metadata"]["date_to"] == "2026-08-23"

@pytest.mark.parametrize("start,end,today,requested_start,requested_end", [
    (date(2026,11,1),date(2026,11,7),date(2026,11,30),date(2026,11,2),date(2026,11,8)),
    (date(2026,11,29),date(2026,11,30),date(2026,11,30),date(2026,11,30),date(2026,12,1)),
    (date(2026,12,29),date(2026,12,31),date(2026,12,31),date(2026,12,30),date(2027,1,1)),
    (date(2028,2,29),date(2028,2,29),date(2028,2,29),date(2028,3,1),date(2028,3,1)),
])
def test_churn_compensates_form_only(monkeypatch,tmp_path,start,end,today,requested_start,requested_end):
    from types import SimpleNamespace as NS
    class Fixed(real_datetime):
        @classmethod
        def now(cls,tz=None):
            value=cls(today.year,today.month,today.day,12)
            return tz.localize(value) if tz else value
    captured=[]
    artifact=tmp_path/"churn.xlsx"
    class Page(_FakePage):
        def locator(self, selector):
            assert selector=="input[type='text']"
            return NS(nth=lambda i:NS(input_value=lambda:captured[i].strftime("%m/%d/%Y")))
    monkeypatch.setattr(runner,"datetime",Fixed)
    monkeypatch.setattr(runner,"_seleccionar_tipo_reporte",lambda *a:None)
    monkeypatch.setattr(runner,"_rellenar_fechas_rango_simple",lambda **kw:captured.extend([kw["fecha_inicio"],kw["fecha_fin"]]))
    monkeypatch.setattr(runner,"_click_boton_generar",lambda *a:None)
    monkeypatch.setattr(runner,"_esperar_tabla_socios_vencidos",lambda **kw:17)
    monkeypatch.setattr(runner,"_resolve_contractual_output_path",lambda **kw:artifact)
    monkeypatch.setattr(runner,"_descargar_excel_desde_tabla",lambda **kw:artifact.write_bytes(b"fake-xlsx"))
    with Flask(__name__).app_context():
        path,meta=runner._run_socios_vencidos_report(page=Page(),runtime=_build_runtime(),date_from=start,date_to=end,trigger_source="churn_monthly_refresh")
    assert path==artifact and captured==[requested_start,requested_end]
    assert meta["date_from"]==start.isoformat() and meta["date_to"]==end.isoformat()
    assert meta["gasca_requested_date_from"]==requested_start.isoformat()
    assert meta["gasca_requested_date_to"]==requested_end.isoformat()
    assert meta["gasca_request_date_offset_days"]==1


def test_churn_rejects_future_civil_date_and_oversized_window(monkeypatch):
    monkeypatch.setattr(runner,"datetime",_FixedDateTime)
    with Flask(__name__).app_context():
        with pytest.raises(runner.GascaSingleReportRunnerError,match="fecha futura"):
            runner._run_socios_vencidos_report(page=_FakePage(),runtime=_build_runtime(),
                date_from=date(2026,8,24),date_to=date(2026,8,25),trigger_source="churn_monthly_refresh")
        with pytest.raises(runner.GascaSingleReportRunnerError,match="range exceeds seven days"):
            runner._run_socios_vencidos_report(page=_FakePage(),runtime=_build_runtime(),
                date_from=date(2026,8,17),date_to=date(2026,8,24),trigger_source="churn_monthly_refresh")


def test_churn_rejects_form_that_changes_requested_dates(monkeypatch):
    from types import SimpleNamespace as NS
    class Page(_FakePage):
        def locator(self,selector):
            return NS(nth=lambda i:NS(input_value=lambda:"08/23/2026"))
    monkeypatch.setattr(runner,"datetime",_FixedDateTime)
    monkeypatch.setattr(runner,"_seleccionar_tipo_reporte",lambda *a:None)
    monkeypatch.setattr(runner,"_rellenar_fechas_rango_simple",lambda **kw:None)
    monkeypatch.setattr(runner,"_click_boton_generar",lambda *a:pytest.fail("must not submit altered dates"))
    with Flask(__name__).app_context(), pytest.raises(runner.GascaSingleReportRunnerError,match="did not retain"):
        runner._run_socios_vencidos_report(page=Page(),runtime=_build_runtime(),
            date_from=date(2026,8,23),date_to=date(2026,8,24),trigger_source="churn_monthly_refresh")
