"""Chat con Sistemas de punta a punta sobre un PostgreSQL efímero.

Requiere SUPPORT_CHAT_TEST_POSTGRES_URL hacia una base local cuyo nombre
termine en ``_test``: la prueba borra y vuelve a crear su contenido.
"""
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import os
from pathlib import Path
import threading
import uuid

import pytest
from PIL import Image
from alembic.migration import MigrationContext
from alembic.operations import Operations
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url


URL = os.environ.get("SUPPORT_CHAT_TEST_POSTGRES_URL")
if not URL:
    pytest.skip("Falta SUPPORT_CHAT_TEST_POSTGRES_URL", allow_module_level=True)
_parsed = make_url(URL)
if _parsed.host not in {"localhost", "127.0.0.1"} or not str(_parsed.database).endswith("_test"):
    raise RuntimeError("La prueba solo corre en una base local terminada en _test.")

import app.models  # noqa: E402,F401
from app.extensions import db  # noqa: E402
from app.models.catalogos import CatalogoClasificacion  # noqa: E402
from app.models.departamento_model import Departamento  # noqa: E402
from app.models.sucursal_model import Sucursal  # noqa: E402
from app.models.support_chat import (  # noqa: E402
    SupportAttachmentORM, SupportConversationORM, SupportMessageORM, SupportPushDeviceORM, SupportReadMarkORM,
)
from app.models.ticket_model import Ticket  # noqa: E402
from app.models.user_model import UserORM  # noqa: E402
from app.routes.support_chat_routes import support_chat_bp  # noqa: E402
from app.routes.ticket_routes import ticket_bp  # noqa: E402
from app.services import support_chat_files, support_chat_phone, support_chat_push  # noqa: E402
from app.services.support_chat_service import (  # noqa: E402
    adopt_tickets_closed_outside, close_expired_conversations,
)
from app.utils import web_push  # noqa: E402
from app.utils.support_chat_ticket_guard import (  # noqa: E402
    register_support_chat_ticket_guard,
)

VERSIONS = Path(__file__).resolve().parents[2] / "migrations/versions"
MIGRATIONS = (
    "supchat281226_add_support_chat.py",
    "supchatcat2812_add_support_chat_classification.py",
    "supchatread28_add_support_read_marks.py",
    "supchatpush28_add_support_push_devices.py",
    "supchatstate28_support_chat_ticket_on_close.py",
    "supchatfile28_add_support_attachments.py",
)
CENTRO, NORTE, PLAYAS = 1, 2, 3
SISTEMAS = 7
NOTE = {"classification_id": 101, "resolution_note": "Papel atorado; se retiró"}


def _load_migration(filename):
    spec = importlib.util.spec_from_file_location("support_chat_migration", VERSIONS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(connection, step):
    for filename in MIGRATIONS if step == "upgrade" else reversed(MIGRATIONS):
        module = _load_migration(filename)
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, step)()


@pytest.fixture(scope="module")
def flask_app():
    app_ = Flask(__name__)
    app_.config.update(
        SQLALCHEMY_DATABASE_URI=URL, JWT_SECRET_KEY="solo-para-pruebas-" * 3,
        SECRET_KEY="otra-solo-para-pruebas",
        SUPPORT_CHAT_BRANCH_IDS=f"{CENTRO},{NORTE}", TESTING=True,
    )
    db.init_app(app_)
    JWTManager(app_)
    register_support_chat_ticket_guard(app_)
    app_.register_blueprint(support_chat_bp, url_prefix="/api/support-chat")
    app_.register_blueprint(ticket_bp, url_prefix="/api/tickets")
    with app_.app_context():
        with db.engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
        chat = {
            "support_messages", "support_conversations", "support_read_marks",
            "support_push_devices", "support_attachments",
        }
        needed = {
            "tickets", "users", "sucursales", "departamentos", "catalogo_clasificacion",
            "usuario_sucursal", "ticket_sucursales_alcance",
        }
        # Solo lo que el chat toca, siguiendo sus llaves foráneas.
        pending = list(needed)
        while pending:
            table = db.metadata.tables[pending.pop()]
            for fk in table.foreign_keys:
                name = fk.column.table.name
                if name not in needed:
                    needed.add(name)
                    pending.append(name)
        assert not needed & chat
        with db.engine.begin() as connection:
            db.metadata.create_all(connection, tables=[db.metadata.tables[n] for n in needed])
            _run(connection, "upgrade")
        yield app_
        db.session.remove()
        db.engine.dispose()


@pytest.fixture(autouse=True)
def seed(flask_app):
    flask_app.config["SUPPORT_CHAT_BRANCH_IDS"] = f"{CENTRO},{NORTE}"
    db.session.remove()
    db.session.execute(text(
        "TRUNCATE support_messages, support_conversations, tickets, users, sucursales, "
        "departamentos, catalogo_clasificacion RESTART IDENTITY CASCADE"
    ))
    for branch_id, name in ((CENTRO, "Centro"), (NORTE, "Norte"), (PLAYAS, "Playas"), (1000, "Raíz")):
        db.session.add(Sucursal(
            sucursal_id=branch_id, serie=str(branch_id), sucursal=name,
            estado="BC", municipio="Tijuana", direccion="-",
        ))
    db.session.add_all([
        Departamento(id=1, nombre="Mantenimiento"), Departamento(id=SISTEMAS, nombre="Sistemas"),
    ])
    db.session.flush()
    for user_id, username, role, branch, department in (
        (1, "GCENTRO", "GERENTE", CENTRO, 2),
        (2, "GNORTE", "GERENTE", NORTE, 2),
        (3, "GPLAYAS", "GERENTE", PLAYAS, 2),
        (4, "RCENTRO", "RECEPCIONISTA", CENTRO, 2),
        (5, "SOPORTE1", "SISTEMAS", 1000, SISTEMAS),
        (6, "TECSIS", "TECNICO", 1000, SISTEMAS),
        (7, "TECMANT", "TECNICO", 1000, 1),
        (8, "ADMIN", "ADMINISTRADOR", 1000, SISTEMAS),
        (9, "LECTOR", "LECTOR_GLOBAL", 1000, 2),
        (10, "CHATCENTRO", "RECEPCION_CHAT", CENTRO, 2),
        (11, "CHATPLAYAS", "RECEPCION_CHAT", PLAYAS, 2),
    ):
        db.session.add(UserORM(
            id=user_id, username=username, password="x", rol=role,
            sucursal_id=branch, department_id=department,
        ))
    db.session.add(CatalogoClasificacion(id=100, nombre="Sistemas", departamento_id=SISTEMAS, nivel=1))
    db.session.flush()
    db.session.add_all([
        CatalogoClasificacion(id=101, nombre="Impresoras", parent_id=100, departamento_id=SISTEMAS, nivel=2),
        CatalogoClasificacion(id=103, nombre="Internet y red", parent_id=100, departamento_id=SISTEMAS, nivel=2),
        CatalogoClasificacion(id=102, nombre="Viejo", parent_id=100, departamento_id=SISTEMAS, nivel=2, activo=False),
        CatalogoClasificacion(id=200, nombre="Edificio", departamento_id=1, nivel=1),
    ])
    db.session.commit()


