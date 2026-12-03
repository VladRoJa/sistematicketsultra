from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from flask import Blueprint, Flask
from sqlalchemy import Integer, String, column

from app.models import permiso_model
from app.maintenance_planner import service as planner
from app.routes.pm_routes import _verificar_permiso_sucursal
from app.utils import pm_permissions
from app.utils import ticket_filters
from app.utils import maintenance_ticket_update_guard as ticket_guard
from app.utils.maintenance_ticket_update_guard import (
    generic_pm_update_is_forbidden,
)


def _compras(*, user_id=901, branches=(3, 5)):
    return SimpleNamespace(
        id=user_id,
        username="compras_baja_test",
        rol="COMPRAS",
        department_id=6,
        sucursal_id=100,
        sucursales_ids=list(branches),
    )


def _mock_grant(monkeypatch, *, allowed):
    query = MagicMock()
    query.filter_by.return_value.first.return_value = object() if allowed else None
    monkeypatch.setattr(permiso_model, "Permiso", SimpleNamespace(query=query))
    return query


def _mock_tickets_query(monkeypatch):
    query = MagicMock()
    fake_ticket = SimpleNamespace(
        query=query,
        departamento_id=column("departamento_id", Integer),
        sucursal_id_destino=column("sucursal_id_destino", Integer),
        sucursal_id=column("sucursal_id", Integer),
        username=column("username", String),
    )
    monkeypatch.setattr(ticket_filters, "Ticket", fake_ticket)
    return query


def test_compras_requires_individual_read_grant(monkeypatch):
    user = _compras()
    query = _mock_grant(monkeypatch, allowed=False)

    assert pm_permissions.can_pm_view(user) is False
    assert pm_permissions.can_pm_execute(user) is False
    query.filter_by.assert_called_once_with(
        user_id=901,
        departamento_id=1,
        es_admin=False,
    )


def test_granted_compras_is_read_only(monkeypatch):
    user = _compras()
    _mock_grant(monkeypatch, allowed=True)

    assert pm_permissions.can_pm_view(user) is True
    assert pm_permissions.can_pm_execute(user) is False
    assert pm_permissions.can_pm_validate(user) is False
    assert pm_permissions.can_pm_configure(user) is False
    assert generic_pm_update_is_forbidden(
        user,
        SimpleNamespace(departamento_id=1),
    ) is True


def test_compras_with_grant_sees_only_assigned_maintenance_branches(monkeypatch):
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    result = MagicMock()
    query.filter.return_value = result

    filtered = ticket_filters.filtrar_tickets_por_usuario(_compras())
    compiled = str(
        query.filter.call_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )

    assert filtered is result
    assert "departamento_id = 1" in compiled
    assert "IN (3, 5)" in compiled
    assert "departamento_id = 6" in compiled
    # No allow-all para Compras; Mantenimiento exige region asignada.
    assert "AND" in compiled and "OR" in compiled


def test_compras_without_branches_gets_no_maintenance_scope(monkeypatch):
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)

    ticket_filters.filtrar_tickets_por_usuario(_compras(branches=()))
    compiled = str(
        query.filter.call_args.args[0].compile(
            compile_kwargs={"literal_binds": True}
        )
    )

    assert "departamento_id = 1" not in compiled
    assert "departamento_id = 6" in compiled


def test_compras_pm_branch_scope_ignores_corporate_primary():
    user = _compras()
    assert _verificar_permiso_sucursal(user, 3) is None
    assert _verificar_permiso_sucursal(user, 5) is None
    assert _verificar_permiso_sucursal(user, 99)[1] == 403
    assert _verificar_permiso_sucursal(user, 100)[1] == 403


def test_compras_planner_uses_strict_branches():
    user = _compras()
    query = MagicMock()
    result = planner._apply_planner_role_scope(query, user)

    assert result is query.filter.return_value
    assert planner._branch_catalog_ids(user, query) == [3, 5]

    no_branches = _compras(branches=())
    empty_query = MagicMock()
    planner._apply_planner_role_scope(empty_query, no_branches)
    empty_query.filter.assert_called_once_with(False)


def test_compras_cannot_close_maintenance_ticket_via_legacy_endpoint(monkeypatch):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    @tickets.route("/cierre/solicitar/<int:ticket_id>", methods=["POST"])
    def cierre_solicitar(ticket_id):
        return "unexpected write", 200

    app.register_blueprint(tickets)

    actor = _compras()
    maintenance_ticket = SimpleNamespace(departamento_id=1)
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: actor.id)
    monkeypatch.setattr(ticket_guard, "has_maintenance_coordination_permission", lambda _actor: False)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _id: actor)
    monkeypatch.setattr(
        ticket_guard,
        "Ticket",
        SimpleNamespace(query=SimpleNamespace(get=lambda _id: maintenance_ticket)),
    )
    ticket_guard.register_maintenance_ticket_update_guard(app)

    response = app.test_client().post("/cierre/solicitar/99")

    assert response.status_code == 403
    assert "Compras tiene acceso de consulta" in response.get_json()["mensaje"]



