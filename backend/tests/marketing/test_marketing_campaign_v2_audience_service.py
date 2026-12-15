from __future__ import annotations

from datetime import date, datetime
import ast
import inspect
from types import SimpleNamespace as NS

import pytest

from app.services import marketing_campaign_v2_audience_service as service


@pytest.fixture(autouse=True)
def _empty_blacklist(monkeypatch):
    monkeypatch.setattr(service, "get_blacklisted_phones", lambda **_kwargs: set())


def test_v2_module_has_no_reactivation_service_import_boundary():
    source = inspect.getsource(service)
    tree = ast.parse(source)
    imported_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)

    assert "app.services.marketing_reactivation_service" not in imported_modules
    assert "normalize_reactivation_tariff_key" not in source
    assert "app.services.marketing_tariff_normalization" in imported_modules


def _candidate(
    row_id: int,
    *,
    tariff: str | None = "DOM",
    phone: str | None = None,
    branch: str = "BRANCH A",
    name: str | None = None,
    source: str = service.SOURCE_EXPIRED_MEMBERS,
    adeudo: str | None = None,
):
    return service.MarketingCampaignV2AudienceCandidate(
        source=source,
        source_ref_type=(
            "SOCIOS_VENCIDOS_CARTERA"
            if source == service.SOURCE_EXPIRED_MEMBERS
            else "SOCIOS_ACTIVOS_SNAPSHOT_ROW"
        ),
        source_ref_id=row_id,
        source_snapshot_id=(7 if source == service.SOURCE_ACTIVE_MEMBERS else None),
        phone_raw=phone,
        phone_mx10=phone,
        member_id=(f"SOCIO-{row_id}" if source == service.SOURCE_ACTIVE_MEMBERS else None),
        member_pin=f"PIN-{row_id}",
        member_name=name or f"Socio {row_id}",
        sucursal=branch,
        sucursal_key=branch,
        tarifa_raw=tariff,
        fecha_vencimiento=date(2026, 8, 15),
        adeudo=service._optional_decimal_value(adeudo),
        current_status=(
            service.current_status.STATUS_NOT_FOUND
            if source == service.SOURCE_EXPIRED_MEMBERS
            else None
        ),
    )


def _source_result(candidates, *, blocked=(), universe=None, scoped=None, metadata=None):
    rows = tuple(candidates)
    return service._SourceLoadResult(
        universe_count=len(rows) if universe is None else universe,
        scoped_count=len(rows) if scoped is None else scoped,
        candidates=rows,
        current_status_blocked=tuple(blocked),
        current_status_counts={},
        metadata=metadata or {"fixture": True},
    )


def _catalog():
    return {
        "DOM": ("Domiciliado", "DOMICILIADO"),
        "TRI": ("Trimestre", "TRIMESTRAL"),
        "CON": ("Convenio", "CONVENIO"),
        "SEM": ("Semestre", "SEMESTRE"),
        "EST": ("Estudiante", "ESTUDIANTE"),
        "MES": ("Semana", "MES"),
        "OUT": ("Agregadora", "OUT_OF_SEGMENT"),
    }


def _install(monkeypatch, candidates, *, source=service.SOURCE_EXPIRED_MEMBERS, blocked=()):
    result = _source_result(candidates, blocked=blocked)
    if source == service.SOURCE_EXPIRED_MEMBERS:
        monkeypatch.setattr(service, "_load_expired_source", lambda **_: result)
    else:
        monkeypatch.setattr(service, "_load_active_source", lambda **_: result)
    monkeypatch.setattr(service, "_read_v2_tariff_catalog", lambda **_: _catalog())


def _preview(monkeypatch, candidates, *, families=("DOMICILIADO", "TRIMESTRAL")):
    _install(monkeypatch, candidates)
    return service.build_campaign_v2_audience_preview(
        source="EXPIRED_MEMBERS",
        audience_families=families,
        allowed_sucursal_keys=None,
        expiration_date_from="2026-08-01",
        expiration_date_to="2026-08-31",
        session=object(),
    )


