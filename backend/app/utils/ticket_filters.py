# backend/app/utils/ticket_filters.py
from sqlalchemy import or_, and_, func
from app.models import Ticket
from app.utils.pm_permissions import has_scoped_maintenance_read_grant
from app.utils.tickets_maintenance_permissions import has_assigned_only_maintenance_scope
from app.utils.sucursal_audience import TECHNICAL_SUCURSAL_IDS
from app.utils.maintenance_regional_lead import (
    is_regional_maintenance_lead, regional_maintenance_lead_branches,
)

GERENTE_ROLES = {"GERENTE", "GERENTE_SUCURSAL", "GERENTE_GENERAL", "GERENTE_DEPTO"}

ADMIN_ROLES = {"ADMINISTRADOR", "SUPER_ADMIN", "EDITOR_CORPORATIVO", "LECTOR_GLOBAL"}

TECH_ROLES = {"TECNICO", "SOPORTE", "SOPORTE_SISTEMAS","SR_MANTENIMIENTO"}


def _condicion_creador(user):
    username = (getattr(user, "username", None) or "").strip()

    if not username:
        return None

    return func.lower(Ticket.username) == username.lower()


def _filtrar_scope_o_creador(query, user, *scope_conditions):
    conditions = [condition for condition in scope_conditions if condition is not None]

    creator_condition = _condicion_creador(user)
    if creator_condition is not None:
        conditions.append(creator_condition)

    if not conditions:
        return query.filter(False)

    return query.filter(or_(*conditions))


def _condicion_solo_sucursal(sucursal_id: int):
    return or_(
        Ticket.sucursal_id_destino == int(sucursal_id),
        and_(
            Ticket.sucursal_id_destino.is_(None),
            Ticket.sucursal_id == int(sucursal_id)
        )
    )


def _condicion_multiples_sucursales(sucursales_ids: list[int]):
    ids = [int(x) for x in (sucursales_ids or [])]

    if not ids:
        return None

    return or_(
        Ticket.sucursal_id_destino.in_(ids),
        and_(
            Ticket.sucursal_id_destino.is_(None),
            Ticket.sucursal_id.in_(ids)
        )
    )

def filtrar_tickets_por_usuario(user):
    q = Ticket.query

    rol = (user.rol or "").upper().strip()
    suc = user.sucursal_id
    depto = user.department_id

    # Scope asignado por tabla usuario_sucursal (si existe en el modelo)
    scope = list(getattr(user, "sucursales_ids", None) or [])

    # 1) Admins por rol (ALL)
    if rol in ADMIN_ROLES:
        return q

    # El jefe regional MANTENIMIENTO no es un lector corporativo global.
    # Sus únicas sucursales son las M:N explícitas, intersectadas con la
    # allowlist aprobada; ni sucursal principal 100 ni autoría dan fallback.
    if is_regional_maintenance_lead(user):
        allowed = regional_maintenance_lead_branches(user)
        if not allowed:
            return q.filter(False)
        return q.filter(and_(
            Ticket.departamento_id == 1,
            _condicion_multiples_sucursales(list(allowed)),
        ))

    # Permiso individual de bandeja asignada: no se heredan tickets por
    # departamento, sucursal ni por creador. No afecta al rol completo.
    if has_assigned_only_maintenance_scope(user):
        username = str(getattr(user, "username", "") or "").strip()
        if not username:
            return q.filter(False)
        return q.filter(and_(
            Ticket.departamento_id == 1,
            func.lower(Ticket.asignado_a) == username.lower(),
        ))

    # 2) Gerente regional: SIEMPRE por scope (aunque suc=1000)
    if rol == "GERENTE_REGIONAL":
        if not scope:
            return _filtrar_scope_o_creador(q, user)
        return _filtrar_scope_o_creador(
            q,
            user,
            _condicion_multiples_sucursales(scope),
        )

    # Coordinacion: Mantenimiento asignado con grant individual y
    # solicitudes propias de otros departamentos bajo su identidad actual.
    if rol == "COORDINADOR_MANTENIMIENTO":
        if not has_scoped_maintenance_read_grant(user):
            return q.filter(False)
        physical_branches = [
            branch_id for branch_id in scope
            if int(branch_id) not in TECHNICAL_SUCURSAL_IDS
        ]
        assigned_branches = _condicion_multiples_sucursales(physical_branches)
        if assigned_branches is None:
            return q.filter(False)
        conditions = [and_(
            Ticket.departamento_id == 1,
            assigned_branches,
        )]
        creator = _condicion_creador(user)
        if creator is not None:
            conditions.append(and_(Ticket.departamento_id != 1, creator))
        return q.filter(or_(*conditions))

    # Compras legacy: conserva lectores existentes, con el fallback
    # de creador solo para tickets NO pertenecientes a Mantenimiento.
    if rol == "COMPRAS" and has_scoped_maintenance_read_grant(user):
        conditions = []
        try:
            depto_int = int(depto) if depto is not None else None
        except (TypeError, ValueError):
            depto_int = None

        if depto_int is not None and depto_int != 1:
            conditions.append(Ticket.departamento_id == depto_int)

        creator = _condicion_creador(user)
        if creator is not None:
            conditions.append(and_(Ticket.departamento_id != 1, creator))

        authorized_branches = _condicion_multiples_sucursales(scope)
        if authorized_branches is not None:
            conditions.append(and_(
                Ticket.departamento_id == 1,
                authorized_branches,
            ))

        return q.filter(or_(*conditions)) if conditions else q.filter(False)

    # 3) sucursal_id == 1000 SOLO otorga ALL si el rol realmente es admin/super_admin
    if suc == 1000 and rol in {"ADMINISTRADOR", "SUPER_ADMIN"}:
        return q

    # 4) Técnicos/Soporte con department_id:
    #    - base: SOLO su departamento
    #    - si hay scope: SOLO esas sucursales dentro del depto
    if depto and rol in TECH_ROLES:
        try:
            depto_int = int(depto)
        except Exception:
            return _filtrar_scope_o_creador(q, user)

        if scope:
            return _filtrar_scope_o_creador(
                q,
                user,
                and_(
                    Ticket.departamento_id == depto_int,
                    _condicion_multiples_sucursales(scope),
                ),
            )

        return _filtrar_scope_o_creador(
            q,
            user,
            Ticket.departamento_id == depto_int,
        )

    # 5) Gerentes: por SUCURSAL (1)
    if rol in GERENTE_ROLES:
        if not suc:
            return _filtrar_scope_o_creador(q, user)
        return _filtrar_scope_o_creador(
            q,
            user,
            _condicion_solo_sucursal(suc),
        )

    # 6) Jefaturas / encargados con department_id: por DEPARTAMENTO (todas las sucursales)
    if depto:
        try:
            depto_int = int(depto)
        except Exception:
            return _filtrar_scope_o_creador(q, user)
        return _filtrar_scope_o_creador(
            q,
            user,
            Ticket.departamento_id == depto_int,
        )

    # 7) Operativos: por SUCURSAL
    if suc:
        return _filtrar_scope_o_creador(
            q,
            user,
            _condicion_solo_sucursal(suc),
        )

    # 8) Fallback
    return _filtrar_scope_o_creador(q, user)