@pytest.fixture
def call(flask_app):
    def _call(user_id, method, path, body=None, prefix="/api/support-chat"):
        token = create_access_token(identity=str(user_id))
        response = flask_app.test_client().open(
            prefix + path, method=method, json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        db.session.remove()
        return response.status_code, response.get_json()
    return _call


def _cid():
    return str(uuid.uuid4())


def _open(call, user_id=1, text_="No imprime la recepción", **extra):
    status, data = call(user_id, "POST", "/conversations", {
        "text": text_, "client_id": _cid(), **extra,
    })
    assert status == 201, data
    return data["conversation"]


def _open_with_ticket(call, **extra):
    conversation = _open(call, **extra)
    status, data = call(5, "POST", f"/conversations/{conversation['id']}/ticket")
    assert status == 201, data
    return data["conversation"]


def _row(conversation):
    return db.session.get(SupportConversationORM, conversation["id"])


def _say(call, user_id, conversation_id, text_="ok"):
    return call(user_id, "POST", f"/conversations/{conversation_id}/messages", {
        "text": text_, "client_id": _cid(),
    })


def _bodies(call, user_id, conversation_id):
    _, data = call(user_id, "GET", f"/conversations/{conversation_id}/messages")
    return [message["body"] for message in data["messages"]]


def test_migration_matches_models_and_goes_back():
    def shape():
        inspector = inspect(db.engine)
        return {
            table: (
                {c["name"]: (str(c["type"]), c["nullable"]) for c in inspector.get_columns(table)},
                {c["name"] for c in inspector.get_check_constraints(table)},
                {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table)},
                {i["name"] for i in inspector.get_indexes(table)},
                {(tuple(f["constrained_columns"]), f["options"].get("ondelete"))
                 for f in inspector.get_foreign_keys(table)},
            )
            for table in (
                "support_conversations", "support_messages", "support_read_marks",
                "support_push_devices", "support_attachments",
            )
        }

    migrated = shape()
    tables = [model.__table__ for model in (
        SupportConversationORM, SupportMessageORM, SupportReadMarkORM, SupportPushDeviceORM,
        SupportAttachmentORM,
    )]
    with db.engine.begin() as connection:
        _run(connection, "downgrade")
        assert not inspect(connection).has_table("support_conversations")
        db.metadata.create_all(connection, tables=tables)
    assert shape() == migrated
    with db.engine.begin() as connection:
        _run(connection, "downgrade")
        _run(connection, "upgrade")


def test_access_by_role_branch_and_pilot(flask_app, call):
    def side(user_id):
        status, data = call(user_id, "GET", "/access")
        assert status == 200
        return data.get("side") if data["allowed"] else None

    assert [side(n) for n in range(1, 12)] == [
        "BRANCH", "BRANCH", None, "BRANCH", "SUPPORT", "SUPPORT", None, "SUPPORT", None,
        "BRANCH", None,
    ]
    assert call(3, "GET", "/conversations")[0] == 403

    flask_app.config["SUPPORT_CHAT_BRANCH_IDS"] = ""
    assert [side(n) for n in (1, 5, 8)] == [None, None, None]


def test_new_topic_has_no_ticket(call):
    conversation = _open(call, text_="No imprime\nsale luz roja")
    assert conversation["state"] == "NEW"
    assert conversation["subject"] == "No imprime sale luz roja"
    assert conversation["ticket_id"] is None and Ticket.query.count() == 0
    assert _bodies(call, 1, conversation["id"]) == ["No imprime\nsale luz roja"]


def test_ticket_is_born_on_close_with_the_original_time(call):
    conversation = _open(call, text_="No imprime\nsale luz roja")
    created = datetime.now(timezone.utc) - timedelta(hours=3)
    _row(conversation).created_at = created
    db.session.commit()
    _say(call, 5, conversation["id"], "voy")
    base = f"/conversations/{conversation['id']}/close"
    call(5, "POST", base, NOTE)
    assert Ticket.query.count() == 0
    data = call(1, "POST", f"{base}/confirm", {})[1]["conversation"]
    ticket = db.session.get(Ticket, data["ticket_id"])
    assert (ticket.descripcion, ticket.username) == ("No imprime\nsale luz roja", "GCENTRO")
    assert (ticket.sucursal_id_destino, ticket.departamento_id) == (CENTRO, SISTEMAS)
    assert (ticket.fecha_creacion, ticket.estado, ticket.estado_cierre) == (created, "finalizado", None)
    assert (ticket.asignado_a, ticket.clasificacion_id) == ("SOPORTE1", 101)
    assert ticket.fecha_en_progreso and ticket.fecha_finalizado
    assert ticket.to_dict()["estado"] == "finalizado"
    assert _bodies(call, 1, conversation["id"])[-1] == (
        f"Cerrado y confirmado por ambas partes · Ticket #{ticket.id}"
    )