def test_expired_audience_excludes_paused_before_deduplication(monkeypatch):
    from dataclasses import replace
    from app.services import marketing_contract_pause_shared as shared
    from app.services.marketing_contract_pause_gate import PauseEvidence
    monkeypatch.setattr(shared,"current_marketing_pause",lambda **kw:
        PauseEvidence(9,"a"*64,"b"*64,frozenset({"42"})))
    rows = [
        replace(_candidate(1,phone="6861000001"),member_id="42"),
        replace(_candidate(2,phone="6861000001"),member_id="43"),
        replace(_candidate(3,phone="6861000002"),member_id="44"),
        _candidate(4,phone="6861000003"),
    ]
    preview = _preview(monkeypatch, rows)
    assert preview["unique_recipient_count"] == 1
    assert sum(x["count"] for x in preview["source_metadata"]["contract_pause_exclusions"]) == 2


def test_preview_or_families_separates_mes_out_of_segment_unclassified_and_invalid(monkeypatch):
    rows = [
        _candidate(1, tariff="DOM", phone="6861000001"),
        _candidate(2, tariff="TRI", phone="6861000002"),
        _candidate(3, tariff="CON", phone="6861000003"),
        _candidate(4, tariff="MES", phone="6861000004"),
        _candidate(5, tariff="OUT", phone="6861000005"),
        _candidate(6, tariff="UNKNOWN", phone="6861000006"),
        _candidate(7, tariff="DOM", phone=None),
    ]

    preview = _preview(monkeypatch, rows)

    assert preview["universe_count"] == 7
    assert preview["filtered_count"] == 3
    assert preview["family_counts"] == {
        "DOMICILIADO": 2,
        "TRIMESTRAL": 1,
        "CONVENIO": 1,
        "SEMESTRE": 0,
        "ESTUDIANTE": 0,
        "MES": 1,
        "OUT_OF_SEGMENT": 1,
    }
    assert preview["unclassified_family_count"] == 1
    assert preview["out_of_segment_count"] == 1
    assert preview["invalid_phone_count"] == 1
    assert preview["duplicate_count"] == 0
    assert preview["unique_recipient_count"] == 2


def test_selected_family_domain_rejects_mes_and_out_of_segment():
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
        service._normalize_family_selection(["MES"])
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
        service._normalize_family_selection(["OUT_OF_SEGMENT"])
    assert service._normalize_family_selection(["TRIMESTRAL", "DOMICILIADO"]) == (
        "DOMICILIADO",
        "TRIMESTRAL",
    )


def test_deduplication_is_deterministic_and_never_picks_conflicting_metadata_silently():
    first = _candidate(20, tariff="DOM", phone="6861000001", name="Nombre B")
    second = _candidate(10, tariff="TRI", phone="6861000001", name="Nombre A")
    classified_first = service._classify_candidate(first, tariff_catalog=_catalog())
    classified_second = service._classify_candidate(second, tariff_catalog=_catalog())

    recipients_a, duplicates_a = service._deduplicate_candidates(
        (classified_first, classified_second)
    )
    recipients_b, duplicates_b = service._deduplicate_candidates(
        (classified_second, classified_first)
    )

    assert service._serialize_recipient(recipients_a[0]) == service._serialize_recipient(recipients_b[0])
    assert [row.source_ref_id for row in duplicates_a] == [20]
    assert [row.source_ref_id for row in duplicates_b] == [20]
    recipient = recipients_a[0]
    assert recipient.member_name is None
    assert recipient.tarifa_raw is None
    assert recipient.audience_family is None
    assert {"member_name", "tarifa_raw", "tarifa_key", "categoria_tarifa", "audience_family"} <= set(
        recipient.conflict_fields
    )
    assert [row.source_ref_id for row in recipient.evidence_rows] == [10, 20]


