"""La cuenta de recepción solo entra al chat y su sesión dura más."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from flask_jwt_extended import create_access_token

from app import create_app
from app.config import Config
from app.extensions import db
from app.models.auth_refresh_session import AuthRefreshSessionORM
from app.models.user_model import UserORM
from app.routes import usuarios_routes
from app.services import auth_refresh_service as sessions
from app.services.closed_profile_guard import AUTH_OPERATIONS

ORIGIN = "https://suite.test"


def _user(role):
    return SimpleNamespace(
        id=17, username="recepcion", rol=role, sucursal_id=1, sucursales_ids=[], department_id=2,
        password="", verify_password=lambda value: value == "clave-de-prueba",
    )


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(Config, "SQLALCHEMY_DATABASE_URI", "sqlite://")
    monkeypatch.setattr(Config, "AUTH_REFRESH_ENABLED", True)
    app = create_app()
    app.config.update(
        TESTING=True, JWT_SECRET_KEY="solo-para-pruebas-" * 3, CORS_ORIGINS=[ORIGIN],
    )
    with app.app_context():
        AuthRefreshSessionORM.__table__.create(db.engine)
        yield app
        db.session.remove()


@pytest.fixture
def become(monkeypatch):
    def _become(role):
        user = _user(role)
        monkeypatch.setattr(UserORM, "get_by_id", classmethod(lambda cls, _id: user))
        monkeypatch.setattr(UserORM, "get_by_username", classmethod(lambda cls, _name: user))
        return user
    return _become


def _login(client):
    response = client.post(
        "/api/auth/login", base_url=ORIGIN, headers={"Origin": ORIGIN},
        json={"username": "recepcion", "password": "clave-de-prueba"},
    )
    assert response.status_code == 200
    return response


def _hours(row):
    return [round((until - row.created_at) / timedelta(hours=1), 2)
            for until in (row.idle_expires_at, row.absolute_expires_at)]


def test_every_operation_outside_the_chat_is_denied(app, become):
    become("RECEPCION_CHAT")
    # Un token viejo con otro rol no abre nada: manda el rol guardado.
    token = create_access_token(identity="17", additional_claims={"rol": "ADMINISTRADOR"})
    client, checked = app.test_client(), 0
    for rule in app.url_map.iter_rules():
        if rule.endpoint.startswith("support_chat."):
            continue
        values = {name: 1 if type(converter).__name__ == "IntegerConverter" else "x"
                  for name, converter in rule._converters.items()}
        for method in rule.methods - {"OPTIONS"}:
            if (method, rule.endpoint) in AUTH_OPERATIONS:
                continue
            response = client.open(
                rule.build(values)[1], method=method, headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 403, (method, rule.rule)
            checked += 1
    assert checked > 100
    # Sin sucursales con chat responde el propio chat, no el candado.
    response = client.get("/api/support-chat/access", headers={"Authorization": f"Bearer {token}"})
    assert (response.status_code, response.json) == (200, {"allowed": False})


@pytest.mark.parametrize("role, hours", [
    ("RECEPCION_CHAT", [168, 168]), ("RECEPCIONISTA", [0.75, 12]), ("GERENTE", [0.75, 12]),
])
def test_only_chat_reception_gets_the_long_session(app, become, role, hours):
    become(role)
    client = app.test_client()
    cookie = _login(client).headers["Set-Cookie"]
    assert f"Max-Age={hours[1] * 3600}" in cookie
    assert _hours(AuthRefreshSessionORM.query.one()) == hours


def test_reception_session_survives_a_night_but_not_a_week(app, become, monkeypatch):
    become("RECEPCION_CHAT")
    client = app.test_client()
    _login(client)
    start = sessions.utc_now()
    refresh = lambda: client.post(  # noqa: E731
        "/api/auth/refresh", base_url=ORIGIN, headers={"Origin": ORIGIN},
    ).status_code
    monkeypatch.setattr(sessions, "utc_now", lambda: start + timedelta(hours=12))
    assert refresh() == 200
    monkeypatch.setattr(sessions, "utc_now", lambda: start + timedelta(days=6, hours=23))
    assert refresh() == 200
    monkeypatch.setattr(sessions, "utc_now", lambda: start + timedelta(days=7, minutes=1))
    assert refresh() == 401


@pytest.mark.parametrize("role, closed", [("RECEPCION_CHAT", True), ("GERENTE", False)])
def test_new_password_closes_open_reception_sessions(app, become, monkeypatch, role, closed):
    user = become(role)
    client = app.test_client()
    _login(client)
    monkeypatch.setattr(usuarios_routes, "_require_admin", lambda: None)
    monkeypatch.setattr(usuarios_routes, "_require_admicorp", lambda: None)
    user_id, user.rol = user.id, role
    with app.test_request_context(json={"password": "otra-clave"}):
        response, status = usuarios_routes.editar_usuario.__wrapped__(user_id)
    assert status == 200
    assert (AuthRefreshSessionORM.query.one().revoked_at is not None) is closed
