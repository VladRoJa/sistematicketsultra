"""Shared SQL predicates: identified and legacy PIN episodes never coalesce."""
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased
from app.models.warehouse import SociosVencidosCarteraORM


def same_operational_member(left, right):
    return and_(
        left.sucursal_key == right.sucursal_key,
        or_(
            and_(left.id_socio.isnot(None), left.id_socio == right.id_socio),
            and_(left.id_socio.is_(None), right.id_socio.is_(None), left.pin == right.pin),
        ),
    )


def unshadowed_legacy_or_identified():
    """Keep ambiguous PIN-only history stored but out of operational selection.

    A known identity with the same branch/PIN prevents inferring which
    person owns the legacy episode; no historical record is relinked.
    """
    model = SociosVencidosCarteraORM
    known = aliased(model, name="known_member_episode")
    known_exists = select(known.id).where(
        known.sucursal_key == model.sucursal_key,
        known.pin == model.pin,
        known.id_socio.isnot(None),
    ).correlate(model).exists()
    return or_(model.id_socio.isnot(None), ~known_exists)