def test_detail_is_stable_paginated_and_matches_preview(monkeypatch):
    rows = [
        _candidate(3, tariff="DOM", phone="6861000003"),
        _candidate(1, tariff="DOM", phone="6861000001"),
        _candidate(2, tariff="DOM", phone="6861000002"),
    ]
    _install(monkeypatch, rows)

    kwargs = dict(
        source="EXPIRED_MEMBERS",
        audience_families=["DOMICILIADO"],
        allowed_sucursal_keys=None,
        bucket="RECIPIENTS",
        expiration_date_from="2026-08-01",
        expiration_date_to="2026-08-31",
        session=object(),
    )
    page_1 = service.build_campaign_v2_audience_preview_detail(page=1, page_size=2, **kwargs)
    page_2 = service.build_campaign_v2_audience_preview_detail(page=2, page_size=2, **kwargs)

    assert page_1["total"] == 3
    assert [row["phone_mx10"] for row in page_1["rows"]] == ["6861000001", "6861000002"]
    assert [row["phone_mx10"] for row in page_2["rows"]] == ["6861000003"]


def test_detail_fails_closed_when_bucket_count_diverges(monkeypatch):
    rows = [_candidate(1, tariff="DOM", phone="6861000001")]
    _install(monkeypatch, rows)
    monkeypatch.setattr(service, "_bucket_rows", lambda *args, **kwargs: [])

    with pytest.raises(RuntimeError, match="no coincide"):
        service.build_campaign_v2_audience_preview_detail(
            source="EXPIRED_MEMBERS",
            audience_families=["DOMICILIADO"],
            allowed_sucursal_keys=None,
            bucket="RECIPIENTS",
            expiration_date_from="2026-08-01",
            expiration_date_to="2026-08-31",
            session=object(),
        )


class _Query:
    def __init__(self, rows):
        self.rows = list(rows)
    def filter(self, *args):
        return self
    def order_by(self, *args):
        return self
    def all(self):
        return list(self.rows)


class _Session:
    def __init__(self, rows, expected_model=None):
        self.rows = rows
        self.expected_model = expected_model
        self.queried_models = []
    def query(self, model):
        self.queried_models.append(model)
        if self.expected_model is not None:
            assert model is self.expected_model
        return _Query(self.rows)
    def add(self, _row):
        raise AssertionError("Audience Builder V2 no debe persistir datos.")


def test_expired_adapter_uses_inclusive_range_scope_and_current_status_without_iventas(monkeypatch):
    rows = [
        NS(id=1, fecha_vencimiento_date=date(2026, 7, 31), sucursal_key="BRANCH A", sucursal_raw="BRANCH A", telefono_raw="6861000001", telefono_digits="6861000001", pin="1", nombre="Antes", tarifa="DOM"),
        NS(id=2, fecha_vencimiento_date=date(2026, 8, 1), sucursal_key="BRANCH A", sucursal_raw="BRANCH A", telefono_raw="6861000002", telefono_digits="6861000002", pin="2", nombre="Desde", tarifa="DOM"),
        NS(id=3, fecha_vencimiento_date=date(2026, 8, 31), sucursal_key="BRANCH A", sucursal_raw="BRANCH A", telefono_raw="6861000003", telefono_digits="6861000003", pin="3", nombre="Hasta", tarifa="TRI"),
        NS(id=4, fecha_vencimiento_date=date(2026, 8, 15), sucursal_key="BRANCH B", sucursal_raw="BRANCH B", telefono_raw="6861000004", telefono_digits="6861000004", pin="4", nombre="Otra", tarifa="DOM"),
        NS(id=5, fecha_vencimiento_date=date(2026, 9, 1), sucursal_key="BRANCH A", sucursal_raw="BRANCH A", telefono_raw="6861000005", telefono_digits="6861000005", pin="5", nombre="Despues", tarifa="DOM"),
    ]
    calls = {}
    context = NS(activos_snapshot_id=88, activos_cutoff_date="2026-09-01")

    def prepare(**kwargs):
        calls["minimum_cutoff_date"] = kwargs["minimum_cutoff_date"]
        return context

    def resolve(**kwargs):
        calls["resolved_ids"] = [row.id for row in kwargs["vencidos_rows"]]
        return (
            NS(vencido_row_id=2, status=service.current_status.STATUS_NOT_FOUND),
            NS(vencido_row_id=3, status=service.current_status.STATUS_ACTIVE_CONFIRMED),
        )

    monkeypatch.setattr(service.current_status, "prepare_socios_vencidos_current_status_context", prepare)
    monkeypatch.setattr(service.current_status, "resolve_socios_vencidos_rows_with_context", resolve)
    result = service._load_expired_source(
        date_from=date(2026, 8, 1),
        date_to=date(2026, 8, 31),
        allowed_sucursal_keys=("BRANCH A",),
        session=_Session(rows),
    )

    assert result.universe_count == 3
    assert result.scoped_count == 2
    assert [row.source_ref_id for row in result.candidates] == [2]
    assert [row.source_ref_id for row in result.current_status_blocked] == [3]
    assert calls["minimum_cutoff_date"] == date(2026, 8, 31)
    assert calls["resolved_ids"] == [2, 3]
    source_text = inspect.getsource(service).lower()
    assert "marketing_iventas" not in source_text
    assert "reactivation_group" not in source_text


