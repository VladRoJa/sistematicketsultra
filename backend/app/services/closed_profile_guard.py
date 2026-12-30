"""Perfiles cerrados: todo lo que no esté permitido aquí se rechaza."""
from flask import jsonify, request
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from app.models.user_model import UserORM
from app.services.funnel_provider_access import is_funnel_provider, is_original_funnel_request
from app.utils.support_chat_access import is_chat_reception


AUTH_OPERATIONS = frozenset({
    ("POST", "auth.login"),
    ("POST", "auth.refresh_session"),
    ("POST", "auth.revoke_session"),
    ("GET", "auth.session_info"),
})


def register_closed_profile_guard(app):
    @app.before_request
    def restrict_closed_profiles():
        # Login/refresh/logout authenticate independently (password or cookie).
        if (request.method, request.endpoint) in AUTH_OPERATIONS or request.method == "OPTIONS":
            return None
        if not request.headers.get("Authorization"):
            return None  # Existing route authentication still applies.
        verify_jwt_in_request()
        user = UserORM.get_by_id(get_jwt_identity())
        if user is None:
            return jsonify({"message": "Usuario no encontrado."}), 403
        if is_funnel_provider(user) and not is_original_funnel_request():
            return jsonify({"message": "Perfil autorizado únicamente para Funnel Original."}), 403
        if is_chat_reception(user) and request.blueprint != "support_chat":
            return jsonify({"message": "Perfil autorizado únicamente para el chat con Sistemas."}), 403
        return None