@pytest.mark.parametrize(
    "endpoint,route",
    [
        ("cierre_aceptar_creador", "/cierre/aceptar-creador/99"),
        ("notify_ticket", "/notify/99"),
    ],
)
def test_compras_coordinator_does_not_gain_other_maintenance_writes(
    monkeypatch, endpoint, route
):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    tickets.add_url_rule(
        route.replace("99", "<int:ticket_id>"),
        endpoint=endpoint,
        view_func=lambda ticket_id: ("unexpected write", 200),
        methods=["POST"],
    )
    app.register_blueprint(tickets)

    actor = _compras(branches=(8,))
    maintenance_ticket = SimpleNamespace(departamento_id=1, sucursal_id_destino=8)
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: actor.id)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _id: actor)
    monkeypatch.setattr(
        ticket_guard,
        "Ticket",
        SimpleNamespace(query=SimpleNamespace(get=lambda _id: maintenance_ticket)),
    )
    monkeypatch.setattr(
        ticket_guard, "has_maintenance_coordination_permission", lambda _actor: True
    )
    ticket_guard.register_maintenance_ticket_update_guard(app)

    response = app.test_client().post(route)
    assert response.status_code == 403
    assert "Compras tiene acceso de consulta" in response.get_json()["mensaje"]


def test_compras_con_grant_coordinacion_pasa_al_endpoint_de_revision(monkeypatch):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    @tickets.route("/cierre/solicitar/<int:ticket_id>", methods=["POST"])
    def cierre_solicitar(ticket_id):
        return "revision autorizada por ruta", 200

    app.register_blueprint(tickets)

    actor = _compras(branches=(8,))
    maintenance_ticket = SimpleNamespace(departamento_id=1, sucursal_id_destino=8)
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: actor.id)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _id: actor)
    monkeypatch.setattr(
        ticket_guard,
        "Ticket",
        SimpleNamespace(query=SimpleNamespace(get=lambda _id: maintenance_ticket)),
    )
    monkeypatch.setattr(
        ticket_guard, "has_maintenance_coordination_permission", lambda _actor: True
    )
    ticket_guard.register_maintenance_ticket_update_guard(app)

    response = app.test_client().post("/cierre/solicitar/99")
    assert response.status_code == 200

def test_compras_guard_does_not_block_other_department_ticket(monkeypatch):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    @tickets.route("/cierre/solicitar/<int:ticket_id>", methods=["POST"])
    def cierre_solicitar(ticket_id):
        return "allowed by legacy route", 200

    app.register_blueprint(tickets)

    actor = _compras()
    other_ticket = SimpleNamespace(departamento_id=6)
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: actor.id)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _id: actor)
    monkeypatch.setattr(
        ticket_guard,
        "Ticket",
        SimpleNamespace(query=SimpleNamespace(get=lambda _id: other_ticket)),
    )
    ticket_guard.register_maintenance_ticket_update_guard(app)

    assert app.test_client().post("/cierre/solicitar/99").status_code == 200


def _maintenance_coordinator(*, branches=(8, 9)):
    return SimpleNamespace(
        id=91,
        username="MANT_YULIANA",
        rol="COORDINADOR_MANTENIMIENTO",
        department_id=1,
        sucursal_id=100,
        sucursales_ids=list(branches),
    )


def test_maintenance_coordinator_requires_individual_read_grant(monkeypatch):
    user = _maintenance_coordinator()
    _mock_grant(monkeypatch, allowed=False)
    assert pm_permissions.can_pm_view(user) is False
    _mock_grant(monkeypatch, allowed=True)
    assert pm_permissions.can_pm_view(user) is True
    assert pm_permissions.can_pm_execute(user) is False
    assert pm_permissions.can_pm_validate(user) is False
    assert pm_permissions.can_pm_configure(user) is False
    assert generic_pm_update_is_forbidden(
        user, SimpleNamespace(departamento_id=1)
    ) is True


def test_maintenance_coordinator_reads_assigned_maintenance_and_own_requests(monkeypatch):
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    query.filter.return_value = MagicMock()

    ticket_filters.filtrar_tickets_por_usuario(_maintenance_coordinator())
    sql = str(query.filter.call_args.args[0].compile(
        compile_kwargs={"literal_binds": True}
    ))
    assert "departamento_id = 1" in sql
    assert "IN (8, 9)" in sql
    assert "departamento_id = 6" not in sql
    # Solo solicitudes de la identidad actual, no del departamento Compras.
    assert "departamento_id != 1" in sql
    assert "mant_yuliana" in sql.lower()
    assert "compras_yuliana" not in sql.lower()