def test_create_ticket_now(call):
    conversation = _open(call)
    path = f"/conversations/{conversation['id']}/ticket"
    assert call(1, "POST", path)[0] == 400
    status, data = call(5, "POST", path)
    assert (status, data["conversation"]["assigned_to"]) == (201, "SOPORTE1")
    assert call(5, "POST", path)[0] == 409
    ticket_id = data["conversation"]["ticket_id"]
    assert db.session.get(Ticket, ticket_id).estado == "en progreso"
    links = lambda user_id: call(user_id, "GET", "/ticket-links")[1]["links"]  # noqa: E731
    assert links(5) == links(1) == [
        {"ticket_id": ticket_id, "conversation_id": conversation["id"]},
    ]
    assert links(2) == links(9) == []

    base = f"/conversations/{conversation['id']}/close"
    refused = {"not_support": True, "reason": "QUERY"}
    assert call(5, "POST", base, refused)[0] == 409
    call(5, "POST", base, NOTE)
    ticket = db.session.get(Ticket, ticket_id)
    assert (ticket.estado, ticket.estado_cierre) == ("por_validar", "pendiente_creador")
    call(1, "POST", f"{base}/confirm", {})
    assert db.session.get(Ticket, ticket_id).estado == "finalizado"
    assert (Ticket.query.count(), links(5)) == (1, [])


def test_ticket_closed_while_chat_was_off_closes_the_topic(flask_app, call):
    conversation = _open_with_ticket(call)
    flask_app.config["SUPPORT_CHAT_BRANCH_IDS"] = ""
    ticket = db.session.get(Ticket, conversation["ticket_id"])
    ticket.estado, ticket.notas_cierre = "finalizado", "Se cambió el cable"
    ticket.fecha_finalizado = datetime.now(timezone.utc)
    db.session.commit()
    assert (adopt_tickets_closed_outside(), adopt_tickets_closed_outside()) == (1, 0)
    assert (_row(conversation).state, _row(conversation).resolution_note) == (
        "CLOSED", "Se cambió el cable",
    )


def test_migration_moves_state_from_existing_tickets(call):
    expected = {}
    for name in ("NEW", "IN_PROGRESS", "PENDING_CLOSE", "CLOSED"):
        conversation = _open_with_ticket(call)
        base = f"/conversations/{conversation['id']}/close"
        if name in ("PENDING_CLOSE", "CLOSED"):
            call(5, "POST", base, NOTE)
        if name == "CLOSED":
            call(1, "POST", f"{base}/confirm", {})
        if name == "NEW":
            db.session.get(Ticket, conversation["ticket_id"]).estado = "abierto"
            db.session.commit()
        expected[conversation["id"]] = name
    db.session.remove()
    migration = _load_migration("supchatstate28_support_chat_ticket_on_close.py")
    with db.engine.begin() as connection:
        migration.op = Operations(MigrationContext.configure(connection))
        migration.downgrade()
        migration.upgrade()
    rows = SupportConversationORM.query.all()
    assert {row.id: row.state for row in rows} == expected
    assert {row.assigned_user_id for row in rows} == {5}
    closed = next(row for row in rows if row.state == "CLOSED")
    assert (closed.resolution_note, closed.classification_id) == (NOTE["resolution_note"], 101)
    assert closed.resolved_at


def test_support_does_not_open_topics(call):
    assert call(5, "POST", "/conversations", {"text": "x", "client_id": _cid()})[0] == 400


def test_shared_reception_account_must_say_who_writes(call):
    body = {"text": "Sin internet", "client_id": _cid()}
    assert call(4, "POST", "/conversations", body)[0] == 400
    conversation = _open(call, 4, author_name="  Ana ")
    _, data = call(5, "GET", f"/conversations/{conversation['id']}/messages")
    assert data["messages"][0]["author"] == "Ana · Recepción Centro"


def test_retry_does_not_duplicate_topic_or_message(call):
    body = {"text": "Sin internet", "client_id": _cid()}
    first = call(1, "POST", "/conversations", body)[1]["conversation"]["id"]
    assert call(1, "POST", "/conversations", body)[1]["conversation"]["id"] == first
    assert SupportConversationORM.query.count() == 1
    message = {"text": "sigo esperando", "client_id": _cid()}
    for _ in range(2):
        assert call(1, "POST", f"/conversations/{first}/messages", message)[0] == 201
    assert _bodies(call, 1, first).count("sigo esperando") == 1


