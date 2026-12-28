"""Reglas del chat con Sistemas.

El ticket conserva el estado oficial; la conversación guarda los mensajes y
quién pidió o dejó de confirmar el cierre. Todo cambio bloquea la fila de la
conversación para que dos personas no cierren o contesten a la vez con datos
viejos.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from sqlalchemy import and_, func, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.catalogos import CatalogoClasificacion
from app.models.sucursal_model import Sucursal
from app.models.support_chat import (
    SupportClassificationStatus,
    SupportCloseResult,
    SupportConversationORM,
    SupportMessageKind,
    SupportMessageORM,
    SupportReadMarkORM,
    SupportSide,
)
from app.models.ticket_model import Ticket
from app.services.support_chat_hours import AUTO_CLOSE_AFTER, add_open_time
from app.services.support_chat_suggestion import suggest_classification
from app.utils.scope_utils import normalize_role
from app.utils.support_chat_access import (
    ROLE_RECEPTION,
    SupportChatAccess,
    get_support_department_id,
)


LOGGER = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 4000
MAX_NOTE_LENGTH = 500
MAX_NAME_LENGTH = 60
MAX_SUBJECT_LENGTH = 80
MESSAGE_PAGE_SIZE = 200
CONVERSATION_LIMIT = 200
SUGGESTION_EXAMPLE_LIMIT = 2000
NOT_SUPPORT_LABEL = "No es de Sistemas"
CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")

FILTER_OPEN = "open"
FILTER_CLOSED = "closed"
FILTER_UNCLASSIFIED = "unclassified"
FILTERS = (FILTER_OPEN, FILTER_CLOSED, FILTER_UNCLASSIFIED)

STATE_NEW = "NEW"
STATE_IN_PROGRESS = "IN_PROGRESS"
STATE_PENDING_CLOSE = "PENDING_CLOSE"
STATE_CLOSED = "CLOSED"


class SupportChatError(ValueError):
    status_code = 400


class SupportChatNotFoundError(SupportChatError):
    status_code = 404


class SupportChatConflictError(SupportChatError):
    status_code = 409


class SupportChatUnavailableError(SupportChatError):
    status_code = 503


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _text(value, *, field: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SupportChatError(f"{field} es obligatorio.")
    clean = value.strip()
    if len(clean) > limit:
        raise SupportChatError(f"{field} admite hasta {limit} caracteres.")
    return clean


def _client_id(value) -> str:
    if not isinstance(value, str) or not CLIENT_ID_PATTERN.match(value):
        raise SupportChatError("Falta un identificador de envío válido.")
    return value


def _single_line(value: str) -> str:
    return " ".join(value.split())


def _side_label(side: str, branch_name: str) -> str:
    return "Sistemas" if side == SupportSide.SUPPORT else branch_name


def _other_side(side: str) -> str:
    return SupportSide.BRANCH if side == SupportSide.SUPPORT else SupportSide.SUPPORT


def _author_label(user, access: SupportChatAccess, branch_name: str, declared_name) -> str:
    if access.is_support:
        return f"{user.username} · Sistemas"

    name = ""
    if declared_name is not None:
        if not isinstance(declared_name, str) or len(declared_name.strip()) > MAX_NAME_LENGTH:
            raise SupportChatError(f"El nombre admite hasta {MAX_NAME_LENGTH} caracteres.")
        name = _single_line(declared_name)
    is_reception = normalize_role(user.rol) == ROLE_RECEPTION
    if is_reception and not name:
        # La cuenta es compartida: sin nombre no se sabría quién reportó.
        raise SupportChatError("Escribe tu nombre para reportar.")
    area = "Recepción" if is_reception else "Gerencia"
    return f"{name or user.username} · {area} {branch_name}"


def conversation_state(conversation: SupportConversationORM) -> str:
    status = conversation.ticket.estado
    if status == "finalizado":
        return STATE_CLOSED
    if status == "por_validar" and conversation.close_requested_side:
        return STATE_PENDING_CLOSE
    return STATE_NEW if status == "abierto" else STATE_IN_PROGRESS


def _needs_classification(conversation: SupportConversationORM) -> bool:
    """Cerrado sin que Sistemas eligiera categoría o escribiera la línea."""
    return conversation_state(conversation) == STATE_CLOSED and (
        conversation.classification_status in SupportClassificationStatus.INCOMPLETE
        or not conversation.ticket.notas_cierre
    )


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def serialize_conversation(conversation: SupportConversationORM) -> dict:
    ticket = conversation.ticket
    state = conversation_state(conversation)
    pending = state == STATE_PENDING_CLOSE
    return {
        "id": conversation.id,
        "ticket_id": ticket.id,
        "branch_id": conversation.sucursal_id,
        "branch_name": conversation.sucursal.sucursal,
        "subject": conversation.subject,
        "state": state,
        "assigned_to": ticket.asignado_a,
        "created_at": _iso(conversation.created_at),
        "last_activity_at": _iso(conversation.last_activity_at),
        "close_requested_side": conversation.close_requested_side if pending else None,
        "close_deadline_at": _iso(conversation.close_deadline_at) if pending else None,
        "classification_id": ticket.clasificacion_id,
        "classification_status": conversation.classification_status,
        "suggested_classification_id": conversation.suggested_classification_id,
        "needs_classification": _needs_classification(conversation),
        "resolution_note": ticket.notas_cierre,
        "close_result": conversation.close_result,
        "unconfirmed_side": conversation.unconfirmed_side,
    }


def serialize_message(message: SupportMessageORM) -> dict:
    return {
        "id": message.id,
        "kind": message.kind,
        "side": message.side,
        "author": message.author_label,
        "body": message.body,
        "created_at": _iso(message.created_at),
    }


def _add_system_message(
    conversation, body: str, now: datetime, *, side: str | None = None,
) -> None:
    """``side`` indica quién lo provocó cuando la otra parte debe enterarse."""
    db.session.add(SupportMessageORM(
        conversation_id=conversation.id, kind=SupportMessageKind.SYSTEM,
        side=side, body=body, created_at=now,
    ))
    conversation.last_activity_at = now


def _get_conversation(access: SupportChatAccess, conversation_id: int, *, lock: bool):
    query = SupportConversationORM.query.filter(
        SupportConversationORM.id == conversation_id,
        SupportConversationORM.sucursal_id.in_(access.branch_ids),
    )
    if lock:
        query = query.populate_existing().with_for_update()
    conversation = query.first()
    if conversation is None:
        raise SupportChatNotFoundError("Conversación no encontrada.")
    if lock:
        # Otro usuario pudo cambiar el ticket mientras se esperaba el bloqueo.
        db.session.refresh(conversation.ticket, with_for_update=True)
    return conversation


def _require_open(conversation) -> None:
    if conversation_state(conversation) == STATE_CLOSED:
        raise SupportChatConflictError("Este soporte ya está cerrado. Abre un asunto nuevo.")


def _clear_close_request(conversation) -> None:
    conversation.close_requested_side = None
    conversation.close_requested_at = None
    conversation.close_deadline_at = None


def _reopen(conversation) -> None:
    _clear_close_request(conversation)
    ticket = conversation.ticket
    ticket.estado = "en progreso"
    ticket.estado_cierre = None
    ticket.fecha_finalizado = None
    # La línea describía un arreglo que no funcionó; se escribe de nuevo al cerrar.
    ticket.notas_cierre = None


def _start_work(conversation, user, now: datetime) -> None:
    ticket = conversation.ticket
    if not ticket.asignado_a:
        ticket.asignado_a = user.username
    if ticket.estado == "abierto":
        ticket.estado = "en progreso"
    if ticket.fecha_en_progreso is None:
        ticket.fecha_en_progreso = now


def _mark_first_reply(conversation, now: datetime) -> None:
    """Tiempo de reacción: lo primero que Sistemas le responde a la sucursal."""
    if conversation.first_support_reply_at is None:
        conversation.first_support_reply_at = now


# ─── Consultas ───────────────────────────────────────────────

def list_conversations(access: SupportChatAccess, *, status: str) -> list[dict]:
    if status == FILTER_UNCLASSIFIED:
        _require_support(access)
    query = (
        SupportConversationORM.query
        .join(Ticket, Ticket.id == SupportConversationORM.ticket_id)
        .options(
            joinedload(SupportConversationORM.ticket),
            joinedload(SupportConversationORM.sucursal),
        )
        .filter(SupportConversationORM.sucursal_id.in_(access.branch_ids))
        .filter(
            Ticket.estado != "finalizado" if status == FILTER_OPEN
            else Ticket.estado == "finalizado"
        )
    )
    if status == FILTER_UNCLASSIFIED:
        query = query.filter(or_(
            SupportConversationORM.classification_status.in_(
                SupportClassificationStatus.INCOMPLETE,
            ),
            Ticket.notas_cierre.is_(None),
        ))
    query = query.order_by(
        SupportConversationORM.last_activity_at.desc(),
    ).limit(CONVERSATION_LIMIT)
    return [serialize_conversation(row) for row in query]


def list_messages(access: SupportChatAccess, conversation_id: int, *, after_id: int) -> dict:
    conversation = _get_conversation(access, conversation_id, lock=False)
    rows = (
        SupportMessageORM.query
        .filter(
            SupportMessageORM.conversation_id == conversation.id,
            SupportMessageORM.id > after_id,
        )
        .order_by(SupportMessageORM.id)
        .limit(MESSAGE_PAGE_SIZE + 1)
        .all()
    )
    return {
        "conversation": serialize_conversation(conversation),
        "messages": [serialize_message(row) for row in rows[:MESSAGE_PAGE_SIZE]],
        "has_more": len(rows) > MESSAGE_PAGE_SIZE,
    }


def list_unread(user, access: SupportChatAccess) -> list[dict]:
    """Asuntos abiertos con algo nuevo de la otra parte, para avisar a esta cuenta."""
    query = (
        db.session.query(
            SupportConversationORM.id, SupportConversationORM.subject, Sucursal.sucursal,
            func.count(SupportMessageORM.id), func.max(SupportMessageORM.id),
        )
        .join(SupportMessageORM, SupportMessageORM.conversation_id == SupportConversationORM.id)
        .join(Ticket, Ticket.id == SupportConversationORM.ticket_id)
        .join(Sucursal, Sucursal.sucursal_id == SupportConversationORM.sucursal_id)
        .outerjoin(SupportReadMarkORM, and_(
            SupportReadMarkORM.conversation_id == SupportConversationORM.id,
            SupportReadMarkORM.user_id == user.id,
        ))
        .filter(
            SupportConversationORM.sucursal_id.in_(access.branch_ids),
            Ticket.estado != "finalizado",
            SupportMessageORM.side == _other_side(access.side),
            SupportMessageORM.id > func.coalesce(SupportReadMarkORM.last_read_message_id, 0),
        )
    )
    if access.is_support:
        # Lo que ya atiende un compañero no interrumpe a los demás.
        query = query.filter(or_(
            Ticket.asignado_a.is_(None), Ticket.asignado_a == "",
            Ticket.asignado_a == user.username,
        ))
    rows = (
        query
        .group_by(SupportConversationORM.id, SupportConversationORM.subject, Sucursal.sucursal)
        .order_by(func.max(SupportMessageORM.id).desc())
        .limit(CONVERSATION_LIMIT)
    )
    return [
        {
            "conversation_id": conversation_id, "subject": subject, "branch_name": branch_name,
            "count": count, "last_message_id": last_message_id,
        }
        for conversation_id, subject, branch_name, count, last_message_id in rows
    ]


def mark_read(user, access: SupportChatAccess, conversation_id: int, payload: dict) -> None:
    message_id = payload.get("message_id")
    if type(message_id) is not int:
        raise SupportChatError("message_id debe ser un número.")
    conversation = _get_conversation(access, conversation_id, lock=False)
    # Nunca más allá de lo que existe: ocultaría mensajes futuros.
    last = (
        db.session.query(func.max(SupportMessageORM.id))
        .filter(
            SupportMessageORM.conversation_id == conversation.id,
            SupportMessageORM.id <= message_id,
        )
        .scalar()
    )
    if last is None:
        return
    statement = insert(SupportReadMarkORM).values(
        user_id=user.id, conversation_id=conversation.id, last_read_message_id=last,
    )
    # Dos pestañas pueden avisar en desorden; la marca solo avanza.
    db.session.execute(statement.on_conflict_do_update(
        index_elements=["user_id", "conversation_id"],
        set_={"last_read_message_id": func.greatest(
            SupportReadMarkORM.last_read_message_id, statement.excluded.last_read_message_id,
        )},
    ))
    db.session.commit()


def list_classifications() -> list[dict]:
    """Opciones finales del catálogo de Sistemas, con su ruta completa."""
    department_id = get_support_department_id()
    if department_id is None:
        raise SupportChatUnavailableError("No existe el departamento Sistemas.")
    rows = CatalogoClasificacion.query.filter_by(
        departamento_id=department_id, activo=True,
    ).all()
    by_id = {row.id: row for row in rows}
    parents = {row.parent_id for row in rows}

    options = []
    for row in rows:
        if row.id in parents:
            continue
        path, node = [], row
        while node is not None and len(path) <= len(rows):
            path.insert(0, node.nombre)
            node = by_id.get(node.parent_id)
        # El primer nivel repite el nombre del departamento.
        if len(path) > 1 and path[0].strip().casefold() == "sistemas":
            path = path[1:]
        options.append({"id": row.id, "label": " / ".join(path)})
    return sorted(options, key=lambda option: option["label"].casefold())


# ─── Clasificación ───────────────────────────────────────────

def _suggest(text: str) -> int | None:
    """Compara con tickets que una persona ya clasificó."""
    options = {option["id"]: option["label"] for option in list_classifications()}
    if not options:
        return None
    rows = (
        db.session.query(Ticket.clasificacion_id, Ticket.descripcion)
        .outerjoin(SupportConversationORM, SupportConversationORM.ticket_id == Ticket.id)
        .filter(
            Ticket.clasificacion_id.in_(options),
            # Una sugerencia sin revisar no debe servir de ejemplo a las siguientes.
            or_(
                SupportConversationORM.id.is_(None),
                SupportConversationORM.classification_status
                == SupportClassificationStatus.CONFIRMED,
            ),
        )
        .order_by(Ticket.id.desc())
        .limit(SUGGESTION_EXAMPLE_LIMIT)
        .all()
    )
    # El nombre de cada categoría sirve de ejemplo mientras hay poco historial.
    examples = [*options.items(), *((row[0], row[1] or "") for row in rows)]
    return suggest_classification(text, examples)


def _set_classification(conversation, payload: dict) -> str:
    """Aplica lo que eligió Sistemas y devuelve su nombre."""
    if payload.get("not_support") is True:
        ticket = conversation.ticket
        ticket.clasificacion_id = None
        ticket.categoria, ticket.subcategoria, ticket.detalle = NOT_SUPPORT_LABEL, None, None
        conversation.classification_status = SupportClassificationStatus.NOT_SUPPORT
        return NOT_SUPPORT_LABEL

    classification_id = payload.get("classification_id")
    option = next(
        (item for item in list_classifications() if item["id"] == classification_id), None,
    )
    if option is None:
        raise SupportChatError("Elige una clasificación de Sistemas.")
    _assign_classification(conversation.ticket, option["id"])
    conversation.classification_status = SupportClassificationStatus.CONFIRMED
    return option["label"]


def _assign_classification(ticket: Ticket, classification_id: int) -> None:
    ticket.clasificacion_id = classification_id
    node = db.session.get(CatalogoClasificacion, classification_id)
    route = []
    while node is not None:
        route.insert(0, node.nombre)
        node = node.padre
    ticket.categoria, ticket.subcategoria, ticket.detalle = (
        Ticket._resolver_textos_clasificacion(route)
    )


def classify_conversation(user, access: SupportChatAccess, conversation_id: int, payload: dict):
    """Abierto: solo la categoría. Ya cerrado: también la línea que faltó."""
    _require_support(access)
    conversation = _get_conversation(access, conversation_id, lock=True)
    state = conversation_state(conversation)
    if state == STATE_PENDING_CLOSE:
        raise SupportChatConflictError("El cierre ya está en espera de confirmación.")
    if state == STATE_CLOSED:
        if not _needs_classification(conversation):
            raise SupportChatConflictError("Este soporte ya está clasificado.")
        detail = _apply_resolution(conversation, payload)
        _add_system_message(
            conversation, f"{user.username} completó la clasificación {detail}", _now(),
        )
    else:
        _set_classification(conversation, payload)
    db.session.commit()
    return conversation


# ─── Cambios ─────────────────────────────────────────────────

def create_conversation(user, access: SupportChatAccess, payload: dict) -> SupportConversationORM:
    if access.is_support:
        raise SupportChatError("Los asuntos nuevos los crea la sucursal.")
    body = _text(payload.get("text"), field="El mensaje", limit=MAX_TEXT_LENGTH)
    client_id = _client_id(payload.get("client_id"))

    def existing():
        return SupportConversationORM.query.filter_by(
            opened_by_user_id=user.id, client_id=client_id,
        ).first()

    previous = existing()
    if previous is not None:
        return previous

    department_id = get_support_department_id()
    if department_id is None:
        raise SupportChatUnavailableError("No existe el departamento Sistemas.")
    (branch_id,) = access.branch_ids
    branch = db.session.get(Sucursal, branch_id)
    if branch is None:
        raise SupportChatUnavailableError("La sucursal del chat no existe.")
    label = _author_label(user, access, branch.sucursal, payload.get("author_name"))

    now = _now()
    subject = _single_line(body)
    if len(subject) > MAX_SUBJECT_LENGTH:
        subject = subject[:MAX_SUBJECT_LENGTH - 1].rstrip() + "…"
    suggestion = _suggest(body)
    try:
        ticket = Ticket.create_ticket(
            descripcion=body, username=user.username,
            sucursal_id=branch_id, sucursal_id_destino=branch_id,
            departamento_id=department_id, criticidad=1, clasificacion_id=None,
            commit=False,
        )
        conversation = SupportConversationORM(
            ticket_id=ticket.id, sucursal_id=branch_id, opened_by_user_id=user.id,
            client_id=client_id, subject=subject, created_at=now, last_activity_at=now,
            suggested_classification_id=suggestion,
        )
        db.session.add(conversation)
        db.session.flush()
        db.session.add(SupportMessageORM(
            conversation_id=conversation.id, kind=SupportMessageKind.USER,
            side=access.side, author_user_id=user.id, author_label=label,
            body=body, client_id=client_id, created_at=now,
        ))
        db.session.flush()
        _add_system_message(conversation, f"Se creó el ticket #{ticket.id} · Por clasificar", now)
        db.session.commit()
    except IntegrityError:
        # Dos envíos simultáneos del mismo mensaje: gana el primero.
        db.session.rollback()
        previous = existing()
        if previous is None:
            raise
        return previous
    return conversation


def post_message(user, access: SupportChatAccess, conversation_id: int, payload: dict):
    body = _text(payload.get("text"), field="El mensaje", limit=MAX_TEXT_LENGTH)
    client_id = _client_id(payload.get("client_id"))
    conversation = _get_conversation(access, conversation_id, lock=True)
    # Un reintento se reconoce aunque el soporte se haya cerrado mientras tanto.
    if SupportMessageORM.query.filter_by(
        conversation_id=conversation.id, client_id=client_id,
    ).first() is not None:
        db.session.rollback()
        return conversation
    _require_open(conversation)
    label = _author_label(
        user, access, conversation.sucursal.sucursal, payload.get("author_name"),
    )

    now = _now()
    db.session.add(SupportMessageORM(
        conversation_id=conversation.id, kind=SupportMessageKind.USER,
        side=access.side, author_user_id=user.id, author_label=label,
        body=body, client_id=client_id, created_at=now,
    ))
    conversation.last_activity_at = now
    db.session.flush()

    if (
        conversation_state(conversation) == STATE_PENDING_CLOSE
        and conversation.close_requested_side != access.side
    ):
        _reopen(conversation)
        _add_system_message(
            conversation, "Se detuvo el cierre automático porque hubo respuesta", now,
        )
    if access.is_support:
        _start_work(conversation, user, now)
        _mark_first_reply(conversation, now)
    elif (
        conversation.suggested_classification_id is None
        and conversation.classification_status == SupportClassificationStatus.PENDING
    ):
        # «Hola, ayuda» no dice nada; el siguiente mensaje quizá sí.
        conversation.suggested_classification_id = _suggest(body)
    db.session.commit()
    return conversation


def take_conversation(user, access: SupportChatAccess, conversation_id: int):
    _require_support(access)
    conversation = _get_conversation(access, conversation_id, lock=True)
    _require_open(conversation)
    if conversation.ticket.asignado_a:
        raise SupportChatConflictError(
            f"Este soporte ya lo atiende {conversation.ticket.asignado_a}."
        )
    now = _now()
    _start_work(conversation, user, now)
    _add_system_message(conversation, f"{user.username} tomó el soporte", now)
    db.session.commit()
    return conversation


def register_video_call(user, access: SupportChatAccess, conversation_id: int):
    _require_support(access)
    conversation = _get_conversation(access, conversation_id, lock=True)
    _require_open(conversation)
    if conversation_state(conversation) == STATE_PENDING_CLOSE:
        raise SupportChatConflictError("El cierre ya está en espera de confirmación.")
    now = _now()
    _start_work(conversation, user, now)
    _mark_first_reply(conversation, now)
    _add_system_message(
        conversation, f"{user.username} registró: atendido por videollamada", now,
    )
    db.session.commit()
    return conversation


def _require_support(access: SupportChatAccess) -> None:
    if not access.is_support:
        raise SupportChatError("Esta acción es de Sistemas.")


def _apply_resolution(conversation, payload: dict) -> str:
    note = _single_line(_text(
        payload.get("resolution_note"), field="Qué era y cómo se resolvió", limit=MAX_NOTE_LENGTH,
    ))
    label = _set_classification(conversation, payload)
    conversation.ticket.notas_cierre = note
    return f"({label}): {note}"


def request_close(user, access: SupportChatAccess, conversation_id: int, payload: dict):
    conversation = _get_conversation(access, conversation_id, lock=True)
    _require_open(conversation)
    if conversation_state(conversation) == STATE_PENDING_CLOSE:
        raise SupportChatConflictError("El cierre ya está en espera de confirmación.")

    now = _now()
    if access.is_support:
        detail = _apply_resolution(conversation, payload)
        _start_work(conversation, user, now)
        _mark_first_reply(conversation, now)
        event = f"Sistemas pidió cerrar {detail}"
    else:
        label = _author_label(
            user, access, conversation.sucursal.sucursal, payload.get("author_name"),
        )
        event = f"{label} pidió cerrar el soporte"

    conversation.close_requested_side = access.side
    conversation.close_requested_at = now
    conversation.close_deadline_at = add_open_time(now, AUTO_CLOSE_AFTER)
    ticket = conversation.ticket
    ticket.estado = "por_validar"
    # 'pendiente_creador' solo cuando de verdad falta la sucursal.
    ticket.estado_cierre = "pendiente_creador" if access.is_support else None
    ticket.fecha_finalizado = now
    _add_system_message(conversation, event, now, side=access.side)
    db.session.commit()
    return conversation


def _require_pending_for(conversation, access: SupportChatAccess) -> None:
    _require_open(conversation)
    if conversation_state(conversation) != STATE_PENDING_CLOSE:
        raise SupportChatConflictError("Ya no hay un cierre por confirmar.")
    if conversation.close_requested_side == access.side:
        raise SupportChatConflictError("Falta la confirmación de la otra parte.")


def _finish(conversation, *, result: str, unconfirmed_side: str | None, now: datetime) -> None:
    ticket = conversation.ticket
    ticket.estado = "finalizado"
    ticket.estado_cierre = None
    ticket.motivo_rechazo_cierre = None
    conversation.closed_at = now
    conversation.close_result = result
    conversation.unconfirmed_side = unconfirmed_side
    _clear_close_request(conversation)


def confirm_close(user, access: SupportChatAccess, conversation_id: int, payload: dict):
    conversation = _get_conversation(access, conversation_id, lock=True)
    _require_pending_for(conversation, access)
    now = _now()
    if access.is_support:
        detail = _apply_resolution(conversation, payload)
        _start_work(conversation, user, now)
        _mark_first_reply(conversation, now)
        # _start_work solo cambia tickets abiertos; el cierre queda abajo.
        _add_system_message(conversation, f"Sistemas confirmó {detail}", now)
        db.session.flush()
    _finish(conversation, result=SupportCloseResult.CONFIRMED, unconfirmed_side=None, now=now)
    _add_system_message(conversation, "Cerrado y confirmado por ambas partes", now)
    db.session.commit()
    return conversation


def reject_close(user, access: SupportChatAccess, conversation_id: int, payload: dict):
    conversation = _get_conversation(access, conversation_id, lock=True)
    _require_pending_for(conversation, access)
    label = _author_label(
        user, access, conversation.sucursal.sucursal, payload.get("author_name"),
    )
    now = _now()
    _reopen(conversation)
    _add_system_message(
        conversation, f"{label} indicó que sigue el problema", now, side=access.side,
    )
    db.session.commit()
    return conversation


# ─── Cierre automático ───────────────────────────────────────

def _use_suggestion_on_auto_close(conversation) -> None:
    """Deja la categoría sugerida, marcada para que Sistemas la revise."""
    suggestion = conversation.suggested_classification_id
    if (
        suggestion is None
        or conversation.classification_status != SupportClassificationStatus.PENDING
    ):
        return
    option = db.session.get(CatalogoClasificacion, suggestion)
    # Pudo desactivarse del catálogo después de sugerirla.
    if option is not None and option.activo:
        _assign_classification(conversation.ticket, suggestion)
        conversation.classification_status = SupportClassificationStatus.SUGGESTED


def close_expired_conversations(*, now: datetime | None = None, limit: int = 100) -> int:
    """Cierra lo que nadie confirmó a tiempo. Una transacción por conversación."""
    now = now or _now()
    ids = [row.id for row in (
        db.session.query(SupportConversationORM.id)
        .join(Ticket, Ticket.id == SupportConversationORM.ticket_id)
        .filter(
            SupportConversationORM.close_deadline_at <= now,
            Ticket.estado == "por_validar",
        )
        .order_by(SupportConversationORM.close_deadline_at)
        .limit(limit)
    )]
    db.session.rollback()

    closed = 0
    for conversation_id in ids:
        conversation = (
            SupportConversationORM.query
            .filter(SupportConversationORM.id == conversation_id)
            .populate_existing()
            .with_for_update(skip_locked=True)
            .first()
        )
        if conversation is None:
            db.session.rollback()
            continue
        db.session.refresh(conversation.ticket, with_for_update=True)
        # Alguien pudo contestar entre la búsqueda y el bloqueo.
        if (
            conversation_state(conversation) != STATE_PENDING_CLOSE
            or conversation.close_deadline_at > now
        ):
            db.session.rollback()
            continue
        _use_suggestion_on_auto_close(conversation)
        missing = _other_side(conversation.close_requested_side)
        name = _side_label(missing, conversation.sucursal.sucursal)
        _finish(
            conversation, result=SupportCloseResult.AUTO, unconfirmed_side=missing, now=now,
        )
        _add_system_message(
            conversation, f"Cerrado automáticamente. Sin confirmación de {name}", now,
        )
        db.session.commit()
        closed += 1
    return closed