def test_active_adapter_uses_latest_canonical_snapshot_scope_and_row_reference(monkeypatch):
    rows = [
        NS(id=10, row_index=2, snapshot_id=7, id_socio="A10", pin="10", nombre="B", sucursal_raw="BRANCH B", fecha_vencimiento_date=date(2026, 10, 1), tarifa="DOM", lada_raw="686", telefono_raw="1234567", telefono_digits="1234567"),
        NS(id=9, row_index=1, snapshot_id=7, id_socio="A9", pin="9", nombre="A", sucursal_raw="BRANCH A", fecha_vencimiento_date=date(2026, 10, 1), tarifa="TRI", lada_raw="686", telefono_raw="7654321", telefono_digits="7654321"),
    ]
    snapshot = NS(
        id=7,
        cutoff_date=date(2026, 9, 30),
        captured_at=datetime(2026, 9, 30, 8, 0),
        snapshot_kind="daily",
    )
    calls = {}

    def resolve(**kwargs):
        calls.update(kwargs)
        return snapshot

    monkeypatch.setattr(service.activos_resolver, "resolve_latest_canonical_socios_activos_snapshot", resolve)
    session = _Session(rows, expected_model=service.SociosActivosSnapshotRowORM)
    result = service._load_active_source(
        allowed_sucursal_keys=("BRANCH A",),
        session=session,
    )

    assert calls["minimum_cutoff_date"] == date.min
    assert result.universe_count == 2
    assert result.scoped_count == 1
    assert result.metadata["activos_snapshot_id"] == 7
    assert result.metadata["activos_cutoff_date"] == "2026-09-30"
    assert result.candidates[0].source_ref_type == "SOCIOS_ACTIVOS_SNAPSHOT_ROW"
    assert result.candidates[0].source_ref_id == 9
    assert result.candidates[0].source_snapshot_id == 7
    assert result.candidates[0].phone_mx10 == "6867654321"


def test_tariff_catalog_reader_uses_only_v2_catalog_models_with_override_precedence():
    snapshot_rows = [
        NS(
            tarifa_key="DOM",
            categoria_tarifa="Domiciliado",
            audience_family="DOMICILIADO",
        ),
        NS(
            tarifa_key="SHARED",
            categoria_tarifa="Snapshot",
            audience_family="TRIMESTRAL",
        ),
    ]
    override_rows = [
        NS(
            tarifa_key="SHARED",
            categoria_tarifa="Override",
            audience_family="CONVENIO",
        )
    ]

    class Session:
        def __init__(self):
            self.queried_models = []

        def query(self, model):
            self.queried_models.append(model)
            if model is service.MarketingCampaignV2TariffORM:
                return _Query(snapshot_rows)
            if model is service.MarketingCampaignV2TariffOverrideORM:
                return _Query(override_rows)
            raise AssertionError(f"Modelo no esperado: {model}")

    session = Session()
    catalog = service._read_v2_tariff_catalog(session=session)

    assert catalog == {
        "DOM": ("Domiciliado", "DOMICILIADO"),
        "SHARED": ("Override", "CONVENIO"),
    }
    assert session.queried_models == [
        service.MarketingCampaignV2TariffORM,
        service.MarketingCampaignV2TariffOverrideORM,
    ]
    source_text = inspect.getsource(service)
    assert "MarketingReactivationTariffORM" not in source_text


