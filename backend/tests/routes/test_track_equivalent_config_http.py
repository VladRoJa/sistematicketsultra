"""HTTP JWT + live DB identity, transactional preview/confirm, isolated QA."""
from pathlib import Path
import importlib.util
from types import SimpleNamespace
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
import pytest
import sqlalchemy as sa

from app.extensions import db
from app.models import catalogos  # Register ticket relationship targets in isolated QA
from app.routes.track_equivalent_config_routes import track_equivalent_config_bp
from app.routes import track_routes
from app.warehouse.services import track_equivalent_history_service as history
from app.warehouse.services import track_equivalent_config_service as service

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("eq_http_migration", ROOT / "migrations/versions/eqhist120926_track_equivalent_config.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


@pytest.fixture
def setup(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY="synthetic-http-equivalent-preview",
                      JWT_SECRET_KEY="synthetic-http-equivalent-jwt",
                      SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
                      TRACK_EQUIVALENT_HISTORY_ENABLED=True,
                      PERMISSIONS_TRACK_READ_GRANTS_ENABLED=False)
    db.init_app(app)
    JWTManager(app)
    app.register_blueprint(track_equivalent_config_bp, url_prefix="/eq")
    # Real persisted user identity. Only the synthetic source bundle and
    # branch roster are isolated here; authorization and mutations are real.
    with app.app_context():
        with db.engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT NOT NULL, password TEXT NOT NULL, rol TEXT NOT NULL, sucursal_id INTEGER NOT NULL, department_id INTEGER NOT NULL, email TEXT)")
            conn.exec_driver_sql("INSERT INTO users VALUES (1,'ADMICORP','qa','ADMINISTRADOR',1,1,NULL),(2,'OTHER_ADMIN','qa','ADMINISTRADOR',1,1,NULL),(3,'READER','qa','LECTOR_GLOBAL',1,1,NULL)")
            conn.exec_driver_sql("CREATE TABLE track_branch_catalog(sucursal_canon TEXT PRIMARY KEY)")
            conn.exec_driver_sql("INSERT INTO track_branch_catalog VALUES ('SANTA_FE')")
            with patch.object(migration, "op", Operations(MigrationContext.configure(conn))):
                migration.upgrade()
        tokens = {i: {"Authorization": "Bearer " + create_access_token(identity=str(i), additional_claims={"rol": "ADMINISTRADOR", "username": "ADMICORP"})} for i in (1,2,3,99)}
    from app.routes import track_equivalent_config_routes as routes
    monkeypatch.setattr(routes, "authorized_catalog", lambda user: [SimpleNamespace(sucursal_canon="SANTA_FE",track_label="Santa Fe")])
    monkeypatch.setattr(history, "preview_impact", lambda before, after, scope: {"scope": sorted(scope), "version": after["version"]})
    yield app, app.test_client(), tokens
    with app.app_context():
        db.session.remove()


def test_real_http_identity_and_flag(setup):
    app, client, tokens = setup
    assert client.get("/eq/config").status_code == 401
    for i in (2,3):
        assert client.get("/eq/capabilities",headers=tokens[i]).json == {"enabled":True,"can_configure":False}
        for path, method in (("config","GET"),("audit","GET"),("preview","POST"),("confirm","POST")):
            assert client.open("/eq/"+path, method=method, headers=tokens[i], json={}).status_code == 403
    assert client.get("/eq/capabilities",headers=tokens[99]).status_code == 403
    assert client.get("/eq/capabilities",headers=tokens[1]).json["can_configure"] is True
    assert client.get("/eq/config",headers=tokens[1]).status_code == 200
    app.config["TRACK_EQUIVALENT_HISTORY_ENABLED"] = False
    assert client.get("/eq/capabilities",headers=tokens[1]).json["can_configure"] is False
    assert client.get("/eq/config",headers=tokens[1]).status_code == 404


def test_preview_confirm_audit_and_stale_version(setup):
    app, client, tokens = setup
    headers = tokens[1]
    original = client.get("/eq/config",headers=headers).json
    body = dict(operation="factor", category_id=2, divisor="12.5000", effective_from="2026-04-01", reason="QA")
    a = client.post("/eq/preview",json=body,headers=headers)
    b = client.post("/eq/preview",json=dict(body,divisor="11"),headers=headers)
    assert a.status_code == b.status_code == 200
    assert client.get("/eq/config",headers=headers).json == original
    assert client.post("/eq/confirm",json={"token":a.json["token"],"confirmed":False},headers=headers).status_code == 400
    assert client.post("/eq/confirm",json={"token":a.json["token"],"confirmed":True},headers=headers).status_code == 200
    assert client.post("/eq/confirm",json={"token":b.json["token"],"confirmed":True},headers=headers).status_code == 409
    result = client.get("/eq/config",headers=headers).json
    assert result["version"] == original["version"] + 1
    assert result["factors"][-1]["divisor"] == "12.5000"
    audit = client.get("/eq/audit",headers=headers).json["items"]
    assert audit[0]["actor_id"] == 1
    assert audit[0]["before"]["version"] == original["version"]
    assert audit[0]["after"]["version"] == result["version"]
    assert len(audit) == 2
