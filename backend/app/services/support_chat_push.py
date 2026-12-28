"""Avisos del chat al celular o a la computadora, aunque la suite esté cerrada."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from flask import current_app
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert

from app.extensions import db
from app.models.support_chat import (
    SupportConversationORM,
    SupportMessageORM,
    SupportPushDeviceORM,
)
from app.models.ticket_model import Ticket
from app.models.user_model import UserORM
from app.services.support_chat_service import SupportChatError, list_unread
from app.utils import web_push
from app.utils.support_chat_access import enabled_branch_ids, get_support_chat_access


LOGGER = logging.getLogger(__name__)

UNATTENDED_AFTER = timedelta(minutes=5)
# Si el proceso estuvo detenido, lo viejo ya no se avisa como urgente.
UNATTENDED_LIMIT = timedelta(hours=1)
# Un mensaje puede tardar en guardarse después de otro con número mayor.
SETTLE_TIME = timedelta(seconds=2)
PUSH_TTL_SECONDS = 4 * 60 * 60


def get_push_key() -> web_push.PushKey | None:
    """None = avisos apagados. Una llave mal escrita no debe tirar el chat."""
    value = current_app.config.get("SUPPORT_CHAT_PUSH_PRIVATE_KEY") or ""
    if not value:
        return None
    try:
        return web_push.load_push_key(value)
    except ValueError:
        LOGGER.error("SUPPORT_CHAT_PUSH_PRIVATE_KEY no es válida: avisos apagados.")
        return None


def _send(device, key, *, title: str, body: str, conversation_id: int | None) -> None:
    topic = f"chat-{conversation_id}" if conversation_id else "chat-listo"
    web_push.send(
        device,
        {"title": title, "body": body, "conversation_id": conversation_id, "tag": topic},
        key=key, contact=current_app.config["SUPPORT_CHAT_PUSH_CONTACT"],
        ttl=PUSH_TTL_SECONDS, topic=topic,
    )


def register_device(user, payload: dict) -> bool:
    """Guarda el equipo. Con ``confirm`` manda un aviso de prueba y dice si salió."""
    key = get_push_key()
    if key is None:
        raise SupportChatError("Los avisos no están activados en la suite.")
    endpoint, p256dh, auth = (payload.get(name) for name in ("endpoint", "p256dh", "auth"))
    if not web_push.is_valid_device(endpoint, p256dh, auth):
        raise SupportChatError("Este navegador no se pudo registrar para recibir avisos.")

    last = db.session.query(func.coalesce(func.max(SupportMessageORM.id), 0)).scalar()
    statement = insert(SupportPushDeviceORM).values(
        user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=auth,
        last_message_id=last, created_at=datetime.now(timezone.utc),
    )
    # Mismo equipo con otra cuenta: los avisos son de quien entró al último.
    db.session.execute(statement.on_conflict_do_update(
        index_elements=["endpoint"],
        set_={
            "user_id": statement.excluded.user_id,
            "p256dh": statement.excluded.p256dh, "auth": statement.excluded.auth,
            "last_message_id": db.case(
                (SupportPushDeviceORM.user_id == user.id, SupportPushDeviceORM.last_message_id),
                else_=statement.excluded.last_message_id,
            ),
        },
    ))
    db.session.commit()
    if payload.get("confirm") is not True:
        return True
    device = SupportPushDeviceORM.query.filter_by(endpoint=endpoint).one()
    try:
        _send(
            device, key, title="Avisos activados",
            body="Aquí te llegarán los mensajes del chat con Sistemas.", conversation_id=None,
        )
    except (web_push.DeviceGoneError, web_push.PushDeliveryError) as exc:
        LOGGER.warning("No salió el aviso de prueba del chat: %s", exc or "equipo dado de baja")
        return False
    return True


def remove_device(user, payload: dict) -> None:
    SupportPushDeviceORM.query.filter_by(
        user_id=user.id, endpoint=str(payload.get("endpoint") or ""),
    ).delete()
    db.session.commit()


def _devices_with_access():
    """Equipos cuyo usuario todavía puede ver el chat."""
    rows = (
        db.session.query(SupportPushDeviceORM, UserORM)
        .join(UserORM, UserORM.id == SupportPushDeviceORM.user_id)
        .order_by(SupportPushDeviceORM.id)
        .all()
    )
    for device, user in rows:
        access = get_support_chat_access(user)
        if access is not None:
            yield device, user, access


def _deliver(device, key, **notice) -> bool:
    try:
        _send(device, key, **notice)
        return True
    except web_push.DeviceGoneError:
        db.session.delete(device)
        db.session.commit()
    except web_push.PushDeliveryError as exc:
        LOGGER.warning("Aviso del chat sin entregar, equipo=%s: %s", device.id, exc)
    return False


def send_new_message_alerts(key: web_push.PushKey, *, now: datetime | None = None) -> int:
    """Avisa lo que cada cuenta no ha leído. Lo que falla se intenta en la siguiente vuelta."""
    settled = (now or datetime.now(timezone.utc)) - SETTLE_TIME
    newest = db.session.query(func.max(SupportMessageORM.id)).filter(
        SupportMessageORM.created_at <= settled,
    ).scalar()
    if newest is None:
        return 0
    sent = 0
    for device, user, access in list(_devices_with_access()):
        if device.last_message_id >= newest:
            continue
        rows = [
            row for row in list_unread(user, access)
            if device.last_message_id < row["last_message_id"] <= newest
        ]
        for row in reversed(rows):
            title = "Mensaje nuevo" if row["count"] == 1 else f"{row['count']} mensajes sin leer"
            if not _deliver(
                device, key, title=f"{row['branch_name']} · {title}", body=row["subject"],
                conversation_id=row["conversation_id"],
            ):
                break
            device.last_message_id = row["last_message_id"]
            db.session.commit()
            sent += 1
        else:
            device.last_message_id = newest
            db.session.commit()
    return sent


def send_unattended_alerts(key: web_push.PushKey, *, now: datetime | None = None) -> int:
    """Segundo aviso a todo Sistemas, una sola vez, si nadie ha tomado el asunto."""
    now = now or datetime.now(timezone.utc)
    rows = (
        SupportConversationORM.query
        .join(Ticket, Ticket.id == SupportConversationORM.ticket_id)
        .filter(
            SupportConversationORM.sucursal_id.in_(enabled_branch_ids()),
            SupportConversationORM.unattended_alert_at.is_(None),
            SupportConversationORM.created_at <= now - UNATTENDED_AFTER,
            SupportConversationORM.created_at > now - UNATTENDED_LIMIT,
            Ticket.estado == "abierto",
            func.coalesce(Ticket.asignado_a, "") == "",
        )
        .order_by(SupportConversationORM.id)
        .all()
    )
    for conversation in rows:
        notice = {
            "title": f"Sin atender · {conversation.sucursal.sucursal}",
            "body": conversation.subject, "conversation_id": conversation.id,
        }
        # Se marca antes: repetirlo cada vuelta sería peor que perder uno.
        conversation.unattended_alert_at = now
        db.session.commit()
        for device, _user, access in list(_devices_with_access()):
            if access.is_support:
                _deliver(device, key, **notice)
    return len(rows)
