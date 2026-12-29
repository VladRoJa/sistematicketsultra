from __future__ import annotations

from functools import wraps

from flask import Blueprint, jsonify, request, send_file
from flask_jwt_extended import get_jwt_identity, jwt_required

from app.extensions import db
from app.models.sucursal_model import Sucursal
from app.models.user_model import UserORM
from app.services import support_chat_files as files
from app.services import support_chat_phone as phone
from app.services import support_chat_push as push
from app.services import support_chat_service as service
from app.utils.scope_utils import normalize_role
from app.utils.support_chat_access import ROLE_RECEPTION, get_support_chat_access


support_chat_bp = Blueprint("support_chat", __name__)


@support_chat_bp.errorhandler(service.SupportChatError)
def _handle_chat_error(exc):
    db.session.rollback()
    return jsonify({"mensaje": str(exc)}), exc.status_code


def _with_access(view):
    @wraps(view)
    @jwt_required()
    def wrapper(*args, **kwargs):
        user = UserORM.get_by_id(get_jwt_identity())
        access = get_support_chat_access(user)
        if access is None:
            return jsonify({"mensaje": "No tienes acceso al chat con Sistemas."}), 403
        return view(user, access, *args, **kwargs)
    return wrapper


def _payload() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise service.SupportChatError("El cuerpo de la solicitud no es válido.")
    return data


def _upload():
    upload = request.files.get("file")
    if upload is None:
        raise service.SupportChatError("Falta el archivo.")
    return upload.stream


def _conversation_response(conversation, status: int = 200):
    return jsonify({"conversation": service.serialize_conversation(conversation)}), status


@support_chat_bp.get("/access")
@jwt_required()
def get_access():
    user = UserORM.get_by_id(get_jwt_identity())
    access = get_support_chat_access(user)
    if access is None:
        return jsonify({"allowed": False}), 200
    branch_name = None
    if not access.is_support:
        (branch_id,) = access.branch_ids
        branch = db.session.get(Sucursal, branch_id)
        branch_name = branch.sucursal if branch else None
    push_key = push.get_push_key()
    return jsonify({
        "allowed": True,
        "push_public_key": push_key.public if push_key else None,
        "side": access.side,
        "branch_name": branch_name,
        "username": user.username,
        "name_required": normalize_role(user.rol) == ROLE_RECEPTION,
    }), 200


@support_chat_bp.get("/classifications")
@_with_access
def get_classifications(_user, _access):
    return jsonify({"classifications": service.list_classifications()}), 200


@support_chat_bp.get("/ticket-links")
@jwt_required()
def get_ticket_links():
    # La pantalla de Tickets la consulta con cualquier usuario: sin chat, lista vacía.
    access = get_support_chat_access(UserORM.get_by_id(get_jwt_identity()))
    return jsonify({"links": service.list_ticket_links(access) if access else []}), 200


@support_chat_bp.post("/devices")
@_with_access
def register_device(user, _access):
    return jsonify({"delivered": push.register_device(user, _payload())}), 200


@support_chat_bp.post("/devices/remove")
@_with_access
def remove_device(user, _access):
    push.remove_device(user, _payload())
    return "", 204


@support_chat_bp.get("/unread")
@_with_access
def get_unread(user, access):
    return jsonify({"conversations": service.list_unread(user, access)}), 200


@support_chat_bp.post("/conversations/<int:conversation_id>/read")
@_with_access
def mark_read(user, access, conversation_id):
    service.mark_read(user, access, conversation_id, _payload())
    return "", 204


@support_chat_bp.get("/conversations")
@_with_access
def get_conversations(_user, access):
    status = request.args.get("status", service.FILTER_OPEN)
    if status not in service.FILTERS:
        raise service.SupportChatError(f"status debe ser uno de: {', '.join(service.FILTERS)}.")
    rows = service.list_conversations(access, status=status)
    return jsonify({"conversations": rows}), 200


@support_chat_bp.post("/conversations")
@_with_access
def create_conversation(user, access):
    return _conversation_response(service.create_conversation(user, access, _payload()), 201)


@support_chat_bp.get("/conversations/<int:conversation_id>/messages")
@_with_access
def get_messages(_user, access, conversation_id):
    try:
        after_id = int(request.args.get("after_id", "0"))
    except ValueError as exc:
        raise service.SupportChatError("after_id debe ser un número.") from exc
    return jsonify(service.list_messages(access, conversation_id, after_id=after_id)), 200


@support_chat_bp.post("/conversations/<int:conversation_id>/messages")
@_with_access
def create_message(user, access, conversation_id):
    return _conversation_response(
        service.post_message(user, access, conversation_id, _payload()), 201,
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/files")
@_with_access
def create_file_message(user, access, conversation_id):
    return _conversation_response(
        files.post_file(user, access, conversation_id, request.form.to_dict(), _upload()), 201,
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/phone-code")
@_with_access
def create_phone_code(user, access, conversation_id):
    return jsonify(phone.create_code(user, access, conversation_id, _payload())), 201


# Sin sesión: el celular se identifica con el código del QR.
@support_chat_bp.post("/phone/topic")
def get_phone_topic():
    return jsonify(phone.get_topic(_payload().get("token"))), 200


@support_chat_bp.post("/phone/files")
def create_phone_file():
    phone.post_file(request.form.to_dict(), _upload())
    return "", 204


@support_chat_bp.get("/files/<int:message_id>")
@_with_access
def get_file(_user, access, message_id):
    path, mime_type = files.get_file(access, message_id)
    response = send_file(path, mimetype=mime_type, conditional=True)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store"
    return response


@support_chat_bp.post("/conversations/<int:conversation_id>/take")
@_with_access
def take(user, access, conversation_id):
    return _conversation_response(service.take_conversation(user, access, conversation_id))


@support_chat_bp.post("/conversations/<int:conversation_id>/ticket")
@_with_access
def create_ticket(user, access, conversation_id):
    return _conversation_response(
        service.create_ticket_now(user, access, conversation_id), 201,
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/video-call")
@_with_access
def video_call(user, access, conversation_id):
    return _conversation_response(service.register_video_call(user, access, conversation_id))


@support_chat_bp.post("/conversations/<int:conversation_id>/classify")
@_with_access
def classify(user, access, conversation_id):
    return _conversation_response(
        service.classify_conversation(user, access, conversation_id, _payload()),
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/close")
@_with_access
def close(user, access, conversation_id):
    return _conversation_response(
        service.request_close(user, access, conversation_id, _payload()),
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/close/confirm")
@_with_access
def confirm(user, access, conversation_id):
    return _conversation_response(
        service.confirm_close(user, access, conversation_id, _payload()),
    )


@support_chat_bp.post("/conversations/<int:conversation_id>/close/reject")
@_with_access
def reject(user, access, conversation_id):
    return _conversation_response(
        service.reject_close(user, access, conversation_id, _payload()),
    )
