# backend\app\__init__.py

from flask import Flask, request
from flask_cors import CORS
from flask_jwt_extended import JWTManager
import logging
import os

from app.config import Config
from app.extensions import db, migrate
from app.routes import auth_bp, ticket_bp, main_bp
from app.routes.inventarios import inventario_bp
from app.routes.inventario_solicitudes_routes import inventario_solicitudes_bp
from app.routes.inventario_levantamientos_routes import inventario_levantamientos_bp
from app.routes.permisos_routes import permisos_bp
from app.routes.departamentos_routes import departamentos_bp
from app.routes.reportes import reportes_bp
from app.routes.sucursales import sucursales_bp
from app.routes.catalogos_routes import catalogos_bp
from app.routes.usuarios_routes import usuarios_bp
from app.routes.formulario_ticket_routes import formulario_ticket_bp
from app.routes.admin_usuarios_routes import admin_usuarios_bp
from app.routes.pm_routes import pm_bp
from app.routes.warehouse_routes import warehouse_bp
from app.routes.warehouse_agregadoras_routes import warehouse_agregadoras_bp
from app.routes.warehouse_internal_jobs import warehouse_internal_jobs_bp
from app.routes.track_routes import track_bp
from app.routes.track_tienda_routes import track_tienda_bp
from app.routes.track_kpi_desempeno_routes import track_kpi_desempeno_bp
from app.routes.track_equivalent_config_routes import track_equivalent_config_bp
from app.routes.track_forecast_routes import track_forecast_bp
from app.routes.warehouse_commercial_routes import warehouse_commercial_bp
from app.routes.planning_targets_routes import planning_targets_bp
from app.routes.internal_documents_routes import internal_documents_bp
from app.track_alerts.routes.track_alert_routes import track_alert_bp
from app.warehouse import register_warehouse_runtime_hooks
from app.routes.openings_routes import openings_bp
from app.routes.openings_lifecycle_routes import openings_lifecycle_bp
from app.routes.permissions_catalog_routes import permissions_catalog_bp
from app.routes.permissions_visual_audit_routes import permissions_visual_audit_bp
from app.routes.permissions_b5_beta_routes import permissions_b5_beta_bp
from app.routes.rpa_gasca_sms_routes import rpa_gasca_sms_bp
from app.routes.routine_control_routes import routine_control_bp
from app.routes.sports_analysis_routes import sports_analysis_bp
from app.routes.marketing_routes import marketing_bp
from app.routes.marketing_campaign_v2_routes import marketing_campaign_v2_bp
from app.routes.marketing_sales_funnel_routes import marketing_sales_funnel_bp
from app.routes.automation_control_routes import automation_control_bp
from app.routes.mantenimiento_equipos_routes import mantenimiento_equipos_bp
from app.routes.contact_center_routes import contact_center_bp
from app.routes.purchase_requisition_routes import purchase_requisition_bp
from app.routes.system_daily_check_routes import system_daily_check_bp
from app.routes.system_daily_check_bi_routes import system_daily_check_bi_bp
from app.routes.google_ads_oauth_routes import google_ads_oauth_bp
from app.routes.google_ads_readonly_routes import google_ads_readonly_bp
from app.routes.google_ads_m6_continuity_routes import google_ads_m6_continuity_bp
from app.maintenance_planner import maintenance_planner_bp
from app.control_center import control_center_bp
from app.routes.support_chat_routes import support_chat_bp
from app.utils.maintenance_ticket_update_guard import (
    register_maintenance_ticket_update_guard,
)
from app.utils.support_chat_ticket_guard import register_support_chat_ticket_guard


