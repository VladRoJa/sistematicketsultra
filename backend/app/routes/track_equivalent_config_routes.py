"""All administration, including reads and preview, requires current ADMICORP."""
from flask import Blueprint, current_app, jsonify, request
from flask_jwt_extended import jwt_required
from app.extensions import db
from app.models.track_equivalent_config import TrackEquivalentAuditORM
from app.warehouse.services import track_equivalent_config_service as service
from app.warehouse.services.track_equivalent_access_service import current_track_user, require_equivalent_admin, authorized_catalog

track_equivalent_config_bp = Blueprint("track_equivalent_config", __name__)


@track_equivalent_config_bp.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@track_equivalent_config_bp.get("/capabilities")
@jwt_required()
def capabilities():
    try:
        user = current_track_user()
        can_admin = str(user.username).strip().upper() == "ADMICORP" and str(user.rol).strip().upper() == "ADMINISTRADOR"
        return jsonify(enabled=service.enabled(), can_configure=service.enabled() and can_admin)
    except PermissionError:
        return jsonify(message="No autorizado."), 403


@track_equivalent_config_bp.route("/config", methods=["GET"])
@track_equivalent_config_bp.route("/audit", methods=["GET"])
@track_equivalent_config_bp.route("/preview", methods=["POST"])
@track_equivalent_config_bp.route("/confirm", methods=["POST"])
@jwt_required()
def configuration():
    try:
        actor = require_equivalent_admin()
        if not service.enabled():
            return jsonify(message="Funcionalidad desactivada."), 404
        user = current_track_user()
        catalog = authorized_catalog(user)
        branches = {b.sucursal_canon for b in catalog}
        if request.path.endswith("/config"):
            return jsonify(**service.load_config(), branches=[dict(canon=b.sucursal_canon, label=b.track_label) for b in catalog])
        if request.path.endswith("/audit"):
            # Bounded pagination; no operational edit/delete endpoint exists.
            before = request.args.get("before", type=int)
            query = TrackEquivalentAuditORM.query
            if before is not None:
                query = query.filter(TrackEquivalentAuditORM.version < before)
            rows = query.order_by(TrackEquivalentAuditORM.version.desc()).limit(50).all()
            return jsonify(items=[dict(version=r.version, actor_id=r.actor_id, created_at=r.created_at.isoformat(), operation=r.operation,
                                       reason=r.reason, before=r.before_json, after=r.after_json) for r in rows],
                           next_before=rows[-1].version if len(rows) == 50 else None)
        body = request.get_json(silent=True)
        if request.path.endswith("/preview"):
            return jsonify(service.preview(body, actor, branches))
        if not isinstance(body, dict) or set(body) != {"token", "confirmed"} or body["confirmed"] is not True:
            raise ValueError("Confirmación explícita requerida.")
        return jsonify(service.confirm(body["token"], actor, branches))
    except PermissionError:
        db.session.rollback()
        return jsonify(message="No autorizado."), 403
    except service.StalePreviewError as exc:
        db.session.rollback()
        return jsonify(message=str(exc)), 409
    except ValueError as exc:
        db.session.rollback()
        return jsonify(message=str(exc)), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Track equivalent configuration failed")
        return jsonify(message="No fue posible procesar la configuración."), 500
