"""Quién participa en el chat con Sistemas y desde qué lado."""
from __future__ import annotations

from dataclasses import dataclass

from flask import current_app

from app.models.departamento_model import Departamento
from app.models.support_chat import SupportSide
from app.utils.scope_utils import ROOT_ADMIN_ROLES, normalize_int, normalize_role
from app.utils.sucursal_audience import TECHNICAL_SUCURSAL_IDS


SUPPORT_ROLES = ROOT_ADMIN_ROLES | {"SISTEMAS"}
# Estos roles existen en varios departamentos: solo cuentan los de Sistemas.
SUPPORT_ROLES_IN_DEPARTMENT = {"TECNICO", "SOPORTE", "SOPORTE_SISTEMAS"}
# Cuenta de recepción que solo entra al chat; ver closed_profile_guard.
ROLE_CHAT_RECEPTION = "RECEPCION_CHAT"
RECEPTION_ROLES = {"RECEPCIONISTA", ROLE_CHAT_RECEPTION}
BRANCH_ROLES = {"GERENTE"} | RECEPTION_ROLES


@dataclass(frozen=True)
class SupportChatAccess:
    side: str
    branch_ids: frozenset[int]

    @property
    def is_support(self) -> bool:
        return self.side == SupportSide.SUPPORT


def is_reception(user) -> bool:
    return normalize_role(getattr(user, "rol", None)) in RECEPTION_ROLES


def is_chat_reception(user) -> bool:
    return normalize_role(getattr(user, "rol", None)) == ROLE_CHAT_RECEPTION


def enabled_branch_ids() -> frozenset[int]:
    """Sucursales con chat. Un valor mal escrito detiene el uso, no se ignora."""
    raw = str(current_app.config.get("SUPPORT_CHAT_BRANCH_IDS") or "")
    ids = frozenset(int(part) for part in raw.split(",") if part.strip())
    if ids & TECHNICAL_SUCURSAL_IDS:
        raise ValueError("SUPPORT_CHAT_BRANCH_IDS solo admite sucursales físicas.")
    return ids


def get_support_department_id() -> int | None:
    row = (
        Departamento.query
        .filter(Departamento.nombre.ilike("sistemas"))
        .order_by(Departamento.id)
        .first()
    )
    return row.id if row else None


def get_support_chat_access(user) -> SupportChatAccess | None:
    if user is None:
        return None
    branches = enabled_branch_ids()
    if not branches:
        return None

    role = normalize_role(user.rol)
    if role in SUPPORT_ROLES:
        return SupportChatAccess(SupportSide.SUPPORT, branches)
    if role in SUPPORT_ROLES_IN_DEPARTMENT:
        department_id = get_support_department_id()
        if department_id is not None and normalize_int(user.department_id) == department_id:
            return SupportChatAccess(SupportSide.SUPPORT, branches)
        return None
    if role in BRANCH_ROLES:
        branch_id = normalize_int(user.sucursal_id)
        if branch_id in branches:
            return SupportChatAccess(SupportSide.BRANCH, frozenset({branch_id}))
    return None
