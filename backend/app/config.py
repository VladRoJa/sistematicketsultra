# backend\app\config.py

from datetime import timedelta
import os

from dotenv import load_dotenv


# Cargar .env automáticamente según APP_ENV
APP_ENV = os.getenv("APP_ENV", "local")
ENV_FILE = ".env.local" if APP_ENV == "local" else ".env.docker"
load_dotenv(ENV_FILE)


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"❌ La variable de entorno {name} no está definida. Deteniendo la app."
        )
    return value


class Config:
    TRACK_EQUIVALENT_HISTORY_ENABLED = (
        os.getenv("TRACK_EQUIVALENT_HISTORY_ENABLED", "false").strip().lower() == "true"
    )
    # Explicit rollout gate; OFF by default even when background dispatch is configured.
    CAMPAIGN_V2_BACKGROUND_DISPATCH_WORKER_READY = (
        os.getenv("CAMPAIGN_V2_BACKGROUND_DISPATCH_WORKER_READY", "false").strip().lower() == "true"
    )

    # Issue 1129 M1b: no background jobs can be enqueued by default.
    # Do not activate before the worker and PostgreSQL security gates are approved.
    CAMPAIGN_V2_BACKGROUND_DISPATCH_ENABLED = (
        os.getenv("CAMPAIGN_V2_BACKGROUND_DISPATCH_ENABLED", "false").strip().lower() == "true"
    )
    # Seguridad
    SECRET_KEY = _require_env("SECRET_KEY")
    JWT_SECRET_KEY = _require_env("JWT_SECRET_KEY")

    # JWT
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(minutes=45)
    JWT_TOKEN_LOCATION = ["headers"]
    JWT_HEADER_NAME = "Authorization"
    JWT_HEADER_TYPE = "Bearer"
    JWT_VERIFY_EXPIRATION = True
    # Opt-in rollout: never write refresh sessions before migration is applied.
    AUTH_REFRESH_ENABLED = os.getenv(
        "AUTH_REFRESH_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}
    AUTH_REFRESH_IDLE_MINUTES = 45
    AUTH_REFRESH_ABSOLUTE_HOURS = 12
    AUTH_REFRESH_COOKIE_NAME = "suite_refresh"


    # M4: recepción individual inactiva hasta migración y QA del modal.
    TICKETS_TAPIZADO_RECEPCION_ENABLED = os.getenv(
        "TICKETS_TAPIZADO_RECEPCION_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}

    # M2: nuevas escrituras de tapizado desactivadas hasta QA M3.
    TICKETS_TAPIZADO_MULTI_ENABLED = os.getenv(
        "TICKETS_TAPIZADO_MULTI_ENABLED", "false"
    ).strip().lower() in {"1", "true", "yes", "on"}

    # Solo tras revisión de grants existentes: habilita el check Track.read
    # como autorización HTTP real. Apagado por defecto en todos los entornos.
    PERMISSIONS_TRACK_READ_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TRACK_READ_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Aperturas: mismo modelo de checks; comentario/admin son independientes.
    PERMISSIONS_OPENINGS_READ_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_OPENINGS_READ_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Comentarios de Aperturas: acción de escritura, independiente de lectura.
    PERMISSIONS_OPENINGS_COMMENT_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_OPENINGS_COMMENT_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Gestión de Aperturas: control independiente de lectura y comentarios.
    PERMISSIONS_OPENINGS_MANAGE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_OPENINGS_MANAGE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Tickets: veto opcional de creación, jamás bypass de sucursal/flujo.
    PERMISSIONS_TICKETS_CREATE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TICKETS_CREATE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Cambio de estado Tickets: flag seguro OFF, no evita validaciones del recurso.
    PERMISSIONS_TICKETS_UPDATE_STATUS_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TICKETS_UPDATE_STATUS_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Notificar: veto opcional antes de correo/WhatsApp; scope sigue obligatorio.
    PERMISSIONS_TICKETS_NOTIFY_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TICKETS_NOTIFY_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Edición de metadatos/compromiso Tickets, independiente del estado.
    PERMISSIONS_TICKETS_UPDATE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TICKETS_UPDATE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Cierres: veta solicitar/aceptar/administrativo, no los rechazos.
    PERMISSIONS_TICKETS_CLOSE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_TICKETS_CLOSE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Inventario maestro: veto por acción que no elimina las reglas legacy.
    PERMISSIONS_INVENTORY_MASTER_WRITE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_INVENTORY_MASTER_WRITE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Movimiento de inventario: veto global; la sucursal sigue siendo obligatoria.
    PERMISSIONS_INVENTORY_MOVEMENT_WRITE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_INVENTORY_MOVEMENT_WRITE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Inventario consulta: veto global; no amplía sucursales ni acceso a registros.
    PERMISSIONS_INVENTORY_READ_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_INVENTORY_READ_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # PM lectura: veto adicional sobre las rutas GET, sin ampliar scopes ni rol.
    PERMISSIONS_PM_READ_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PM_READ_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # PM ejecución: veto por acción; no reemplaza scope ni validaciones de bitácora.
    PERMISSIONS_PM_EXECUTE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PM_EXECUTE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # PM validación: veto por acción, sin cambiar sucursales o reglas de validación.
    PERMISSIONS_PM_VALIDATE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PM_VALIDATE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # PM programación: veto global que conserva rol, sucursal y reglas del equipo.
    PERMISSIONS_PM_CONFIGURE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PM_CONFIGURE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Warehouse: vetos por acción, sin crear operadores ni superar capacidades.
    PERMISSIONS_WAREHOUSE_VIEW_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_WAREHOUSE_VIEW_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_WAREHOUSE_UPLOAD_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_WAREHOUSE_UPLOAD_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_WAREHOUSE_CATALOGS_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_WAREHOUSE_CATALOGS_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Warehouse: veto global sobre archivar uploads, además de can_archive.
    PERMISSIONS_WAREHOUSE_ARCHIVE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_WAREHOUSE_ARCHIVE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Planeación Comercial: vetos globales, conserva operador activo y capacidades.
    PERMISSIONS_PLANNING_READ_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_READ_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_PLANNING_EDIT_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_EDIT_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_PLANNING_SUBMIT_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_SUBMIT_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_PLANNING_APPROVE_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_APPROVE_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_PLANNING_PUBLISH_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_PUBLISH_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"
    PERMISSIONS_PLANNING_CONFIGURE_MODEL_GRANTS_ENABLED = os.getenv(
        "PERMISSIONS_PLANNING_CONFIGURE_MODEL_GRANTS_ENABLED", "false"
    ).strip().lower() == "true"

    # Chat con Sistemas: sucursales del piloto, separadas por coma.
    # Vacío = apagado en todas partes. No activar antes de aplicar la migración.
    SUPPORT_CHAT_BRANCH_IDS = os.getenv("SUPPORT_CHAT_BRANCH_IDS", "").strip()
    # Llave privada de los avisos al celular (python -m app.utils.web_push).
    # Vacía = sin avisos. Cambiarla obliga a activar de nuevo cada equipo.
    SUPPORT_CHAT_PUSH_PRIVATE_KEY = os.getenv("SUPPORT_CHAT_PUSH_PRIVATE_KEY", "").strip()
    SUPPORT_CHAT_MEDIA_DIR = os.getenv("SUPPORT_CHAT_MEDIA_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime", "support-chat",
    )
    SUPPORT_CHAT_PUSH_CONTACT = "https://suiteultragym.com"

    # Base de datos
    SQLALCHEMY_DATABASE_URI = os.getenv("SQLALCHEMY_DATABASE_URI")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # CORS
    CORS_ORIGINS = [
        "http://localhost",
        "http://localhost:80",
        "http://localhost:4200",
        "http://127.0.0.1",
        "http://127.0.0.1:80",
        "http://127.0.0.1:4200",
        "https://sistematicketsultra.onrender.com",
        "https://sistematicketsultra-backend.onrender.com",
        "http://184.107.165.75",
        "http://184.107.165.75:80",
        "http://suiteultragym.com",
        "http://www.suiteultragym.com",
        "https://suiteultragym.com",
        "https://www.suiteultragym.com",
        "http://192.168.100.53:4200",
    ]

    # Sesiones
    SESSION_PERMANENT = True
    SESSION_TYPE = "filesystem"
    SESSION_COOKIE_NAME = "session"
    SESSION_COOKIE_SECURE = APP_ENV == "prod"
    SESSION_USE_SIGNER = True
    SESSION_KEY_PREFIX = "flask_session:"
    SESSION_FILE_DIR = "./flask_session"
    SESSION_FILE_THRESHOLD = 100
    SESSION_FILE_MODE = 0o600

    # Storage / Subida de archivos
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")
    LOCAL_UPLOAD_DIR = os.getenv(
        "LOCAL_UPLOAD_DIR",
        "/home/adminrdp/sistematicketsultra/uploads/reportes",
    )
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://184.107.165.75")
    UPLOADS_PUBLIC_PATH = os.getenv("UPLOADS_PUBLIC_PATH", "/uploads/reportes")
    MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", "10"))

    # Campaign V2 provider submit kill switch. Default OFF by contract.
    CAMPAIGN_V2_PROVIDER_SEND_ENABLED = os.getenv(
        "CAMPAIGN_V2_PROVIDER_SEND_ENABLED",
        "false",
    ).strip().lower() in {"1", "true", "yes", "on"}

    # D2c is a separate, explicit operator gate; enabling legacy sends alone
    # never authorizes governed execution. Defaults OFF in every environment.
    CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED = (
        os.getenv("CAMPAIGN_V2_GOVERNED_DISPATCH_ENABLED", "false")
        .strip().lower() == "true"
    )

    # Dedicated integration key for write-capable Campaign V2 broadcasts.
    # No fallback to legacy/static credentials.
    IVENTAS_CAMPAIGN_SEND_API_KEY = os.getenv(
        "IVENTAS_CAMPAIGN_SEND_API_KEY",
        "",
    ).strip()
    IVENTAS_CAMPAIGN_SEND_API_BASE_URL = os.getenv(
        "IVENTAS_CAMPAIGN_SEND_API_BASE_URL",
        "https://rest.iventas.mx",
    ).strip()

    # ──────────────────────────────────────
    # Warehouse / Gasca runtime config
    # ──────────────────────────────────────

    # Estrategia por defecto: single_report interno
    WAREHOUSE_GASCA_SCRIPT_STRATEGY = os.getenv(
        "WAREHOUSE_GASCA_SCRIPT_STRATEGY",
        "auto",
    )

    # Legacy main runner (se conserva por compatibilidad/fallback)
    WAREHOUSE_GASCA_LEGACY_MAIN_MODULE = os.getenv(
        "WAREHOUSE_GASCA_LEGACY_MAIN_MODULE",
        "scripts.gasca_legacy_main",
    )
    WAREHOUSE_GASCA_LEGACY_MAIN_ENTRYPOINT = os.getenv(
        "WAREHOUSE_GASCA_LEGACY_MAIN_ENTRYPOINT",
        "main",
    )

    # Resolución de artifacts por carpeta/prefijo
    WAREHOUSE_GASCA_SCRIPT_RECENT_FILE_LOOKBACK_SECONDS = int(
        os.getenv("WAREHOUSE_GASCA_SCRIPT_RECENT_FILE_LOOKBACK_SECONDS", "3600")
    )

    WAREHOUSE_GASCA_SCRIPT_OUTPUT_DIRS = {
        "reporte_direccion": os.getenv(
            "WAREHOUSE_GASCA_REPORTE_DIRECCION_OUTPUT_DIR",
            "data/direccion_ingresos",
        ),
        "kpi_desempeno": os.getenv(
            "WAREHOUSE_GASCA_KPI_DESEMPENO_OUTPUT_DIR",
            "data/kpi_desempeno",
        ),
        "kpi_ventas_nuevos_socios": os.getenv(
            "WAREHOUSE_GASCA_KPI_VENTAS_NUEVOS_OUTPUT_DIR",
            "data/kpi_ventas_nuevos_socios",
        ),
        "cargos_recurrentes": os.getenv(
            "WAREHOUSE_GASCA_CARGOS_RECURRENTES_OUTPUT_DIR",
            "data/cargos_recurrentes",
        ),
        "venta_total": os.getenv(
            "WAREHOUSE_GASCA_VENTA_TOTAL_OUTPUT_DIR",
            "data/venta_total",
        ),
    }

    WAREHOUSE_GASCA_SCRIPT_FILENAME_PREFIXES = {
        "reporte_direccion": os.getenv(
            "WAREHOUSE_GASCA_REPORTE_DIRECCION_FILENAME_PREFIX",
            "ingresos_",
        ),
        "kpi_desempeno": os.getenv(
            "WAREHOUSE_GASCA_KPI_DESEMPENO_FILENAME_PREFIX",
            "kpi_desempeno_",
        ),
        "kpi_ventas_nuevos_socios": os.getenv(
            "WAREHOUSE_GASCA_KPI_VENTAS_NUEVOS_FILENAME_PREFIX",
            "kpi_ventas_nuevos_socios_",
        ),
        "cargos_recurrentes": os.getenv(
            "WAREHOUSE_GASCA_CARGOS_RECURRENTES_FILENAME_PREFIX",
            "cargos_recurrentes",
        ),
        "venta_total": os.getenv(
            "WAREHOUSE_GASCA_VENTA_TOTAL_FILENAME_PREFIX",
            "venta_total",
        ),
    }

    # Upload documental existente de Warehouse F1
    WAREHOUSE_EXISTING_UPLOAD_SERVICE_MODULE = os.getenv(
        "WAREHOUSE_EXISTING_UPLOAD_SERVICE_MODULE",
        "",
    )
    WAREHOUSE_EXISTING_UPLOAD_SERVICE_ENTRYPOINT = os.getenv(
        "WAREHOUSE_EXISTING_UPLOAD_SERVICE_ENTRYPOINT",
        "",
    )

    WAREHOUSE_INTERNAL_SYSTEM_USER_ID = int(
        os.getenv("WAREHOUSE_INTERNAL_SYSTEM_USER_ID", "0")
    )
