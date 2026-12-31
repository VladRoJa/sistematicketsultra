from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

import app.services.marketing_iventas_branch_sync_service as branch_sync
from app.integrations.iventas import (
    IventasClient,
    IventasPage,
    IventasRawPageResponse,
)
from app.integrations.iventas.client import IventasPayloadError
from app.models import MarketingIventasRawPageORM
from app.services.marketing_iventas_persistence_service import (
    apply_iventas_raw_page_parse_metadata,
)
from app.services.marketing_iventas_service import normalize_iventas_contact
from app.services.marketing_iventas_structured_persistence_service import (
    _build_contact_row,
)


def _contact(**overrides):
    contact = {
        "id": "contact-1",
        "phone": "6861234567",
        "createdAt": "2026-07-30T23:36:52.189Z",
        "firstMessageAt": "2026-07-30T23:36:53Z",
        "isFromAds": False,
        "tags": [],
    }
    contact.update(overrides)
    return contact


def _normalize(contact):
    return normalize_iventas_contact(
        contact=contact, branch_code="papalote", sucursal_id=13
    )


def _page(*, view, contacts=()):
    return IventasPage(
        request_cursor=None,
        http_status=200,
        raw_payload="{}",
        payload={},
        contacts=list(contacts),
        has_more=False,
        next_cursor=None,
        provider_branch_code="papalote",
        provider_branch_label="Papalote",
        provider_view=view,
    )


def _parse(payload):
    client = IventasClient(token="test-token", session=object())
    return client.parse_page(
        IventasRawPageResponse(
            request_cursor=None,
            http_status=200,
            raw_payload="{}",
            _response=SimpleNamespace(json=lambda: payload),
        )
    )


def _payload(**root):
    return {"contacts": [], "pagination": {"hasMore": False}, **root}


def test_lead_at_is_persisted_in_tijuana_date_independent_of_created_at():
    # 05:33Z del día 13 todavía es 12 de diciembre en Tijuana.
    row = _build_contact_row(
        sync_run_id=7,
        normalized=_normalize(_contact(leadAt="2026-12-13T05:33:25.745Z")),
    )

    assert row.lead_at_utc == datetime(
        2026, 12, 13, 5, 33, 25, 745000, tzinfo=timezone.utc
    )
    assert row.lead_at_local == datetime(2026, 12, 12, 21, 33, 25, 745000)
    assert row.lead_date_local == date(2026, 12, 12)
    assert row.created_date_local == date(2026, 7, 30)
    assert row.first_message_date_local == date(2026, 7, 30)


def test_missing_lead_at_is_not_derived_from_other_dates():
    normalized = _normalize(_contact())

    assert normalized.lead_at_utc is None
    assert normalized.lead_at_local is None
    assert normalized.lead_date_local is None


def test_lead_at_participates_in_row_hash():
    first = _normalize(_contact(leadAt="2026-12-05T17:20:12Z"))
    second = _normalize(_contact(leadAt="2026-12-06T17:20:12Z"))

    assert first.row_hash != second.row_hash


@pytest.mark.parametrize("view", ["leads", "all"])
def test_client_exposes_view(view):
    assert _parse(_payload(view=view)).provider_view == view


def test_client_accepts_payload_without_view():
    assert _parse(_payload()).provider_view is None


def test_client_rejects_unknown_view():
    with pytest.raises(IventasPayloadError, match="view"):
        _parse(_payload(view="otra"))


def test_view_is_saved_with_raw_page_metadata():
    row = MarketingIventasRawPageORM(
        request_cursor=None, http_status=200, payload_json="{}"
    )
    session = SimpleNamespace(get=lambda *_: row, commit=lambda: None)

    apply_iventas_raw_page_parse_metadata(
        raw_page_id=11, page=_page(view="leads"), session=session
    )

    assert row.provider_view == "leads"


def _sync(monkeypatch, page):
    persisted = []

    def persist(**kwargs):
        persisted.extend(kwargs["contacts"])
        return SimpleNamespace(
            contacts_created=len(persisted), contacts_existing=0, tags_created=0
        )

    monkeypatch.setattr(
        branch_sync,
        "resolve_iventas_branch",
        lambda _: SimpleNamespace(
            branch_code="papalote", sucursal_canon="PAPALOTE_TJ", sucursal_id=13
        ),
    )
    monkeypatch.setattr(
        branch_sync,
        "persist_iventas_raw_page_pre_parse",
        lambda **_: SimpleNamespace(
            id=100, received_at=datetime(2026, 12, 30, tzinfo=timezone.utc)
        ),
    )
    monkeypatch.setattr(
        branch_sync, "apply_iventas_raw_page_parse_metadata", lambda **_: None
    )
    monkeypatch.setattr(branch_sync, "persist_iventas_normalized_page", persist)

    query = SimpleNamespace(
        filter_by=lambda **_: SimpleNamespace(first=lambda: None)
    )
    branch_sync.sync_iventas_branch_pages(
        sync_run_id=7,
        branch_code="papalote",
        from_utc="2026-12-01T08:00:00.000Z",
        to_utc="2026-12-31T07:59:59.999Z",
        client=SimpleNamespace(
            request_page_raw=lambda **_: object(), parse_page=lambda _: page
        ),
        session=SimpleNamespace(
            get=lambda *_: SimpleNamespace(status="RUNNING"),
            query=lambda _: query,
        ),
    )
    return persisted


def test_leads_view_persists_non_ad_leads(monkeypatch):
    contact = _contact(leadAt="2026-12-05T17:20:12Z")

    persisted = _sync(monkeypatch, _page(view="leads", contacts=[contact]))

    assert [item.is_from_ads for item in persisted] == [False]


def test_leads_view_without_lead_at_fails(monkeypatch):
    with pytest.raises(
        branch_sync.MarketingIventasBranchSyncError, match="sin leadAt"
    ):
        _sync(monkeypatch, _page(view="leads", contacts=[_contact()]))


def test_all_view_does_not_require_lead_at(monkeypatch):
    persisted = _sync(monkeypatch, _page(view="all", contacts=[_contact()]))

    assert len(persisted) == 1
