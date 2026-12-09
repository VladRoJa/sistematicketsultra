"""Versioned temporal configuration, preview and atomic audited confirmation."""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_DOWN
import hashlib
import json
import re

from flask import current_app, has_app_context
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from sqlalchemy import update

from app.extensions import db
from app.models.track_equivalent_config import (
    TrackEquivalentStateORM as State, TrackEquivalentAuditORM as Audit,
    TrackEquivalentCategoryORM as Category, TrackEquivalentFactorORM as Factor,
    TrackEquivalentAssignmentORM as Assignment,
)

FLAG = "TRACK_EQUIVALENT_HISTORY_ENABLED"


class StalePreviewError(ValueError):
    pass


def enabled():
    return has_app_context() and str(current_app.config.get(FLAG, False)).lower() == "true"


def presented(value):
    """Only call at the presentation boundary, after all Decimal arithmetic."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_DOWN)) if value is not None else None


def positive_divisor(value):
    if isinstance(value, bool):
        raise ValueError("Divisor inválido.")
    try:
        number = Decimal(str(value))
        if (not number.is_finite() or number <= 0 or number > Decimal("99999999.9999")
                or number != number.quantize(Decimal("0.0001"))):
            raise ValueError("Divisor fuera de rango o precisión (12,4).")
    except (InvalidOperation, TypeError):
        raise ValueError("Divisor inválido.") from None
    return number


def month_start(value):
    try:
        result = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise ValueError("Vigencia inválida; usar YYYY-MM-01.") from None
    if result.day != 1 or result < date(2025, 1, 1):
        raise ValueError("La vigencia debe iniciar el primer día del mes, desde enero 2025.")
    return result


def load_config():
    state = State.query.filter_by(id=1).with_for_update(read=True).populate_existing().one_or_none()
    if state is None:
        raise RuntimeError("Configuración de equivalentes no inicializada.")
    return {
        "version": state.version,
        "categories": [dict(id=r.id, provider=r.provider, key=r.key, name=r.name, active=r.active, estimated=r.estimated)
                       for r in Category.query.order_by(Category.id).all()],
        "factors": [dict(category_id=r.category_id, effective_from=r.effective_from.isoformat(), version=r.version, divisor=str(r.divisor))
                    for r in Factor.query.order_by(Factor.effective_from, Factor.version).all()],
        "assignments": [dict(branch=r.branch, provider=r.provider, category_id=r.category_id, effective_from=r.effective_from.isoformat(), version=r.version)
                        for r in Assignment.query.order_by(Assignment.effective_from, Assignment.version).all()],
    }


def resolve_factor(config, branch, provider, business_date):
    cutoff = business_date.isoformat()
    assignments = [r for r in config["assignments"] if r["branch"] == branch and r["provider"] == provider and r["effective_from"] <= cutoff]
    assignment = max(assignments, key=lambda r: (r["effective_from"], r["version"]), default=None)
    if assignment is None:
        return None
    category = next(c for c in config["categories"] if c["id"] == assignment["category_id"])
    factors = [r for r in config["factors"] if r["category_id"] == category["id"] and r["effective_from"] <= cutoff]
    factor = max(factors, key=lambda r: (r["effective_from"], r["version"]), default=None)
    if factor is None:
        return None
    # Deactivation blocks new assignments, never historical resolution.
    return dict(divisor=Decimal(factor["divisor"]), category=category["name"], category_key=category["key"],
                estimated=category["estimated"], factor_version=factor["version"], assignment_version=assignment["version"])


def propose(config, body, authorized_branches):
    """Pure validation and proposal; no ORM objects are changed by preview."""
    if not isinstance(body, dict):
        raise ValueError("Cambio inválido.")
    operation = body.get("operation")
    required = {"category_create": {"provider", "key", "name"}, "category_update": {"category_id", "name", "active"},
                "factor": {"category_id", "divisor", "effective_from"},
                "assignment": {"category_id", "branches", "effective_from"}}
    if operation not in required or set(body) != required[operation] | {"operation", "reason"}:
        raise ValueError("Campos de cambio inválidos.")
    reason = body.get("reason")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise ValueError("Es obligatorio un motivo (hasta 2000 caracteres).")
    result = deepcopy(config)
    result["version"] += 1
    version = result["version"]
    normalized = dict(body, reason=reason.strip())
    if operation == "category_create":
        if body["provider"] not in {"wellhub", "totalpass"} or not isinstance(body["key"], str) or not re.fullmatch(r"[a-z0-9_]{1,64}", body["key"]):
            raise ValueError("Agregadora o clave inválida.")
        if any(c["provider"] == body["provider"] and c["key"] == body["key"] for c in config["categories"]):
            raise ValueError("La categoría ya existe.")
        cid = max((c["id"] for c in config["categories"]), default=0) + 1
        result["categories"].append(dict(id=cid, provider=body["provider"], key=body["key"], name=body["name"], active=True, estimated=False))
    else:
        if type(body["category_id"]) is not int:
            raise ValueError("Categoría inválida.")
        category = next((c for c in result["categories"] if c["id"] == body["category_id"]), None)
        if category is None:
            raise ValueError("La categoría no existe.")
        if operation == "category_update":
            if type(body["active"]) is not bool:
                raise ValueError("Estado inválido.")
            category.update(name=body["name"], active=body["active"])
        else:
            effective = month_start(body["effective_from"]).isoformat()
            if operation == "factor":
                normalized["divisor"] = str(positive_divisor(body["divisor"]))
                result["factors"].append(dict(category_id=category["id"], effective_from=effective, version=version, divisor=normalized["divisor"]))
            else:
                branches = body["branches"]
                if (not category["active"] or not isinstance(branches, list) or not branches
                        or any(not isinstance(b, str) for b in branches) or len(set(branches)) != len(branches)
                        or not set(branches).issubset(authorized_branches)):
                    raise ValueError("Asignación inválida, duplicada o fuera del catálogo autorizado.")
                normalized["branches"] = sorted(branches)
                result["assignments"].extend(dict(branch=b, provider=category["provider"], category_id=category["id"], effective_from=effective, version=version) for b in sorted(branches))
    if operation in {"category_create", "category_update"}:
        if not isinstance(body["name"], str) or not body["name"].strip() or len(body["name"].strip()) > 120:
            raise ValueError("Nombre de categoría inválido.")
        normalized["name"] = body["name"].strip()
        result["categories"][-1 if operation == "category_create" else result["categories"].index(category)]["name"] = normalized["name"]
    return result, normalized


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _signer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="track-equivalent-preview-v1")


def preview(body, actor_id, authorized_branches):
    from app.warehouse.services.track_equivalent_history_service import preview_impact
    config = load_config()
    proposed, normalized = propose(config, body, authorized_branches)
    impact = preview_impact(config, proposed, authorized_branches)
    payload = dict(actor=actor_id, version=config["version"], change=normalized,
                   scope=sorted(authorized_branches), fingerprint=_digest(impact))
    return dict(version=config["version"], change=normalized, impact=impact,
                token=_signer().dumps(payload), before=config, after=proposed)


def confirm(token, actor_id, authorized_branches):
    try:
        ticket = _signer().loads(token, max_age=1800)
    except (BadSignature, SignatureExpired, TypeError):
        raise StalePreviewError("Vista previa inválida o vencida.") from None
    if ticket["actor"] != actor_id or ticket["scope"] != sorted(authorized_branches):
        raise PermissionError("Vista previa de otro actor o alcance.")
    # CAS locks the singleton until transaction end, serializing every mutation.
    # The audit and revisions commit together; a loser never overwrites a winner.
    changed = db.session.execute(update(State).where(State.id == 1, State.version == ticket["version"]).values(version=ticket["version"] + 1))
    if changed.rowcount != 1:
        db.session.rollback()
        raise StalePreviewError("La configuración cambió. Genera otra vista previa.")
    try:
        config = load_config()
        config["version"] = ticket["version"]
        proposed, normalized = propose(config, ticket["change"], authorized_branches)
        from app.warehouse.services.track_equivalent_history_service import preview_impact
        impact = preview_impact(config, proposed, authorized_branches)
        if _digest(impact) != ticket["fingerprint"]:
            raise StalePreviewError("Las fuentes cambiaron. Genera otra vista previa.")
        version = proposed["version"]
        db.session.add(Audit(version=version, actor_id=actor_id, created_at=datetime.now(timezone.utc),
                             operation=normalized["operation"], reason=normalized["reason"], before_json=config, after_json=proposed))
        db.session.flush()
        if normalized["operation"] == "category_create":
            db.session.add(Category(**proposed["categories"][-1]))
        elif normalized["operation"] == "category_update":
            category = db.session.get(Category, normalized["category_id"])
            category.name, category.active = normalized["name"], normalized["active"]
        elif normalized["operation"] == "factor":
            row = proposed["factors"][-1]
            db.session.add(Factor(**dict(row, effective_from=date.fromisoformat(row["effective_from"]), divisor=Decimal(row["divisor"]))))
        else:
            for row in proposed["assignments"]:
                if row["version"] == version:
                    db.session.add(Assignment(**dict(row, effective_from=date.fromisoformat(row["effective_from"]))))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    # No process cache: every read loads the new version and current sources.
    return dict(version=version)
