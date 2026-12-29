"""Mandar fotos con un celular sin sesión, escaneando un QR en la computadora.

El código va firmado: vale 10 minutos, para un solo asunto y a nombre de quien
lo generó. Solo permite mandar; no deja leer la conversación.
"""
from __future__ import annotations

import base64

from flask import current_app
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
import qrcode
from qrcode.image.svg import SvgPathImage

from app.models.user_model import UserORM
from app.services import support_chat_files as files
from app.services import support_chat_service as service
from app.utils.support_chat_access import SupportChatAccess, get_support_chat_access


CODE_SECONDS = 10 * 60
MAX_PAGE_LENGTH = 200


class PhoneCodeError(service.SupportChatError):
    status_code = 410


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="support-chat-phone")


def create_code(user, access: SupportChatAccess, conversation_id: int, payload: dict) -> dict:
    page = payload.get("page")
    if (
        not isinstance(page, str) or len(page) > MAX_PAGE_LENGTH
        or not page.startswith(("https://", "http://"))
    ):
        raise service.SupportChatError("Falta la dirección de la página para el celular.")
    conversation = service.require_open_conversation(access, conversation_id)
    name = payload.get("author_name")
    # Falla aquí, en la computadora, y no después en el celular.
    service.author_label(user, access, conversation.sucursal.sucursal, name)
    token = _signer().dumps([conversation.id, user.id, name])
    image = qrcode.make(page + token, image_factory=SvgPathImage, border=2)
    svg = base64.b64encode(image.to_string()).decode("ascii")
    return {"image": f"data:image/svg+xml;base64,{svg}", "expires_in": CODE_SECONDS}


def _open_code(token):
    try:
        conversation_id, user_id, name = _signer().loads(token or "", max_age=CODE_SECONDS)
    except SignatureExpired as exc:
        raise PhoneCodeError("Este código ya venció. Genera otro en la computadora.") from exc
    except BadSignature as exc:
        raise PhoneCodeError("Este código no es válido. Genera otro en la computadora.") from exc
    user = UserORM.get_by_id(user_id)
    access = get_support_chat_access(user)
    if access is None:
        raise PhoneCodeError("Este código ya no es válido.")
    return user, access, conversation_id, name


def get_topic(token) -> dict:
    _user, access, conversation_id, _name = _open_code(token)
    conversation = service.require_open_conversation(access, conversation_id)
    return {"subject": conversation.subject, "branch_name": conversation.sucursal.sucursal}


def post_file(form: dict, stream) -> None:
    user, access, conversation_id, name = _open_code(form.get("token"))
    payload = {
        "text": form.get("text"), "client_id": form.get("client_id"), "author_name": name,
    }
    files.post_file(user, access, conversation_id, payload, stream)
