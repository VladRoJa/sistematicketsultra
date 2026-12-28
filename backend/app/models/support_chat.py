"""Chat con Sistemas: cada conversación es un ticket atendido por mensajes."""
from __future__ import annotations

from datetime import datetime, timezone

from app.extensions import db


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SupportSide:
    BRANCH = "BRANCH"
    SUPPORT = "SUPPORT"


class SupportCloseResult:
    CONFIRMED = "CONFIRMED"
    AUTO = "AUTO"


class SupportClassificationStatus:
    PENDING = "PENDING"
    # Tomada de la sugerencia al cerrarse solo; falta que Sistemas la revise.
    SUGGESTED = "SUGGESTED"
    CONFIRMED = "CONFIRMED"
    NOT_SUPPORT = "NOT_SUPPORT"

    INCOMPLETE = (PENDING, SUGGESTED)


class SupportMessageKind:
    USER = "USER"
    SYSTEM = "SYSTEM"


class SupportConversationORM(db.Model):
    __tablename__ = "support_conversations"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    # RESTRICT: el texto del soporte se conserva aunque alguien intente borrar el ticket.
    ticket_id = db.Column(
        db.Integer, db.ForeignKey("tickets.id", ondelete="RESTRICT"),
        nullable=False, unique=True,
    )
    sucursal_id = db.Column(
        db.Integer, db.ForeignKey("sucursales.sucursal_id", ondelete="RESTRICT"),
        nullable=False,
    )
    opened_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False,
    )
    # Reintentar el envío por mala conexión no debe crear dos tickets.
    client_id = db.Column(db.String(64), nullable=False)
    subject = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    last_activity_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)
    first_support_reply_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Solicitud de cierre vigente. Todo queda en NULL cuando no hay ninguna.
    close_requested_side = db.Column(db.String(10), nullable=True)
    close_requested_at = db.Column(db.DateTime(timezone=True), nullable=True)
    close_deadline_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Segundo aviso a Sistemas porque nadie lo tomó; se manda una vez.
    unattended_alert_at = db.Column(db.DateTime(timezone=True), nullable=True)
    closed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    close_result = db.Column(db.String(12), nullable=True)
    unconfirmed_side = db.Column(db.String(10), nullable=True)

    # La sugerencia original no se cambia: comparada con la elegida mide el acierto.
    suggested_classification_id = db.Column(
        db.Integer,
        db.ForeignKey(
            "catalogo_clasificacion.id", ondelete="SET NULL",
            name="fk_support_conversations_suggested_classification",
        ),
        nullable=True,
    )
    classification_status = db.Column(
        db.String(12), nullable=False, default=SupportClassificationStatus.PENDING,
        server_default=SupportClassificationStatus.PENDING,
    )

    ticket = db.relationship("Ticket")
    sucursal = db.relationship("Sucursal")
    messages = db.relationship(
        "SupportMessageORM", back_populates="conversation", lazy="select",
        order_by="SupportMessageORM.id",
    )

    __table_args__ = (
        db.UniqueConstraint(
            "opened_by_user_id", "client_id", name="uq_support_conversations_client",
        ),
        db.CheckConstraint(
            "close_requested_side IS NULL OR close_requested_side IN ('BRANCH', 'SUPPORT')",
            name="ck_support_conversations_requested_side",
        ),
        db.CheckConstraint(
            "unconfirmed_side IS NULL OR unconfirmed_side IN ('BRANCH', 'SUPPORT')",
            name="ck_support_conversations_unconfirmed_side",
        ),
        db.CheckConstraint(
            "close_result IS NULL OR close_result IN ('CONFIRMED', 'AUTO')",
            name="ck_support_conversations_close_result",
        ),
        db.CheckConstraint(
            "classification_status IN ('PENDING', 'SUGGESTED', 'CONFIRMED', 'NOT_SUPPORT')",
            name="ck_support_conversations_classification_status",
        ),
        db.CheckConstraint(
            "(close_requested_side IS NULL) = (close_deadline_at IS NULL) "
            "AND (close_requested_side IS NULL) = (close_requested_at IS NULL)",
            name="ck_support_conversations_close_request_complete",
        ),
        db.Index("ix_support_conversations_branch_activity", "sucursal_id", "last_activity_at"),
        db.Index("ix_support_conversations_deadline", "close_deadline_at"),
    )


class SupportMessageORM(db.Model):
    __tablename__ = "support_messages"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    conversation_id = db.Column(
        db.BigInteger, db.ForeignKey("support_conversations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    kind = db.Column(db.String(10), nullable=False)
    side = db.Column(db.String(10), nullable=True)
    author_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True,
    )
    # Nombre tal como se veía al escribir: un apodo futuro no reescribe el pasado.
    author_label = db.Column(db.String(200), nullable=True)
    body = db.Column(db.Text, nullable=False)
    client_id = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)

    conversation = db.relationship("SupportConversationORM", back_populates="messages")

    __table_args__ = (
        db.UniqueConstraint(
            "conversation_id", "client_id", name="uq_support_messages_client",
        ),
        db.CheckConstraint("kind IN ('USER', 'SYSTEM')", name="ck_support_messages_kind"),
        db.CheckConstraint(
            "kind = 'SYSTEM' OR (side IN ('BRANCH', 'SUPPORT') "
            "AND author_user_id IS NOT NULL AND author_label IS NOT NULL)",
            name="ck_support_messages_user_author",
        ),
        db.CheckConstraint("length(trim(body)) > 0", name="ck_support_messages_body"),
        db.Index("ix_support_messages_conversation_id_id", "conversation_id", "id"),
    )


class SupportReadMarkORM(db.Model):
    """Hasta qué mensaje leyó cada cuenta. Solo sirve para los avisos."""
    __tablename__ = "support_read_marks"

    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True,
    )
    conversation_id = db.Column(
        db.BigInteger, db.ForeignKey("support_conversations.id", ondelete="CASCADE"),
        primary_key=True, autoincrement=False,
    )
    last_read_message_id = db.Column(db.BigInteger, nullable=False)


class SupportPushDeviceORM(db.Model):
    """Navegador o celular que pidió avisos. El endpoint lo asigna Google, Apple, etc."""
    __tablename__ = "support_push_devices"

    id = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
    )
    endpoint = db.Column(db.Text, nullable=False)
    p256dh = db.Column(db.String(120), nullable=False)
    auth = db.Column(db.String(40), nullable=False)
    # Último mensaje avisado en este equipo; un envío fallido no lo avanza.
    last_message_id = db.Column(db.BigInteger, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utc_now)

    __table_args__ = (
        db.UniqueConstraint("endpoint", name="uq_support_push_devices_endpoint"),
        db.Index("ix_support_push_devices_user_id", "user_id"),
    )