def test_maintenance_coordinator_does_not_inherit_corporate_branch():
    user = _maintenance_coordinator()
    assert _verificar_permiso_sucursal(user, 8) is None
    assert _verificar_permiso_sucursal(user, 9) is None
    assert _verificar_permiso_sucursal(user, 100)[1] == 403
    assert _verificar_permiso_sucursal(user, 1000)[1] == 403
    assert _verificar_permiso_sucursal(user, 21)[1] == 403


def test_maintenance_coordinator_denies_manager_conformity(monkeypatch):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)
    @tickets.route("/cierre/aceptar-creador/<int:ticket_id>", methods=["POST"])
    def cierre_aceptar_creador(ticket_id):
        return "unexpected write", 200
    app.register_blueprint(tickets)

    user = _maintenance_coordinator()
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: user.id)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _id: user)
    monkeypatch.setattr(
        ticket_guard,
        "Ticket",
        SimpleNamespace(query=SimpleNamespace(get=lambda _id: SimpleNamespace(
            departamento_id=1, sucursal_id_destino=8
        ))),
    )
    monkeypatch.setattr(
        ticket_guard, "has_maintenance_coordination_permission", lambda _: True
    )
    ticket_guard.register_maintenance_ticket_update_guard(app)
    response = app.test_client().post("/cierre/aceptar-creador/99")
    assert response.status_code == 403
    assert "coordinación" in response.get_json()["mensaje"].lower()


def test_maintenance_coordinator_without_individual_grant_sees_no_tickets(monkeypatch):
    _mock_grant(monkeypatch, allowed=False)
    query = _mock_tickets_query(monkeypatch)
    result = ticket_filters.filtrar_tickets_por_usuario(_maintenance_coordinator())
    assert result is query.filter.return_value
    query.filter.assert_called_once_with(False)


def test_maintenance_coordinator_without_branches_sees_no_tickets(monkeypatch):
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    result = ticket_filters.filtrar_tickets_por_usuario(
        _maintenance_coordinator(branches=())
    )
    assert result is query.filter.return_value
    query.filter.assert_called_once_with(False)


def test_maintenance_coordinator_never_inherits_technical_branch_scope(monkeypatch):
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    actor = _maintenance_coordinator(branches=(8, 100, 1000))
    ticket_filters.filtrar_tickets_por_usuario(actor)
    sql = str(query.filter.call_args.args[0].compile(
        compile_kwargs={"literal_binds": True}
    ))
    assert "IN (8)" in sql
    assert "1000" not in sql
    assert "100)" not in sql


def test_yuliana_coordinator_uses_exact_twelve_maintenance_branches(monkeypatch):
    """El cambio de identidad conserva alcance sin heredar tickets de Compras."""
    branches = (7, 8, 9, 10, 11, 12, 13, 19, 21, 22, 23, 25)
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    actor = _maintenance_coordinator(branches=branches)

    ticket_filters.filtrar_tickets_por_usuario(actor)
    compiled = str(query.filter.call_args.args[0].compile(
        compile_kwargs={"literal_binds": True}
    ))

    assert "departamento_id = 1" in compiled
    assert f"IN ({', '.join(map(str, branches))})" in compiled
    assert "departamento_id = 6" not in compiled
    assert "departamento_id != 1" in compiled
    assert "mant_yuliana" in compiled.lower()
    assert "compras_yuliana" not in compiled.lower()


@pytest.mark.parametrize("path,payload", [
    ("/update/301", {"estado": "en progreso", "fecha_solucion": "2026-10-25T14:00:00Z"}),
    ("/update/301", {"estado": "en progreso", "historial_fechas": [
        {"fecha": "2026-10-25T14:00:00Z", "motivo": "Cambio no autorizado"}
    ]}),
    ("/compromiso/301", {"fecha_solucion": "2026-10-25T14:00:00Z"}),
])
def test_sr_cannot_change_maintenance_commitment_via_legacy_tickets(
    monkeypatch, path, payload
):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    @tickets.route("/update/<int:id>", methods=["PUT"])
    def update_ticket_status(id):
        return "unexpected technical date change", 200

    @tickets.route("/compromiso/<int:ticket_id>", methods=["PUT"])
    def set_compromiso(ticket_id):
        return "unexpected technical date change", 200

    app.register_blueprint(tickets)
    sr = SimpleNamespace(
        id=68, username="SR_MANT_TIJ", rol="SR_MANTENIMIENTO",
        department_id=1, sucursales_ids=[8],
    )
    ticket = SimpleNamespace(departamento_id=1, asignado_a="SR_MANT_TIJ")
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: sr.id)
    monkeypatch.setattr(ticket_guard, "has_assigned_only_maintenance_scope", lambda _: False)
    monkeypatch.setattr(ticket_guard, "has_maintenance_coordination_permission", lambda _: False)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _: sr)
    monkeypatch.setattr(ticket_guard, "Ticket", SimpleNamespace(
        query=SimpleNamespace(get=lambda _: ticket)
    ))
    ticket_guard.register_maintenance_ticket_update_guard(app)

    response = app.test_client().put(path, json=payload)
    assert response.status_code == 403
    assert "coordinación" in response.get_json()["mensaje"].lower()


