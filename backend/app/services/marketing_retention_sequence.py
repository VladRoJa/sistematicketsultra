"""Pure retention sequence rules; no provider calls or writes."""
from dataclasses import dataclass
from datetime import datetime, timedelta

CAMPAIGN_PREFIX = "PREVENCION DESERCION - "
JOB_KEY = "reports.retention_iventas"
DISPATCH_MANDATE_ACTION = "RETENTION_DISPATCH_MANDATE"
OPERATIONAL_PREVIEW_ACTION = "RETENTION_OPERATIONAL_PREVIEW"
SCHEDULER_BLOCK_ACTION = "RETENTION_SCHEDULER_BLOCK"
# Stage is independent from template version: previous accepted contacts remain valid.
TEMPLATE_NAMES = {i: f"prevencion_desercion_v{i + 4}" for i in range(1, 5)}
STAGE_BY_TEMPLATE = {
    **{f"prevencion_desercion_v{i}": i for i in range(1, 5)},
    **{name: stage for stage, name in TEMPLATE_NAMES.items()},
}
COOLDOWN = timedelta(days=30)
MESSAGES = {
    1: '\xa1Hola, Ana! \U0001f4aa\n\nYa diste el primer paso al inscribirte. Ahora toca cumplir con ese compromiso que hiciste contigo.\n\nNo dejes que la falta de entrenamiento te aleje de tus objetivos.\n\n\U0001f525 \xa1Rompe la racha de inactividad!\n\nTe esperamos HOY en Ultra Gym Mexicali Centro. \xa1Retoma tu entrenamiento!\n\n\xbfAceptas el reto? Responde HOY ENTRENO.',
    2: '\xa1Ana, es momento de volver! \U0001f525\n\nTus objetivos no se van a cumplir solos. Cada entrenamiento cuenta y seguir posponi\xe9ndolo te aleja de lo que quieres conseguir.\n\nNo esperes al lunes ni al pr\xf3ximo mes.\n\n\U0001f4aa Prepara tu ropa deportiva y ven HOY a Ultra Gym Mexicali Centro.\n\n\xbfAceptas el reto? Responde HOY ENTRENO.',
    3: '\xa1Hola, Ana! Recuerda por qu\xe9 empezaste.\n\nTomaste la decisi\xf3n de mejorar tu condici\xf3n f\xedsica. No permitas que esa decisi\xf3n se quede solamente en una intenci\xf3n.\n\nHoy tienes una nueva oportunidad para avanzar.\n\n\U0001f3af Ponte una meta: entrenar al menos 3 veces esta semana.\n\n\xa1Empieza hoy en Ultra Gym Mexicali Centro!\n\n\xbfAceptas el reto? Responde HOY ENTRENO.',
    4: '\xa1Ana, aprovecha tu membres\xeda! \U0001f4aa\n\nYa invertiste en ti. Ahora convierte esa inversi\xf3n en resultados.\n\nDeja de posponer tu regreso y recupera el ritmo de entrenamiento. No necesitas una rutina perfecta, necesitas empezar.\n\n\U0001f525 Tu reto de hoy: llegar a Ultra Gym Mexicali Centro y completar tu entrenamiento.\n\n\xbfAceptas el reto? Responde HOY ENTRENO.',
}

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
            or getattr(child, "template_name", None) in STAGE_BY_TEMPLATE
            or meta.get("template_name_at_freeze") in STAGE_BY_TEMPLATE)