def test_current_status_blocked_has_consistent_drilldown(monkeypatch):
    blocked = service.MarketingCampaignV2AudienceCandidate(
        source=service.SOURCE_EXPIRED_MEMBERS,
        source_ref_type="SOCIOS_VENCIDOS_CARTERA",
        source_ref_id=99,
        member_pin="99",
        member_name="Activo detectado",
        sucursal="BRANCH A",
        sucursal_key="BRANCH A",
        tarifa_raw="DOM",
        fecha_vencimiento=date(2026, 8, 20),
        current_status=service.current_status.STATUS_ACTIVE_CONFIRMED,
        evidence=("CURRENT_STATUS:ACTIVE_CONFIRMED",),
    )
    _install(monkeypatch, [_candidate(1, tariff="DOM", phone="6861000001")], blocked=[blocked])

    detail = service.build_campaign_v2_audience_preview_detail(
        source="EXPIRED_MEMBERS",
        audience_families=["DOMICILIADO"],
        allowed_sucursal_keys=None,
        bucket="CURRENT_STATUS_BLOCKED",
        expiration_date_from="2026-08-01",
        expiration_date_to="2026-08-31",
        session=object(),
    )
    assert detail["total"] == 1
    assert detail["rows"][0]["source_ref_id"] == 99


def test_adeudo_min_is_inclusive_and_combines_with_family_and_iventas(monkeypatch):
    rows = [
        _candidate(1, tariff="DOM", phone="6861000001", adeudo="3000.00"),
        _candidate(2, tariff="DOM", phone="6861000002", adeudo="4500.00"),
        _candidate(3, tariff="DOM", phone="6861000003", adeudo="2999.99"),
        _candidate(4, tariff="TRI", phone="6861000004", adeudo="5000.00"),
        _candidate(5, tariff="DOM", phone="6861000005", adeudo=None),
    ]
    _install(monkeypatch, rows)
    monkeypatch.setattr(
        service,
        "get_latest_iventas_status_by_phone",
        lambda **_kwargs: {
            "sync_run_ids": [91],
            "period_keys": ["IVENTAS-2026-09"],
            "statuses": {
                "6861000001": "VIEWED",
                "6861000002": "DELIVERED",
                "6861000004": "VIEWED",
            },
        },
    )

    preview = service.build_campaign_v2_audience_preview(
        source=service.SOURCE_EXPIRED_MEMBERS,
        audience_families=["DOMICILIADO"],
        allowed_sucursal_keys=None,
        expiration_date_from="2026-08-01",
        expiration_date_to="2026-08-31",
        adeudo_min="3000",
        iventas_current_statuses=["VIEWED"],
        session=object(),
    )

    assert preview["filters"]["adeudo_min"] == "3000"
    assert preview["source_metadata"]["adeudo_min"] == "3000"
    assert preview["family_counts"]["DOMICILIADO"] == 2
    assert preview["family_counts"]["TRIMESTRAL"] == 1
    assert preview["filtered_count"] == 2
    assert preview["unique_recipient_count"] == 1


@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity", "texto"])
def test_adeudo_min_rejects_invalid_values(value):
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
        service._normalize_adeudo_min(value)


