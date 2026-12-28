"""Un ticket del chat se atiende y se cierra solo desde el chat.

Las rutas de Tickets cambiarían el estado sin avisar en la conversación y
permitirían cerrar sin la confirmación de ambas partes.
"""
from __future__ import annotations

from flask import jsonify, request
from flask_jwt_extended import verify_jwt_in_request

from app.extensions import db
from app.models.support_chat import SupportConversationORM
from app.utils.support_chat_access import enabled_branch_ids


GUARDED_ENDPOINTS = frozenset({
    "tickets.update_ticket_status",
    "tickets.cierre_gerente_desde_cero",
    "tickets.cierre_solicitar",
    "tickets.cierre_rechazar_jefe",
    "tickets.cierre_aceptar_creador",
    "tickets.cierre_rechazar_creador",
})


def register_support_chat_ticket_guard(app) -> None:
    with app.app_context():
        # Una lista mal escrita detiene el arranque, no cada solicitud de Tickets.
        enabled_branch_ids()

    @app.before_request
    def protect_support_chat_ticket():
        if request.method == "OPTIONS" or request.endpoint not in GUARDED_ENDPOINTS:
            return None
        # Con el chat apagado, Tickets vuelve a ser la vía para terminar lo pendiente.
        branches = enabled_branch_ids()
        if not branches:
            return None
        verify_jwt_in_request()
        ticket_id = request.view_args.get("ticket_id", request.view_args.get("id"))
        linked = db.session.query(SupportConversationORM.id).filter(
            SupportConversationORM.ticket_id == ticket_id,
            SupportConversationORM.sucursal_id.in_(branches),
        ).first()
        if linked is None:
            return None
        return jsonify({
            "mensaje": "Este ticket se atiende y se cierra desde el chat con Sistemas.",
        }), 409
