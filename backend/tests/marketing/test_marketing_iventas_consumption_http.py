from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from app.routes import marketing_campaign_v2_routes as routes
from app.services import marketing_iventas_consumption_query as cohort
from app.services import marketing_iventas_consumption_snapshot as snapshots
from app.services import marketing_iventas_inventory_snapshot as inventories

URL = "/api/marketing/iventas-consumption"
PERIOD = "?from=2026-11-01&to=2026-11-30"

def client():
    app = Flask(__name__)
    app.config.update(TESTING=True, JWT_SECRET_KEY="synthetic-consumption-tests-only")
    JWTManager(app)
    app.register_blueprint(routes.marketing_campaign_v2_bp, url_prefix="/api/marketing")
    with app.app_context():
        token = create_access_token(identity="47")
    return app.test_client(), {"Authorization": "Bearer " + token}

def test_requires_jwt():
    api, _ = client()
    assert api.get(URL + PERIOD).status_code == 401

def test_denies_non_global_and_non_admicorp_before_reads():
    api, headers = client()
    for username, is_global, can_manage in [
        ("ADMICORP", False, True), ("MARKETING", True, True), ("ADMICORP", True, False)
    ]:
        access = NS(is_global=is_global, can_manage_campaigns=can_manage)
        with patch.object(routes, "_resolve_request_access", return_value=(NS(username=username), access)), \
             patch.object(snapshots, "read_latest_observation") as provider, \
             patch.object(cohort, "read_dispatch_cohort") as suite, \
             patch.object(snapshots, "read_dashboard_history") as history:
            assert api.get(URL + PERIOD + "&history=1", headers=headers).status_code == 403
            provider.assert_not_called()
            suite.assert_not_called()
            history.assert_not_called()

def test_rejects_invalid_or_repeated_dates_before_reads():
    api, headers = client()
    access = NS(is_global=True, can_manage_campaigns=True)
    for query in ["", "?from=2026-11-01&to=2026-12-02", PERIOD + "&from=2026-11-02",
                  PERIOD + "&branch=all", PERIOD + "&history=0", PERIOD + "&history=1&history=1", "?from=2026-11-31&to=2026-11-30"]:
        with patch.object(routes, "_resolve_request_access", return_value=(NS(username="ADMICORP"), access)), \
             patch.object(snapshots, "read_latest_observation") as provider, \
             patch.object(cohort, "read_dispatch_cohort") as suite, \
             patch.object(snapshots, "read_dashboard_history") as history:
            assert api.get(URL + query, headers=headers).status_code == 400
            provider.assert_not_called()
            suite.assert_not_called()
            history.assert_not_called()

def test_missing_provider_snapshot_is_null_not_zero():
    api, headers = client()
    access = NS(is_global=True, can_manage_campaigns=True)
    row = {"totals": {"received": 7}, "stats_as_of": None, "dimensions": {}}
    with patch.object(routes, "_resolve_request_access", return_value=(NS(username="ADMICORP"), access)), \
         patch.object(routes.db, "session", MagicMock()), \
         patch.object(snapshots, "read_latest_observation", return_value=None), \
         patch.object(inventories, "read_latest_inventory", return_value=None), \
         patch.object(cohort, "read_dispatch_cohort", return_value=row):
        result = api.get(URL + PERIOD, headers=headers)
    assert result.status_code == 200
    assert result.json["provider"] is None
    assert result.json["comparison"] is None
    assert result.json["suite"]["totals"]["received"] == 7

def test_provider_failure_returns_error_not_zero():
    api, headers = client()
    access = NS(is_global=True, can_manage_campaigns=True)
    with patch.object(routes, "_resolve_request_access", return_value=(NS(username="ADMICORP"), access)), \
         patch.object(routes.db, "session", MagicMock()), \
         patch.object(snapshots, "read_latest_observation", side_effect=ValueError("bad payload")):
        assert api.get(URL + PERIOD, headers=headers).status_code == 500



def test_history_opt_in_and_gated():
    api, headers = client()
    access = NS(is_global=True, can_manage_campaigns=True)
    row = {"totals": {"received": 7}, "stats_as_of": None, "dimensions": {}}
    with patch.object(routes, "_resolve_request_access", return_value=(NS(username="ADMICORP"), access)), \
         patch.object(routes.db, "session", MagicMock()), \
         patch.object(snapshots, "read_latest_observation", return_value=None), \
         patch.object(inventories, "read_latest_inventory", return_value=None), \
         patch.object(cohort, "read_dispatch_cohort", return_value=row), \
         patch.object(snapshots, "read_dashboard_history", return_value={"monthly": []}) as history, \
         patch("app.services.marketing_iventas_fx_service.attach_dashboard_fix") as fx:
        assert "history" not in api.get(URL + PERIOD, headers=headers).json
        history.assert_not_called()
        result = api.get(URL + PERIOD + "&history=1", headers=headers)
        assert result.status_code == 200
        assert result.json["history"] == {"monthly": []}
        history.assert_called_once()
        fx.assert_called_once()
