from types import SimpleNamespace

from app.services import marketing_churn_template_plan as service


def test_template_catalog_precheck_requires_explicit_channel_and_exact_variables(monkeypatch):
    branch = SimpleNamespace(sucursal_id=1, sucursal_canon="A")
    binding = SimpleNamespace(provider_channel_id="sender")
    monkeypatch.setattr(service, "CampaignV2DispatchBranchResolver",
                        lambda **kw: SimpleNamespace(resolve=lambda key: branch if key == "A" else None))
    monkeypatch.setattr(service, "resolve_dispatch_channel_binding", lambda **kw: binding)
    monkeypatch.setattr(service, "resolve_configured_outbound_binding", lambda **kw: (binding, None))
    rows = {
        1: SimpleNamespace(upload_fingerprint=service.EXPECTED_FINGERPRINTS["A1"], compatible_channel_ids_json=["sender"],
                           variables_json={"1":"first_name","2":"member_id"}),
        2: SimpleNamespace(upload_fingerprint="f", compatible_channel_ids_json=[],
                           variables_json={"1":"member_id"}),
        3: SimpleNamespace(upload_fingerprint="f", compatible_channel_ids_json=["sender"],
                           variables_json={"1":"member_id"}),
        4: SimpleNamespace(upload_fingerprint="wrong-content", compatible_channel_ids_json=["sender"],
                           variables_json={"1":"member_id"}),
    }
    monkeypatch.setattr(service, "resolve_dispatch_template", lambda **kw: rows[kw["template_id"]])
    result = service.inspect_template_cohorts(
        cohorts={"A":{"A1":10,"A2":5,"A3":2,"B1":3,"B2":4},"B":{"A1":2}},
        template_ids={"A1":1,"A2":2,"A3":4,"B1":3}, session=object(),
    )
    assert [r["status"] for r in result] == [
        "CATALOG_MATCH_PRECHECK_ONLY", "TEMPLATE_APPROVAL_UNVERIFIED",
        "TEMPLATE_CONTENT_MISMATCH", "TEMPLATE_VARIABLES_MISMATCH", "TEMPLATE_NOT_CONFIGURED", "BRANCH_UNRESOLVED",
    ]
    assert not any(r["send_authorized"] for r in result)

def test_contract_templates_match_exact_upload_fingerprints():
    from pathlib import Path
    from hashlib import sha256
    import json
    from app.services.marketing_campaign_v2_template_upload_service import validate_template

    doc = Path(__file__).resolve().parents[3] / "docs/operaciones/RECUPERACION_CHURN_PLANTILLAS_V1.json"
    templates = json.loads(doc.read_text(encoding="utf-8"))["templates"]
    actual = {}
    for item in templates:
        template = validate_template(item["payload"])
        catalog = template["catalog"]
        material = {key: template[key] for key in ("name", "message", "category", "fields", "buttons")}
        material.update(variables=catalog["variables"], file_url=catalog["file_url"], image_sha256=None)
        actual[item["key"]] = sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    assert actual == service.EXPECTED_FINGERPRINTS