def test_adeudo_min_only_applies_to_expired_members(monkeypatch):
    _install(
        monkeypatch,
        [_candidate(
            1,
            source=service.SOURCE_ACTIVE_MEMBERS,
            tariff="DOM",
            phone="6861000001",
        )],
        source=service.SOURCE_ACTIVE_MEMBERS,
    )
    with pytest.raises(
        service.MarketingCampaignV2AudienceValidationError,
        match="sólo aplica a EXPIRED_MEMBERS",
    ):
        service.build_campaign_v2_audience_preview(
            source=service.SOURCE_ACTIVE_MEMBERS,
            audience_families=["DOMICILIADO"],
            allowed_sucursal_keys=None,
            adeudo_min="3000",
            session=object(),
        )


@pytest.mark.parametrize(
    "source",
    [service.SOURCE_EXPIRED_MEMBERS, service.SOURCE_ACTIVE_MEMBERS],
)
def test_blacklist_excludes_phone_from_member_sources_and_exposes_detail(
    monkeypatch,
    source,
):
    rows = [
        _candidate(1, tariff="DOM", phone="6861000001", source=source),
        _candidate(2, tariff="DOM", phone="6861000002", source=source),
    ]
    _install(monkeypatch, rows, source=source)
    monkeypatch.setattr(
        service,
        "get_blacklisted_phones",
        lambda **_kwargs: {"6861000002"},
    )

    kwargs = {
        "source": source,
        "audience_families": ["DOMICILIADO"],
        "allowed_sucursal_keys": None,
        "session": object(),
    }
    if source == service.SOURCE_EXPIRED_MEMBERS:
        kwargs.update(
            {
                "expiration_date_from": "2026-08-01",
                "expiration_date_to": "2026-08-31",
            }
        )

    preview = service.build_campaign_v2_audience_preview(**kwargs)
    detail = service.build_campaign_v2_audience_preview_detail(
        bucket="BLACKLIST",
        page=1,
        page_size=50,
        **kwargs,
    )

    assert preview["blacklist_excluded_count"] == 1
    assert preview["unique_recipient_count"] == 1
    assert detail["total"] == 1
    assert detail["rows"][0]["phone_mx10"] == "6861000002"


def test_winback_adeudo_max_zero_is_exact_and_unknown_is_not_zero(monkeypatch):
    rows = [
        _candidate(1, tariff="DOM", phone="6861000001", adeudo="0"),
        _candidate(2, tariff="DOM", phone="6861000002", adeudo="0.01"),
        _candidate(3, tariff="DOM", phone="6861000003", adeudo=None),
        _candidate(4, tariff="DOM", phone="6861000004", adeudo="2999.99"),
        _candidate(5, tariff="DOM", phone="6861000005", adeudo="3000"),
    ]
    _install(monkeypatch, rows)
    base = {
        "source": service.SOURCE_EXPIRED_MEMBERS,
        "audience_families": ["DOMICILIADO"],
        "allowed_sucursal_keys": None,
        "expiration_date_from": "2020-01-01",
        "expiration_date_to": "2026-09-30",
        "session": object(),
    }
    zero = service.build_campaign_v2_audience_preview(
        **base, adeudo_min="0", adeudo_max="0"
    )
    low = service.build_campaign_v2_audience_preview(
        **base, adeudo_min="0.01", adeudo_max="2999.99"
    )
    high = service.build_campaign_v2_audience_preview(
        **base, adeudo_min="3000"
    )
    assert (zero["unique_recipient_count"], low["unique_recipient_count"], high["unique_recipient_count"]) == (1, 2, 1)
    assert zero["filters"]["adeudo_max"] == "0"
    assert zero["source_metadata"]["adeudo_max"] == "0"


@pytest.mark.parametrize("max_value", ["-1", "NaN", "Infinity", "texto", True])
def test_winback_adeudo_max_rejects_invalid(max_value):
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
        service._normalize_adeudo_max(max_value)