def test_sr_may_still_submit_technical_state_update_without_commitment_change(monkeypatch):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)

    @tickets.route("/update/<int:id>", methods=["PUT"])
    def update_ticket_status(id):
        return "technical state update", 200

    app.register_blueprint(tickets)
    sr = SimpleNamespace(
        id=68, username="SR_MANT_TIJ", rol="SR_MANTENIMIENTO",
        department_id=1, sucursales_ids=[8],
    )
    ticket = SimpleNamespace(departamento_id=1, asignado_a="SR_MANT_TIJ")
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: sr.id)
    monkeypatch.setattr(ticket_guard, "has_assigned_only_maintenance_scope", lambda _: False)
    monkeypatch.setattr(ticket_guard, "has_maintenance_coordination_permission", lambda _: False)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _: sr)
    monkeypatch.setattr(ticket_guard, "Ticket", SimpleNamespace(
        query=SimpleNamespace(get=lambda _: ticket)
    ))
    ticket_guard.register_maintenance_ticket_update_guard(app)

    response = app.test_client().put(
        "/update/301", json={"estado": "en progreso"}
    )
    assert response.status_code == 200


@pytest.mark.parametrize("endpoint,method", [
    ("update_ticket_status", "PUT"),
    ("set_compromiso", "PUT"),
    ("cierre_solicitar", "POST"),
    ("cierre_rechazar_jefe", "POST"),
    ("cierre_gerente_desde_cero", "POST"),
    ("notify_ticket", "POST"),
])
def test_coordinator_other_department_operations_denied(monkeypatch, endpoint, method):
    app = Flask(__name__)
    tickets = Blueprint("tickets", __name__)
    tickets.add_url_rule("/action/<int:ticket_id>", endpoint,
                         lambda ticket_id: ("unexpected write", 200),
                         methods=[method])
    app.register_blueprint(tickets)
    user = _maintenance_coordinator()
    monkeypatch.setattr(ticket_guard, "verify_jwt_in_request", lambda: None)
    monkeypatch.setattr(ticket_guard, "get_jwt_identity", lambda: user.id)
    monkeypatch.setattr(ticket_guard.UserORM, "get_by_id", lambda _: user)
    monkeypatch.setattr(ticket_guard, "Ticket", SimpleNamespace(
        query=SimpleNamespace(get=lambda _: SimpleNamespace(
            departamento_id=7, sucursal_id_destino=8, username=user.username,
        ))
    ))
    ticket_guard.register_maintenance_ticket_update_guard(app)
    response = app.test_client().open("/action/99", method=method, json={})
    assert response.status_code == 403


def test_coordinator_keeps_creator_conformity():
    from app.routes import ticket_routes
    user = _maintenance_coordinator()
    assert ticket_routes._puede_validar_cierre_gerente(
        user, SimpleNamespace(departamento_id=7, username=user.username)
    )
    assert not ticket_routes._puede_validar_cierre_gerente(
        user, SimpleNamespace(departamento_id=7, username="OTRO_USUARIO")
    )
    assert not ticket_routes._puede_validar_cierre_gerente(
        user, SimpleNamespace(departamento_id=1, username=user.username)
    )


def test_coordinator_actual_read_predicate(monkeypatch):
    from sqlalchemy import create_engine, text
    _mock_grant(monkeypatch, allowed=True)
    query = _mock_tickets_query(monkeypatch)
    ticket_filters.filtrar_tickets_por_usuario(_maintenance_coordinator())
    sql = str(query.filter.call_args.args[0].compile(
        compile_kwargs={"literal_binds": True}
    ))
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (id integer, departamento_id integer, sucursal_id_destino integer, sucursal_id integer, username text)"))
        conn.execute(text("INSERT INTO t VALUES (1,1,8,8,'OTHER'), (2,1,21,21,'MANT_YULIANA'), (3,7,8,100,'MANT_YULIANA'), (4,7,8,100,'OTHER'), (5,6,8,100,'COMPRAS_YULIANA'), (6,15,1000,100,'mant_yuliana'), (7,1,100,100,'MANT_YULIANA')"))
        visible = conn.execute(text("SELECT id FROM t WHERE " + sql + " ORDER BY id")).scalars().all()
    assert visible == [1,3,6]