def test_simultaneous_retry_creates_one_topic(flask_app, call):
    body = {"text": "Sin internet", "client_id": _cid()}
    barrier, results = threading.Barrier(4), []

    def send():
        with flask_app.app_context():
            barrier.wait()
            results.append(call(1, "POST", "/conversations", body))

    threads = [threading.Thread(target=send) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {status for status, _ in results} == {201}
    assert len({data["conversation"]["id"] for _, data in results}) == 1
    assert SupportConversationORM.query.count() == 1


def test_branch_only_sees_its_own_conversations(call):
    conversation = _open(call)
    assert call(2, "GET", "/conversations")[1]["conversations"] == []
    assert call(2, "GET", f"/conversations/{conversation['id']}/messages")[0] == 404
    assert _say(call, 2, conversation["id"])[0] == 404
    assert len(call(5, "GET", "/conversations")[1]["conversations"]) == 1


def test_first_support_reply_marks_reaction_and_assigns(call):
    conversation = _open(call)
    _say(call, 1, conversation["id"], "¿hola?")
    assert db.session.get(SupportConversationORM, conversation["id"]).first_support_reply_at is None
    assert _say(call, 5, conversation["id"], "ya lo veo")[1]["conversation"]["state"] == "IN_PROGRESS"
    row = db.session.get(SupportConversationORM, conversation["id"])
    first = row.first_support_reply_at
    assert first and row.assigned_user.username == "SOPORTE1" and row.work_started_at
    _say(call, 6, conversation["id"], "yo ayudo")
    db.session.expire_all()
    row = db.session.get(SupportConversationORM, conversation["id"])
    assert (row.first_support_reply_at, row.assigned_user.username) == (first, "SOPORTE1")


def test_take_is_exclusive_and_does_not_count_as_reaction(call):
    conversation = _open(call)
    path = f"/conversations/{conversation['id']}/take"
    assert call(1, "POST", path, {})[0] == 400
    assert call(5, "POST", path, {})[0] == 200
    assert call(6, "POST", path, {})[0] == 409
    assert db.session.get(SupportConversationORM, conversation["id"]).first_support_reply_at is None


def test_support_asks_and_branch_confirms(call):
    conversation = _open(call)
    base = f"/conversations/{conversation['id']}/close"
    assert call(5, "POST", base, {"classification_id": 101, "resolution_note": " "})[0] == 400
    for wrong in (100, 102, 200, None):
        assert call(5, "POST", base, {**NOTE, "classification_id": wrong})[0] == 400
    status, data = call(5, "POST", base, NOTE)
    assert status == 200 and data["conversation"]["state"] == "PENDING_CLOSE"
    assert call(5, "POST", f"{base}/confirm", NOTE)[0] == 409
    assert call(5, "POST", base, NOTE)[0] == 409

    assert call(1, "POST", f"{base}/confirm", {})[1]["conversation"]["state"] == "CLOSED"
    row = db.session.get(SupportConversationORM, conversation["id"])
    assert (row.close_result, row.unconfirmed_side, row.close_deadline_at) == ("CONFIRMED", None, None)
    assert (row.ticket.estado, row.ticket.notas_cierre) == ("finalizado", NOTE["resolution_note"])
    assert row.first_support_reply_at is not None
    assert (row.ticket.clasificacion_id, row.ticket.fecha_finalizado is not None) == (101, True)
    assert _say(call, 1, conversation["id"])[0] == 409
    assert call(1, "GET", "/conversations")[1]["conversations"] == []
    assert len(call(1, "GET", "/conversations?status=closed")[1]["conversations"]) == 1


def test_branch_asks_and_support_must_write_the_line(call):
    conversation = _open(call)
    base = f"/conversations/{conversation['id']}/close"
    assert call(1, "POST", base, {})[0] == 200
    assert call(1, "POST", f"{base}/confirm", {})[0] == 409
    assert call(5, "POST", f"{base}/confirm", {})[0] == 400
    assert call(5, "POST", f"{base}/confirm", NOTE)[1]["conversation"]["state"] == "CLOSED"
    ticket_id = _row(conversation).ticket_id
    assert _bodies(call, 1, conversation["id"])[-3:] == [
        "GCENTRO · Gerencia Centro pidió cerrar el soporte",
        "Sistemas confirmó. (Impresoras): Papel atorado; se retiró",
        f"Cerrado y confirmado por ambas partes · Ticket #{ticket_id}",
    ]


@pytest.mark.parametrize("answer", ["reject", "message"])
def test_problem_continues(call, answer):
    conversation = _open(call)
    base = f"/conversations/{conversation['id']}/close"
    call(5, "POST", base, NOTE)
    if answer == "reject":
        status, data = call(1, "POST", f"{base}/reject", {})
    else:
        status, data = _say(call, 1, conversation["id"], "sigue igual")
    assert status in (200, 201) and data["conversation"]["state"] == "IN_PROGRESS"
    row = db.session.get(SupportConversationORM, conversation["id"])
    assert row.close_deadline_at is None
    assert (row.resolved_at, row.resolution_note, row.ticket_id) == (None, None, None)


def test_message_from_who_asked_keeps_the_request(call):
    conversation = _open(call)
    call(5, "POST", f"/conversations/{conversation['id']}/close", NOTE)
    assert _say(call, 5, conversation["id"], "avísame")[1]["conversation"]["state"] == "PENDING_CLOSE"


@pytest.mark.parametrize("user_id, body, missing, label", [
    (5, NOTE, "BRANCH", "Centro"), (1, {}, "SUPPORT", "Sistemas"),
])
def test_auto_close_records_who_did_not_confirm(call, user_id, body, missing, label):
    conversation = _open(call)
    call(user_id, "POST", f"/conversations/{conversation['id']}/close", body)
    deadline = db.session.get(SupportConversationORM, conversation["id"]).close_deadline_at
    db.session.remove()
    assert close_expired_conversations(now=deadline - timedelta(seconds=1)) == 0
    assert close_expired_conversations(now=deadline) == 1
    assert close_expired_conversations(now=deadline) == 0
    row = db.session.get(SupportConversationORM, conversation["id"])
    assert (row.state, row.close_result, row.unconfirmed_side) == ("CLOSED", "AUTO", missing)
    # Sin la decisión de Sistemas todavía no hay ticket.
    assert (row.ticket_id is not None) == (missing == "BRANCH")
    suffix = f" · Ticket #{row.ticket_id}" if row.ticket_id else ""
    assert _bodies(call, 1, conversation["id"])[-1] == (
        f"Cerrado automáticamente. Sin confirmación de {label}{suffix}"
    )


def test_ticket_screen_cannot_bypass_the_chat(flask_app, call):
    conversation = _open_with_ticket(call)
    ticket_id = conversation["ticket_id"]
    call(5, "POST", f"/conversations/{conversation['id']}/close", NOTE)
    for method, path in (
        ("PUT", f"/update/{ticket_id}"),
        ("POST", f"/cierre/gerente-desde-cero/{ticket_id}"),
        ("POST", f"/cierre/solicitar/{ticket_id}"),
        ("POST", f"/cierre/rechazar-jefe/{ticket_id}"),
        ("POST", f"/cierre/aceptar-creador/{ticket_id}"),
        ("POST", f"/cierre/rechazar-creador/{ticket_id}"),
    ):
        status, data = call(8, method, path, {}, prefix="/api/tickets")
        assert (status, "chat" in data["mensaje"]) == (409, True), path

    db.session.add(Ticket(
        id=900, descripcion="normal", username="GCENTRO", sucursal_id=CENTRO,
        sucursal_id_destino=CENTRO, departamento_id=SISTEMAS, criticidad=1,
        fecha_creacion=datetime.now(timezone.utc),
    ))
    db.session.commit()
    assert call(8, "POST", "/cierre/aceptar-creador/900", {}, prefix="/api/tickets")[0] != 409


def test_messages_are_read_incrementally(call):
    conversation = _open(call)
    path = f"/conversations/{conversation['id']}/messages"
    last = call(1, "GET", path)[1]["messages"][-1]["id"]
    _say(call, 5, conversation["id"], "nuevo")
    _, data = call(1, "GET", f"{path}?after_id={last}")
    assert [m["body"] for m in data["messages"]] == ["nuevo"]


def _old_ticket(ticket_id, text_, classification_id):
    db.session.add(Ticket(
        id=ticket_id, descripcion=text_, username="GCENTRO", sucursal_id=CENTRO,
        sucursal_id_destino=CENTRO, departamento_id=SISTEMAS, criticidad=1,
        clasificacion_id=classification_id, fecha_creacion=datetime.now(timezone.utc),
    ))
    db.session.commit()


def _auto_close(conversation):
    deadline = db.session.get(SupportConversationORM, conversation["id"]).close_deadline_at
    db.session.remove()
    assert close_expired_conversations(now=deadline) == 1


def test_suggestion_learns_from_reviewed_tickets(call):
    assert _open(call, text_="El checador no lee la huella")["suggested_classification_id"] is None
    _old_ticket(900, "El checador no reconoce huellas", 101)
    conversation = _open(call, text_="Checador sin leer huella")
    assert conversation["suggested_classification_id"] == 101
    # Sugerir no clasifica: decide Sistemas.
    assert (conversation["classification_id"], conversation["classification_status"]) == (None, "PENDING")


def test_vague_first_message_gets_suggestion_from_the_next(call):
    conversation = _open(call, text_="Hola, buenas tardes, me ayudan por favor")
    assert conversation["suggested_classification_id"] is None
    _, data = _say(call, 1, conversation["id"], "no hay internet en caja")
    assert data["conversation"]["suggested_classification_id"] == 103


def test_support_classifies_while_open_and_suggestion_is_kept(call):
    conversation = _open(call)
    path = f"/conversations/{conversation['id']}/classify"
    assert conversation["suggested_classification_id"] == 101
    assert call(1, "POST", path, {"classification_id": 103})[0] == 400
    assert call(5, "POST", path, {"classification_id": 200})[0] == 400
    data = call(5, "POST", path, {"classification_id": 103})[1]["conversation"]
    assert (data["classification_id"], data["classification_status"]) == (103, "CONFIRMED")
    assert (data["suggested_classification_id"], data["state"]) == (101, "NEW")


def test_not_a_support_matter(call):
    conversation = _open(call, text_="No imprime la caminadora")
    base = f"/conversations/{conversation['id']}/close"
    for wrong in ({}, {"reason": "X"}):
        assert call(5, "POST", base, {"not_support": True, **wrong})[0] == 400
    body = {"not_support": True, "reason": "OTHER_AREA", "resolution_note": "Repórtalo a Mantenimiento"}
    data = call(5, "POST", base, body)[1]["conversation"]
    assert (data["state"], data["close_result"], data["needs_classification"]) == (
        "CLOSED", "DIRECT", False,
    )
    assert (data["ticket_id"], Ticket.query.count()) == (None, 0)
    assert _bodies(call, 1, conversation["id"])[-1] == (
        "SOPORTE1 cerró sin ticket. No fue soporte: le toca a otra área. Repórtalo a Mantenimiento"
    )
    # Cerró sin preguntarle: la sucursal se entera igual.
    assert (_unread(call, 1), _unread(call, 5)) == ([(conversation["id"], 1)], [])
    _read(call, 1, conversation["id"])
    assert _unread(call, 1) == []


def test_not_support_after_branch_asked_or_auto_close(call):
    asked = _open(call)
    base = f"/conversations/{asked['id']}/close"
    call(1, "POST", base, {})
    body = {"not_support": True, "reason": "QUERY"}
    data = call(5, "POST", f"{base}/confirm", body)[1]["conversation"]
    assert (data["state"], data["close_result"], data["ticket_id"]) == ("CLOSED", "CONFIRMED", None)

    expired = _open(call)
    call(1, "POST", f"/conversations/{expired['id']}/close", {})
    _auto_close(expired)
    data = call(5, "POST", f"/conversations/{expired['id']}/classify", body)[1]["conversation"]
    assert (data["not_support_reason"], data["needs_classification"]) == ("QUERY", False)
    assert Ticket.query.count() == 0


@pytest.mark.parametrize("text_, status, classification_id", [
    ("No imprime la recepción", "SUGGESTED", 101), ("Hola, me ayudan", "PENDING", None),
])
def test_auto_closed_topic_is_classified_later(call, text_, status, classification_id):
    conversation = _open(call, text_=text_)
    call(1, "POST", f"/conversations/{conversation['id']}/close", {})
    _auto_close(conversation)
    listed = call(5, "GET", "/conversations?status=unclassified")[1]["conversations"]
    assert [
        (row["id"], row["classification_status"], row["classification_id"]) for row in listed
    ] == [(conversation["id"], status, classification_id)]
    assert call(1, "GET", "/conversations?status=unclassified")[0] == 400

    path = f"/conversations/{conversation['id']}/classify"
    assert call(5, "POST", path, {"classification_id": 101})[0] == 400
    data = call(5, "POST", path, NOTE)[1]["conversation"]
    assert (data["state"], data["close_result"], data["unconfirmed_side"]) == ("CLOSED", "AUTO", "SUPPORT")
    assert db.session.get(Ticket, data["ticket_id"]).estado == "finalizado"
    assert call(5, "GET", "/conversations?status=unclassified")[1]["conversations"] == []
    assert call(5, "POST", path, NOTE)[0] == 409


def test_early_category_without_line_still_needs_the_line(call):
    conversation = _open(call)
    call(5, "POST", f"/conversations/{conversation['id']}/classify", {"classification_id": 103})
    call(1, "POST", f"/conversations/{conversation['id']}/close", {})
    _auto_close(conversation)
    (row,) = call(5, "GET", "/conversations?status=unclassified")[1]["conversations"]
    assert (row["classification_id"], row["classification_status"]) == (103, "CONFIRMED")


def _unread(call, user_id):
    status, data = call(user_id, "GET", "/unread")
    assert status == 200
    return [(row["conversation_id"], row["count"]) for row in data["conversations"]]


def _read(call, user_id, conversation_id, message_id=None):
    path = f"/conversations/{conversation_id}"
    if message_id is None:
        message_id = call(user_id, "GET", f"{path}/messages")[1]["messages"][-1]["id"]
    return call(user_id, "POST", f"{path}/read", {"message_id": message_id})[0]


def test_unread_is_per_account_and_only_from_the_other_side(call):
    cid = _open(call)["id"]
    assert (_unread(call, 1), _unread(call, 5), _unread(call, 6)) == ([], [(cid, 1)], [(cid, 1)])
    assert _read(call, 5, cid) == 204
    assert (_unread(call, 5), _unread(call, 6)) == ([], [(cid, 1)])
    _say(call, 1, cid, "¿ya?")
    assert _unread(call, 5) == [(cid, 1)]
    _say(call, 5, cid, "voy")
    # Gerente y recepción son cuentas distintas; otra sucursal no se entera.
    assert (_unread(call, 1), _unread(call, 4), _unread(call, 2)) == ([(cid, 1)], [(cid, 1)], [])
    assert call(2, "POST", f"/conversations/{cid}/read", {"message_id": 1})[0] == 404


def test_taken_topic_only_notifies_who_attends(call):
    cid = _open(call)["id"]
    call(5, "POST", f"/conversations/{cid}/take")
    _say(call, 1, cid, "sigue sin imprimir")
    assert (_unread(call, 5), _unread(call, 6)) == ([(cid, 2)], [])


def test_close_request_and_rejection_notify_the_other_side(call):
    cid = _open(call)["id"]
    base = f"/conversations/{cid}/close"
    call(5, "POST", base, NOTE)
    assert _unread(call, 1) == [(cid, 1)]
    _read(call, 5, cid)
    call(1, "POST", f"{base}/reject", {})
    assert _unread(call, 5) == [(cid, 1)]
    call(5, "POST", base, NOTE)
    call(1, "POST", f"{base}/confirm", {})
    assert (_unread(call, 1), _unread(call, 5)) == ([], [])


def test_read_mark_only_advances_and_never_hides_future_messages(call):
    cid = _open(call)["id"]
    first = call(5, "GET", f"/conversations/{cid}/messages")[1]["messages"][0]["id"]
    assert _read(call, 5, cid, 10 ** 9) == 204
    assert _read(call, 5, cid, first) == 204
    assert _unread(call, 5) == []
    _say(call, 1, cid, "otra cosa")
    assert _unread(call, 5) == [(cid, 1)]
    assert _read(call, 5, cid, "x") == 400


PUSH_KEY = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
DEVICE_KEYS = {
    "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
}


@pytest.fixture
def phones(flask_app, monkeypatch):
    """Teléfonos simulados: ``inbox`` guarda (equipo, título, texto)."""
    class Phones:
        inbox, tags, broken, gone = [], [], set(), set()

        def take(self):
            received, self.inbox = self.inbox, []
            return received

        def tick(self, *, minutes=0):
            db.session.remove()
            now = datetime.now(timezone.utc) + timedelta(minutes=minutes, seconds=3)
            key = support_chat_push.get_push_key()
            support_chat_push.send_new_message_alerts(key, now=now)
            support_chat_push.send_unattended_alerts(key, now=now)
            db.session.remove()
            return self.take()

    fake = Phones()
    support_chat_push._retry_at.clear()
    support_chat_push._unattended_sent.clear()

    def send(device, payload, **_options):
        name = device.endpoint.rsplit("/", 1)[1]
        if name in fake.broken:
            raise web_push.PushDeliveryError("sin red")
        if name in fake.gone:
            raise web_push.DeviceGoneError
        fake.tags.append(payload["tag"])
        fake.inbox.append((name, payload["title"], payload["body"]))

    monkeypatch.setattr(web_push, "send", send)
    monkeypatch.setitem(flask_app.config, "SUPPORT_CHAT_PUSH_PRIVATE_KEY", PUSH_KEY)
    monkeypatch.setitem(flask_app.config, "SUPPORT_CHAT_PUSH_CONTACT", "https://example.com")
    return fake


def _device(call, user_id, name, **extra):
    return call(user_id, "POST", "/devices", {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/{name}", **DEVICE_KEYS, **extra,
    })


def test_push_off_without_key_or_for_unknown_servers(flask_app, call, phones, monkeypatch):
    assert call(5, "GET", "/access")[1]["push_public_key"]
    body = {**DEVICE_KEYS, "endpoint": "https://backend:5000/x"}
    assert call(5, "POST", "/devices", body)[0] == 400
    assert _device(call, 9, "x")[0] == 403
    for value in ("", "mal"):
        monkeypatch.setitem(flask_app.config, "SUPPORT_CHAT_PUSH_PRIVATE_KEY", value)
        assert call(5, "GET", "/access")[1]["push_public_key"] is None
        assert _device(call, 5, "x")[0] == 400


def test_push_reaches_support_and_then_only_who_attends(call, phones):
    old = _open(call, text_="Asunto viejo")
    assert _device(call, 5, "uno", confirm=True)[1] == {"delivered": True}
    assert phones.take() == [("uno", "Avisos activados", "Aquí te llegarán los mensajes del chat con Sistemas.")]
    _device(call, 6, "dos")
    _device(call, 1, "gerente")
    assert phones.tick() == []

    cid = _open(call, text_="Sin internet")["id"]
    assert phones.tick() == [
        ("uno", "Centro · Mensaje nuevo", "Sin internet"),
        ("dos", "Centro · Mensaje nuevo", "Sin internet"),
    ]
    assert phones.tick() == []
    _say(call, 5, cid, "voy")
    assert phones.tick() == [("gerente", "Centro · Mensaje nuevo", "Sin internet")]
    _say(call, 1, cid, "gracias")
    assert [row[0] for row in phones.tick()] == ["uno"]
    assert old["id"] != cid


def test_push_skips_what_was_already_read(call, phones):
    _device(call, 5, "uno")
    cid = _open(call)["id"]
    _read(call, 5, cid)
    assert phones.tick() == []


def test_failed_push_is_retried_and_dead_phone_is_removed(call, phones):
    _device(call, 5, "uno")
    _device(call, 6, "dos")
    _open(call)
    phones.broken, phones.gone = {"uno"}, {"dos"}
    assert phones.tick() == []
    phones.broken, phones.gone = set(), set()
    assert phones.tick() == []
    assert [row[0] for row in phones.tick(minutes=2)] == ["uno"]
    assert SupportPushDeviceORM.query.count() == 1


def test_unattended_topic_is_repeated_once_to_all_support(call, phones):
    _device(call, 5, "uno")
    _device(call, 6, "dos")
    _device(call, 1, "gerente")
    waiting = _open(call, text_="Nadie contesta")
    taken = _open(call, text_="Ya lo vieron")
    call(5, "POST", f"/conversations/{taken['id']}/take")
    # Haberlo leído no es atenderlo.
    _read(call, 5, waiting["id"])
    phones.tick()
    assert phones.tick(minutes=4) == []
    assert phones.tick(minutes=5) == [
        ("uno", "Sin atender · Centro", "Nadie contesta"),
        ("dos", "Sin atender · Centro", "Nadie contesta"),
    ]
    assert phones.tick(minutes=6) == []


def test_unattended_alert_is_separate_and_retried_only_where_it_failed(call, phones):
    _device(call, 5, "uno")
    _device(call, 6, "dos")
    cid = _open(call)["id"]
    phones.tick()
    first = set(phones.tags)
    phones.broken = {"dos"}
    assert [row[0] for row in phones.tick(minutes=5)] == ["uno"]
    phones.broken = set()
    assert [row[0] for row in phones.tick(minutes=7)] == ["dos"]
    assert phones.tick(minutes=9) == []
    assert (first, set(phones.tags) - first) == ({f"chat-{cid}"}, {f"chat-{cid}-espera"})


def test_device_follows_the_last_account_and_can_be_removed(flask_app, call, phones):
    _device(call, 5, "uno")
    _device(call, 6, "uno")
    assert [row.user_id for row in SupportPushDeviceORM.query] == [6]
    db.session.remove()
    endpoint = {"endpoint": "https://fcm.googleapis.com/fcm/send/uno"}
    # Otra cuenta no puede apagar un equipo ajeno.
    call(5, "POST", "/devices/remove", endpoint)
    _open(call)
    assert len(phones.tick()) == 1
    assert call(6, "POST", "/devices/remove", endpoint)[0] == 204
    _open(call)
    assert phones.tick() == []


def test_push_stops_when_the_account_loses_access(call, phones):
    _device(call, 5, "uno")
    db.session.get(UserORM, 5).rol = "LECTOR_GLOBAL"
    db.session.commit()
    _open(call)
    assert phones.tick() == []


@pytest.fixture
def media(flask_app, monkeypatch, tmp_path):
    monkeypatch.setitem(flask_app.config, "SUPPORT_CHAT_MEDIA_DIR", str(tmp_path / "chat"))
    return tmp_path / "chat"


def _photo(size=(3000, 1500), format_="JPEG", **options):
    output = io.BytesIO()
    Image.new("RGB", size, "red").save(output, format_, **options)
    return output.getvalue()


def _upload(flask_app, user_id, conversation_id, content, client_id=None, **form):
    token = create_access_token(identity=str(user_id))
    response = flask_app.test_client().post(
        f"/api/support-chat/conversations/{conversation_id}/files",
        data={"file": (io.BytesIO(content), "x.bin"), "client_id": client_id or _cid(), **form},
        headers={"Authorization": f"Bearer {token}"},
    )
    db.session.remove()
    return response.status_code, response.get_json()


def _download(flask_app, user_id, message_id):
    token = create_access_token(identity=str(user_id))
    response = flask_app.test_client().get(
        f"/api/support-chat/files/{message_id}", headers={"Authorization": f"Bearer {token}"},
    )
    db.session.remove()
    return response


def _last(call, user_id, conversation_id):
    return call(user_id, "GET", f"/conversations/{conversation_id}/messages")[1]["messages"][-1]


def test_photo_is_reduced_without_location_and_only_for_its_branch(flask_app, call, media):
    cid = _open(call)["id"]
    exif = Image.Exif()
    exif[0x0112] = 6  # Tomada de lado.
    exif[0x010F] = "Celular"
    client_id = _cid()
    for _ in range(2):
        status, _data = _upload(flask_app, 1, cid, _photo(exif=exif), client_id)
        assert status == 201
    assert len(list(media.iterdir())) == 1
    message = _last(call, 5, cid)
    assert (message["body"], message["attachment"]["kind"], message["attachment"]["deleted"]) == (
        "Foto", "IMAGE", False,
    )
    response = _download(flask_app, 5, message["id"])
    assert (response.status_code, response.mimetype) == (200, "image/jpeg")
    with Image.open(io.BytesIO(response.data)) as image:
        assert (image.size, dict(image.getexif())) == ((960, 1920), {})
    assert _download(flask_app, 2, message["id"]).status_code == 404
    assert _upload(flask_app, 2, cid, _photo())[0] == 404


def test_large_phone_photo_with_extra_data_is_accepted(flask_app, call, media):
    cid = _open(call)["id"]
    output = io.BytesIO()
    Image.new("RGB", (8000, 6000), "red").save(
        output, "MPO", save_all=True, append_images=[Image.new("RGB", (400, 300))],
    )
    assert _upload(flask_app, 1, cid, output.getvalue())[0] == 201


def test_video_with_text_from_support_counts_as_reply(flask_app, call, media):
    cid = _open(call)["id"]
    video = b"\0\0\0\x18ftypisom" + b"x" * 100
    status, data = _upload(flask_app, 5, cid, video, text="Así se reinicia")
    assert (status, data["conversation"]["state"]) == (201, "IN_PROGRESS")
    message = _last(call, 1, cid)
    assert (message["body"], message["attachment"]["kind"]) == ("Así se reinicia", "VIDEO")
    response = _download(flask_app, 1, message["id"])
    assert (response.data, response.mimetype) == (video, "video/mp4")


def test_wrong_files_leave_nothing_behind(flask_app, call, media, monkeypatch):
    cid = _open(call)["id"]
    for content in (
        b"", b"<html><script>", b"\0\0\0\x18ftypheic" + b"x" * 50, _photo()[:3000],
    ):
        assert _upload(flask_app, 1, cid, content)[0] == 400
    monkeypatch.setattr(support_chat_files, "MAX_IMAGE_BYTES", 100)
    assert _upload(flask_app, 1, cid, _photo())[0] == 400
    monkeypatch.undo()
    # Recepción sin nombre: el mensaje se rechaza después de guardar el archivo.
    monkeypatch.setitem(flask_app.config, "SUPPORT_CHAT_MEDIA_DIR", str(media))
    assert _upload(flask_app, 4, cid, _photo())[0] == 400
    assert not media.exists() or list(media.iterdir()) == []


def test_files_are_deleted_a_week_after_closing(flask_app, call, media):
    cid = _open(call)["id"]
    _upload(flask_app, 1, cid, _photo())
    base = f"/conversations/{cid}/close"
    later = datetime.now(timezone.utc) + timedelta(days=30)
    assert support_chat_files.delete_old_files(now=later) == 0
    call(5, "POST", base, NOTE)
    call(1, "POST", f"{base}/confirm", {})
    closed = db.session.get(SupportConversationORM, cid).closed_at
    assert support_chat_files.delete_old_files(now=closed + timedelta(days=6)) == 0
    assert support_chat_files.delete_old_files(now=closed + timedelta(days=7)) == 1
    assert list(media.iterdir()) == []
    (message,) = [
        row for row in call(1, "GET", f"/conversations/{cid}/messages")[1]["messages"]
        if row["attachment"]
    ]
    assert message["attachment"]["deleted"]
    assert _download(flask_app, 1, message["id"]).status_code == 404
    assert _upload(flask_app, 1, cid, _photo())[0] == 409


@pytest.fixture
def scan(call, monkeypatch):
    """Genera el QR y devuelve lo que leería la cámara."""
    seen = []
    make = support_chat_phone.qrcode.make
    monkeypatch.setattr(
        support_chat_phone.qrcode, "make",
        lambda data, **options: seen.append(data) or make(data, **options),
    )

    def _scan(user_id, conversation_id, **extra):
        page = "https://suite.test/foto-chat/"
        status, data = call(user_id, "POST", f"/conversations/{conversation_id}/phone-code", {
            "page": page, **extra,
        })
        assert status == 201, data
        assert data["image"].startswith("data:image/svg+xml;base64,")
        assert seen[-1].startswith(page)
        return seen[-1][len(page):]
    return _scan


def _phone(flask_app, token, content=None):
    client = flask_app.test_client()
    if content is None:
        response = client.post("/api/support-chat/phone/topic", json={"token": token})
    else:
        response = client.post("/api/support-chat/phone/files", data={
            "file": (io.BytesIO(content), "x.jpg"), "client_id": _cid(), "token": token,
        })
    db.session.remove()
    return response.status_code, response.get_json(silent=True)


def test_phone_without_session_sends_to_one_topic(flask_app, call, media, scan):
    cid = _open(call, 4, author_name="Ana")["id"]
    assert call(4, "POST", f"/conversations/{cid}/phone-code", {"page": "https://x/"})[0] == 400
    assert call(2, "POST", f"/conversations/{cid}/phone-code", {"page": "https://x/"})[0] == 404
    token = scan(4, cid, author_name="Ana")
    assert _phone(flask_app, token) == (
        200, {"subject": "No imprime la recepción", "branch_name": "Centro"},
    )
    assert _phone(flask_app, token, _photo())[0] == 204
    message = _last(call, 5, cid)
    assert (message["author"], message["attachment"]["kind"]) == ("Ana · Recepción Centro", "IMAGE")
    assert _phone(flask_app, token, b"<html>")[0] == 400

    call(5, "POST", f"/conversations/{cid}/close", {"not_support": True, "reason": "QUERY"})
    assert _phone(flask_app, token)[0] == 409
    assert _phone(flask_app, token, _photo())[0] == 409


def test_phone_code_expires_and_cannot_be_forged(flask_app, call, media, scan, monkeypatch):
    cid = _open(call)["id"]
    token = scan(1, cid)
    for wrong in (None, "", token[:-2], create_access_token(identity="1")):
        assert _phone(flask_app, wrong)[0] == 410
    db.session.get(UserORM, 1).rol = "LECTOR_GLOBAL"
    db.session.commit()
    assert _phone(flask_app, token)[0] == 410
    db.session.get(UserORM, 1).rol = "GERENTE"
    db.session.commit()
    assert _phone(flask_app, token)[0] == 200
    monkeypatch.setattr(support_chat_phone, "CODE_SECONDS", -1)
    assert _phone(flask_app, token)[0] == 410
    assert _phone(flask_app, token, _photo())[0] == 410


def test_wrong_branch_list_stops_startup():
    for value in ("1,centro", "1000"):
        broken = Flask(__name__)
        broken.config["SUPPORT_CHAT_BRANCH_IDS"] = value
        with pytest.raises(ValueError):
            register_support_chat_ticket_guard(broken)