def test_winback_range_reversed_is_rejected_before_loading_source(monkeypatch):
    _install(monkeypatch, [])
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError, match="mayor"):
        service.build_campaign_v2_audience_preview(
            source=service.SOURCE_EXPIRED_MEMBERS,
            audience_families=["DOMICILIADO"],
            allowed_sucursal_keys=None,
            expiration_date_from="2020-01-01",
            expiration_date_to="2026-09-30",
            adeudo_min="3000",
            adeudo_max="2999.99",
            session=object(),
        )


def test_winback_branch_include_exclude_and_scope_guard(monkeypatch):
    rows = [
        _candidate(101, tariff="DOM", phone="6860000101", branch="BRANCH A", adeudo="3200"),
        _candidate(102, tariff="DOM", phone="6860000102", branch="BRANCH B", adeudo="3500"),
        _candidate(103, tariff="DOM", phone="6860000103", branch="BRANCH A", adeudo="2800"),
    ]
    _install(monkeypatch, rows)
    monkeypatch.setattr(
        service,
        "_campaign_branch_identity_index",
        lambda **_: {"BRANCH A": "CANON A", "BRANCH B": "CANON B"},
    )
    base = {
        "source": service.SOURCE_EXPIRED_MEMBERS,
        "audience_families": ["DOMICILIADO"],
        "allowed_sucursal_keys": None,
        "expiration_date_from": "2020-01-01",
        "expiration_date_to": "2026-09-30",
        "adeudo_min": "3000",
        "session": object(),
    }
    included = service.build_campaign_v2_audience_preview(
        **base, selected_sucursal_keys=["BRANCH A"]
    )
    excluded = service.build_campaign_v2_audience_preview(
        **base, excluded_sucursal_keys=["BRANCH A"]
    )
    assert included["unique_recipient_count"] == 1
    assert excluded["unique_recipient_count"] == 1
    assert included["filters"]["selected_sucursal_keys"] == ["BRANCH A"]
    assert excluded["filters"]["excluded_sucursal_keys"] == ["BRANCH A"]
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError, match="excede"):
        service.build_campaign_v2_audience_preview(
            **(base | {"allowed_sucursal_keys": ["BRANCH A"]}),
            selected_sucursal_keys=["BRANCH B"],
        )
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError, match="combines"):
        service.build_campaign_v2_audience_preview(
            **base,
            selected_sucursal_keys=["BRANCH A"],
            excluded_sucursal_keys=["BRANCH B"],
        )


def test_winback_canonical_branch_index_accepts_aliases_and_rejects_collisions():
    from types import SimpleNamespace
    catalogs = [
        SimpleNamespace(sucursal_canon="A", track_label="TRACK A", sucursal_id=1),
        SimpleNamespace(sucursal_canon="B", track_label="TRACK B", sucursal_id=2),
    ]
    aliases = [
        SimpleNamespace(sucursal_canon="A", raw_branch_name="ALIAS A"),
        SimpleNamespace(sucursal_canon="A", raw_branch_name="SHARED"),
        SimpleNamespace(sucursal_canon="B", raw_branch_name="SHARED"),
    ]
    class FakeQuery:
        def __init__(self, rows):
            self.rows = rows
        def filter(self, *args):
            return self
        def all(self):
            return self.rows
    class FakeSession:
        def query(self, model):
            return FakeQuery(
                catalogs if model is service.TrackBranchCatalogORM else aliases
            )
    branch_index = service._campaign_branch_identity_index(session=FakeSession())
    assert branch_index["ALIAS A"] == "A"
    assert branch_index["TRACK B"] == "B"
    assert "SHARED" not in branch_index


