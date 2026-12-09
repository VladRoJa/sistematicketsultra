"""Server-side identity, Track resource gate and branch scope for this projection."""
from flask_jwt_extended import get_jwt_identity
from app.models.user_model import UserORM
from app.models.warehouse import TrackBranchCatalogORM


def current_track_user():
    from app.routes.track_routes import _require_track_read_role
    _require_track_read_role()
    try:
        user = UserORM.get_by_id(int(get_jwt_identity()))
    except (ValueError, TypeError):
        user = None
    if user is None:
        raise PermissionError("Usuario no autorizado.")
    return user


def require_equivalent_admin():
    from app.warehouse.services.google_ads_m6_manual_preview_service import require_current_admicorp
    current_track_user()
    return require_current_admicorp()


def authorized_catalog(user):
    query = TrackBranchCatalogORM.query.filter_by(is_track_active=True)
    role = str(user.rol).strip().upper()
    if role == "GERENTE":
        query = query.filter(TrackBranchCatalogORM.sucursal_id == user.sucursal_id)
    elif role == "GERENTE_REGIONAL":
        ids = set(user.sucursales_ids or [])
        query = query.filter(TrackBranchCatalogORM.sucursal_id.in_(ids))
    return query.order_by(TrackBranchCatalogORM.display_order).all()
