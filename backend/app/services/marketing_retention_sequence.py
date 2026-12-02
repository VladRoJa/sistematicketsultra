"""Pure retention sequence rules; no provider calls or writes."""
from dataclasses import dataclass
from datetime import datetime, timedelta

CAMPAIGN_PREFIX = "PREVENCION DESERCION - "
JOB_KEY = "reports.retention_iventas"
DISPATCH_MANDATE_ACTION = "RETENTION_DISPATCH_MANDATE"
OPERATIONAL_PREVIEW_ACTION = "RETENTION_OPERATIONAL_PREVIEW"
SCHEDULER_BLOCK_ACTION = "RETENTION_SCHEDULER_BLOCK"
TEMPLATE_NAMES = {i: f"prevencion_desercion_v{i}" for i in range(1, 5)}
COOLDOWN = timedelta(days=30)
MESSAGES = {1: '\xa1Hola, Ana! \U0001f4aa\n\nSabemos que a veces la rutina diaria complica encontrar tiempo para entrenar.\n\nNo necesitas empezar de cero, solo dar el siguiente paso. Retoma tus objetivos y sigue construyendo tu mejor versi\xf3n.\n\n\xa1Te esperamos en Ultra Gym Mexicali Centro! Hoy es un buen d\xeda para volver. \U0001f525', 2: '\xa1Hola, Ana! \U0001f64c\n\nLos grandes cambios comienzan con peque\xf1os pasos. No tienes que recuperar todos los entrenamientos que te perdiste; basta con retomar el de hoy.\n\nEn Ultra Gym Mexicali Centro te esperamos para seguir avanzando a tu ritmo. \xa1Hazlo por ti! \U0001f4aa', 3: '\xa1Hola, Ana!\n\nRetomar el entrenamiento puede ser m\xe1s f\xe1cil cuando tienes apoyo. Si necesitas orientaci\xf3n para volver a tu rutina, ac\xe9rcate a nuestros entrenadores.\n\nEn Ultra Gym Mexicali Centro queremos acompa\xf1arte en cada paso de tu progreso. \xa1Vamos juntos! \U0001f4aa', 4: '\xa1Hola, Ana! \u2728\n\nEntrenar es regalarte un momento para ti, liberar el estr\xe9s y recuperar energ\xeda.\n\nDate ese espacio que mereces. En Ultra Gym Mexicali Centro te esperamos para seguir trabajando en tu bienestar. \xa1Hoy es un buen d\xeda para entrenar!'}

@dataclass(frozen=True)
class ContactEvidence:
    batch_id: int
    member_id: str
    phone: str
    stage: int
    status: str
    accepted_at: datetime | None = None
    provider_id: str | None = None


@dataclass(frozen=True)
class Decision:
    reason: str
    stage: int | None = None


def next_contact(*, member_id, phone, history, now):
    """Count only exact accepted prevention contacts, by member across branches.
    A different member using the same phone also observes the cooldown.
    After stage four the sequence cycles to stage one.
    """
    if now.tzinfo is None or now.utcoffset() is None or not member_id or not phone:
        return Decision("INVALID_CONTACT_HISTORY")
    relevant = [r for r in history if r.member_id == member_id or r.phone == phone]
    if any(r.status not in {"SUBMITTED", "NOT_SENT"} for r in relevant):
        return Decision("PREVIOUS_CONTACT_UNRESOLVED")
    accepted = [r for r in relevant if r.status == "SUBMITTED"]
    if any(r.stage not in TEMPLATE_NAMES or not r.provider_id or not r.accepted_at
           or r.accepted_at.tzinfo is None or r.accepted_at.utcoffset() is None
           for r in accepted):
        return Decision("INVALID_CONTACT_HISTORY")
    if len({r.provider_id for r in accepted}) != len(accepted):
        return Decision("DUPLICATE_PROVIDER_EVIDENCE")
    if any(now - r.accepted_at < COOLDOWN for r in accepted):
        return Decision("CONTACT_COOLDOWN_30D")
    own = sorted((r for r in accepted if r.member_id == member_id),
                 key=lambda r: (r.accepted_at, r.batch_id))
    if any(r.stage != i % 4 + 1 for i, r in enumerate(own)):
        return Decision("ROTATION_HISTORY_MISMATCH")
    return Decision("POTENTIAL", len(own) % 4 + 1)


def is_retention_campaign(campaign, child=None):
    meta = (getattr(campaign, "audience_definition_json", None) or {}).get("source_metadata") or {}
    return (meta.get("automation_job") == JOB_KEY
            or str(getattr(campaign, "name", "")).startswith(CAMPAIGN_PREFIX)
            or getattr(child, "template_name", None) in TEMPLATE_NAMES.values()
            or meta.get("template_name_at_freeze") in TEMPLATE_NAMES.values())