@pytest.mark.parametrize("source", ["EXPIRED_MEMBERS", "ACTIVE_MEMBERS"])
def test_commercial_segments_select_special_only_explicitly(monkeypatch, source):
    rows = [
        _candidate(i, tariff=tariff, phone=f"686100{i:04d}", source=source)
        for i, tariff in enumerate(["DOM", "MONTH", "PASE RECORRIDO", "GYMPASS", "TOTAL PASS", "1 DIA", "INSCRIPCIÓN $250", "ANUAL", "UNKNOWN"], 1)
    ]
    _install(monkeypatch, rows, source=source)
    catalog = {
        "DOM": ("Domiciliado", "DOMICILIADO"),
        "MONTH": ("Mensualidad", "DOMICILIADO"),
        "PASE RECORRIDO": ("Pase de Cortesía", "DOMICILIADO"),
        "GYMPASS": ("Agregadora", "OUT_OF_SEGMENT"),
        "TOTAL PASS": ("Agregadora", "OUT_OF_SEGMENT"),
        "1 DIA": ("Diario", "DOMICILIADO"),
        "INSCRIPCIÓN $250": ("Mensualidad", "DOMICILIADO"),
        "ANUAL": ("Anualidad", "SEMESTRE"),
    }
    monkeypatch.setattr(service, "_read_v2_tariff_catalog", lambda **_: catalog)
    base = dict(source=source, allowed_sucursal_keys=None, session=object())
    if source == "EXPIRED_MEMBERS":
        base.update(expiration_date_from="2026-08-01", expiration_date_to="2026-08-31")
    else:
        base.update(expiration_date_from=None, expiration_date_to=None)
    legacy = service._build_campaign_v2_audience_plan(**base, audience_families=["DOMICILIADO", "SEMESTRE"])
    assert {r.tarifa_raw for r in legacy.recipients} == {"DOM", "MONTH", "ANUAL"}
    manual = service._build_campaign_v2_audience_plan(
        **base, audience_families=None, commercial_segments=["AGREGADORA"],
    )
    assert {r.tarifa_raw for r in manual.recipients} == {"GYMPASS", "TOTAL PASS"}
    assert manual.filters["commercial_segments"] == ["AGREGADORA"]
    assert "audience_families" not in manual.filters
    preview = service._serialize_preview(manual)
    assert preview["segment_counts"]["AGREGADORA"] == 2
    assert preview["segment_counts"]["PASE_CORTESIA"] == 1
    assert preview["segment_counts"]["DIARIO"] == 1
    selected = service._build_campaign_v2_audience_plan(
        **base, audience_families=None, commercial_segments=["AGREGADORA"], tariff_keys=["gympass"],
    )
    assert {r.tarifa_raw for r in selected.recipients} == {"GYMPASS"}
    assert selected.filters["tariff_keys"] == ["GYMPASS"]
    membership = service._build_campaign_v2_audience_plan(
        **base, audience_families=None, commercial_segments=list(service.COMMERCIAL_MEMBERSHIP_SEGMENTS),
    )
    assert {r.tarifa_raw for r in membership.recipients} == {"DOM", "MONTH", "ANUAL"}
    for extra in [
        {"commercial_segments": ["AGREGADORA"], "tariff_keys": ["DOM"]},
        {"commercial_segments": ["AGREGADORA"], "tariff_keys": ["MISSING"]},
        {"commercial_segments": ["NOT_A_SEGMENT"]},
        {"commercial_segments": []},
        {"tariff_keys": ["DOM"]},
    ]:
        with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
            service._build_campaign_v2_audience_plan(**base, audience_families=None, **extra)
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError):
        service._build_campaign_v2_audience_plan(**base, audience_families=["DOMICILIADO"], commercial_segments=["AGREGADORA"])
    options = service.commercial_tariff_options(session=object())
    assert {"tariff_key": "GYMPASS", "segment": "AGREGADORA"} in options
    assert not any(row["tariff_key"] == "INSCRIPCIÓN $250" for row in options)


def test_segment_filters_rejected_for_funnel():
    with pytest.raises(service.MarketingCampaignV2AudienceValidationError, match="no aplican"):
        service._build_campaign_v2_audience_plan(
            source="FUNNEL_PORTFOLIO", audience_families=None, allowed_sucursal_keys=None,
            expiration_date_from=None, expiration_date_to=None,
            commercial_segments=["AGREGADORA"], session=object(),
        )
