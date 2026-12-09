"""HTTP authorization parity for KPI Desempeño and Track Diario."""
import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from app.routes import track_routes as track
from app.routes import track_kpi_desempeno_routes as kpi


@pytest.mark.parametrize("role,override,expected", [
    ("ADMIN", None, 200),
    ("ADMINISTRADOR", None, 200),
    ("SUPER_ADMIN", None, 200),
    ("LECTOR_GLOBAL", None, 200),
    ("GERENTE", None, 200),
    ("GERENTE_REGIONAL", None, 200),
    ("SISTEMAS", None, 200),
    ("GERENCIA DEPORTIVA", None, 200),
    ("MARKETING", None, 200),
    ("TIENDA", None, 200),
    ("COMPRAS", None, 403),
    ("RECEPCIONISTA", None, 403),
    ("", None, 403),
    ("GERENTE", False, 403),
    ("RECEPCIONISTA", True, 200),
])
def test_kpi_uses_track_read_permissions(monkeypatch, role, override, expected):
    app = Flask(__name__)
    app.config.update(TESTING=True, JWT_SECRET_KEY="synthetic-kpi-access-tests-only")
    JWTManager(app)
    app.register_blueprint(kpi.track_kpi_desempeno_bp, url_prefix="/api/track/kpi-desempeno")
    with app.app_context():
        token = create_access_token(identity="47")

    monkeypatch.setattr(track, "_get_current_role", lambda: role)
    monkeypatch.setattr(track, "_track_read_user_override", lambda: override)

    def build_section(**kwargs):
        assert expected == 200, "Unauthorized request must not query KPI data"
        return {"key": "synthetic"}

    for name in (
        "build_weekly_branch_series_section",
        "build_historical_branch_series_section",
        "build_monthly_branch_year_overlay_section",
        "build_weekly_closing_section",
        "build_monthly_closing_section",
        "build_historical_closing_section",
    ):
        monkeypatch.setattr(kpi, name, build_section)

    client = app.test_client()
    response = client.get(
        "/api/track/kpi-desempeno/monthly-report?target_month=2026-11",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == expected
    if expected == 200:
        assert response.json["metadata"]["permissions_mode"] == "track_read"
        assert len(response.json["sections"]) == 6
    else:
        assert response.json["status"] == "error"

    assert client.get("/api/track/kpi-desempeno/monthly-report").status_code == 401


def test_kpi_read_does_not_grant_track_admin(monkeypatch):
    monkeypatch.setattr(track, "_get_current_role", lambda: "GERENTE")
    monkeypatch.setattr(track, "_track_read_user_override", lambda: True)
    assert kpi._require_track_read_role() is None
    with pytest.raises(PermissionError):
        track._require_track_admin_role()

@pytest.mark.parametrize("flag,allowed", [(False, True), (True, True), (True, False)])
def test_preload_obeys_flag_guard_and_authorized_scope(monkeypatch, flag, allowed):
    from app.warehouse.services import track_equivalent_config_service as config
    from app.warehouse.services import track_equivalent_access_service as access
    from app.warehouse.services import track_equivalent_history_service as history

    app = Flask(__name__)
    app.config.update(TESTING=True, JWT_SECRET_KEY="synthetic-preload-tests-only")
    JWTManager(app)
    app.register_blueprint(kpi.track_kpi_desempeno_bp, url_prefix="/api/track/kpi-desempeno")
    with app.app_context():
        token = create_access_token(identity="47")
    monkeypatch.setattr(config, "enabled", lambda: flag)
    def guard():
        if not allowed:
            raise PermissionError("Denied")
    monkeypatch.setattr(kpi, "_require_track_read_role", guard)
    scope = [object()]
    monkeypatch.setattr(access, "current_track_user", lambda: object())
    monkeypatch.setattr(access, "authorized_catalog", lambda user: scope)
    for name in ("build_weekly_branch_series_section", "build_historical_branch_series_section",
                 "build_weekly_closing_section", "build_monthly_closing_section", "build_historical_closing_section"):
        monkeypatch.setattr(kpi, name, lambda **kw: {"key": "synthetic"})
    def ultra(**kwargs):
        assert allowed
        if flag:
            assert kwargs["authorized_branches"] is scope
        return {"key": "monthly_branch_year_overlay", "metric": "ultra"}
    monkeypatch.setattr(kpi, "build_monthly_branch_year_overlay_section", ultra)
    def bundle(**kw):
        assert flag and allowed and kw["branches"] is scope
        return {m: {"key": "monthly_branch_year_overlay", "metric": m}
                for m in ("ultra", "agregadoras", "totales")}
    monkeypatch.setattr(history, "build_equivalent_overlay_bundle", bundle)
    r = app.test_client().get("/api/track/kpi-desempeno/monthly-report?target_month=2026-11&preload_socios=true",
                              headers={"Authorization": f"Bearer {token}"})
    if not allowed:
        assert r.status_code == 403
    else:
        assert r.status_code == 200
        assert ("monthly_branch_year_overlays" in r.json) == flag
        if flag:
            assert r.json["sections"][2] == r.json["monthly_branch_year_overlays"]["totales"]
            assert set(r.json["monthly_branch_year_overlays"]) == {"ultra", "agregadoras", "totales"}