def create_app():
    """Inicializa la aplicación principal Flask."""
    app = Flask(__name__)
    app.config.from_object(Config)

    @app.before_request
    def skip_jwt_for_options():
        # Permite todas las preflight sin JWT
        if request.method == 'OPTIONS':
            return '', 204

    # ──────────────────────────────────────
    # Inicializar Extensiones
    # ──────────────────────────────────────
    db.init_app(app)
    migrate.init_app(app, db)
    jwt_manager = JWTManager(app)
    # New access JWTs contain a session ID: revoked sessions become invalid.
    # Legacy JWTs without a session ID retain their existing 45-minute expiry.
    from app.services.auth_refresh_service import is_access_revoked
    jwt_manager.token_in_blocklist_loader(is_access_revoked)
    from app.services.funnel_provider_access import register_funnel_provider_guard
    register_funnel_provider_guard(app)
    register_maintenance_ticket_update_guard(app)
    register_support_chat_ticket_guard(app)

    # ──────────────────────────────────────
    # Runtime hooks internos de Warehouse
    # ──────────────────────────────────────
    register_warehouse_runtime_hooks(app)

    # ──────────────────────────────────────
    # Configuración de CORS
    # ──────────────────────────────────────
    CORS(
        app,
        origins=app.config['CORS_ORIGINS'],
        supports_credentials=True,
        allow_headers=["Content-Type", "Authorization"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )

    # Logging solo en desarrollo
    app_env = os.getenv("APP_ENV", "local")
    if app_env == "local":
        logging.basicConfig(level=logging.INFO)
        logging.info(f"✅ CORS configurado con: {app.config['CORS_ORIGINS']}")

    # ──────────────────────────────────────
    # Registrar Blueprints (todas bajo /api/)
    # ──────────────────────────────────────
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(ticket_bp, url_prefix='/api/tickets')
    app.register_blueprint(main_bp, url_prefix='/api')
    app.register_blueprint(inventario_bp, url_prefix='/api/inventario')
    app.register_blueprint(inventario_solicitudes_bp, url_prefix='/api/inventario/solicitudes')
    app.register_blueprint(inventario_levantamientos_bp, url_prefix='/api/inventario/levantamientos')
    app.register_blueprint(permisos_bp, url_prefix='/api/permisos')
    app.register_blueprint(departamentos_bp, url_prefix='/api/departamentos')
    app.register_blueprint(reportes_bp, url_prefix='/api/reportes')
    app.register_blueprint(sucursales_bp, url_prefix='/api/sucursales')
    app.register_blueprint(catalogos_bp, url_prefix='/api/catalogos')
    app.register_blueprint(usuarios_bp, url_prefix='/api/usuarios')
    app.register_blueprint(formulario_ticket_bp, url_prefix='/api/formulario_ticket')
    app.register_blueprint(admin_usuarios_bp, url_prefix='/api/admin/usuarios')
    app.register_blueprint(pm_bp, url_prefix='/api/pm')
    app.register_blueprint(
        maintenance_planner_bp,
        url_prefix='/api/maintenance-planner',
    )
    app.register_blueprint(warehouse_bp, url_prefix='/api/warehouse')
    app.register_blueprint(warehouse_agregadoras_bp, url_prefix='/api/warehouse')
    app.register_blueprint(
        warehouse_internal_jobs_bp,
        url_prefix="/api/warehouse/internal",
    )
    app.register_blueprint(track_bp, url_prefix='/api/track')
    app.register_blueprint(track_tienda_bp, url_prefix='/api/track')
    app.register_blueprint(track_kpi_desempeno_bp, url_prefix='/api/track/kpi-desempeno')
    app.register_blueprint(track_equivalent_config_bp, url_prefix='/api/track/equivalent-factors')
    app.register_blueprint(track_forecast_bp, url_prefix='/api/track/forecast')
    app.register_blueprint(
        warehouse_commercial_bp,
        url_prefix="/api/warehouse/commercial",
    )
    app.register_blueprint(internal_documents_bp, url_prefix="/api/internal-documents")
    app.register_blueprint(track_alert_bp)
    app.register_blueprint(planning_targets_bp)
    app.register_blueprint(openings_bp, url_prefix="/api/openings")
    app.register_blueprint(openings_lifecycle_bp, url_prefix="/api/openings")
    app.register_blueprint(permissions_catalog_bp, url_prefix="/api/permissions/catalog")
    app.register_blueprint(permissions_visual_audit_bp, url_prefix="/api/permissions/catalog/audit")
    app.register_blueprint(permissions_b5_beta_bp, url_prefix="/api/permissions/catalog")
    app.register_blueprint(rpa_gasca_sms_bp, url_prefix="/api/rpa/gasca-sms")
    app.register_blueprint(routine_control_bp, url_prefix="/api/routine-control")
    app.register_blueprint(sports_analysis_bp, url_prefix="/api/sports-analysis")
    app.register_blueprint(marketing_bp, url_prefix="/api/marketing")
    app.register_blueprint(marketing_campaign_v2_bp, url_prefix="/api/marketing")
    app.register_blueprint(marketing_sales_funnel_bp, url_prefix="/api/marketing")
    app.register_blueprint(automation_control_bp, url_prefix="/api/automation-control")
    app.register_blueprint(
        mantenimiento_equipos_bp,
        url_prefix="/api/mantenimiento-equipos",
    )
    app.register_blueprint(
        contact_center_bp,
        url_prefix="/api/contact-center",
    )
    app.register_blueprint(
        purchase_requisition_bp,
        url_prefix="/api/purchase-requisitions",
    )
    app.register_blueprint(
        system_daily_check_bp,
        url_prefix="/api/system-daily-checks",
    )
    app.register_blueprint(
        system_daily_check_bi_bp,
        url_prefix="/api/system-daily-checks/bi",
    )
    app.register_blueprint(control_center_bp, url_prefix="/api/control")
    app.register_blueprint(support_chat_bp, url_prefix="/api/support-chat")
    app.register_blueprint(
        google_ads_oauth_bp,
        url_prefix="/api/integrations/google-ads/oauth",
    )
    app.register_blueprint(
        google_ads_readonly_bp,
        url_prefix="/api/integrations/google-ads",
    )
    app.register_blueprint(
        google_ads_m6_continuity_bp,
        url_prefix="/api/integrations/google-ads",
    )

    app.config['DEBUG'] = True
    app.config['PROPAGATE_EXCEPTIONS'] = True

    return app
