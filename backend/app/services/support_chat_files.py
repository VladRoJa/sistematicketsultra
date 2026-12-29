"""Fotos y videos del chat. Se borran 7 días después de cerrar la conversación.

El archivo vive en una carpeta privada del servidor; solo se entrega a quien
puede ver la conversación.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import shutil
from uuid import uuid4

from flask import current_app
from PIL import Image, ImageOps

from app.extensions import db
from app.models.support_chat import (
    SupportAttachmentKind,
    SupportAttachmentORM,
    SupportConversationORM,
    SupportMessageORM,
    SupportState,
)
from app.services import support_chat_service as service
from app.services.support_chat_service import SupportChatError
from app.utils.support_chat_access import SupportChatAccess


LOGGER = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024
MAX_IMAGE_SIDE = 1920
# Un JPEG se reduce al leerlo; los demás formatos se abren completos en memoria.
MAX_PIXELS = 40_000_000
MAX_JPEG_PIXELS = 220_000_000
KEEP_AFTER_CLOSE = timedelta(days=7)
# La base de datos usa el mismo disco: antes de llenarlo se deja de recibir.
MIN_FREE_BYTES = 3 * 1024 ** 3

UNSUPPORTED = "Solo se pueden mandar fotos (JPG, PNG, WebP) o videos (MP4, MOV, WebM)."
# Usan el mismo contenedor que MP4, pero son fotos o audio.
NOT_VIDEO_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"M4A "}


def _path(storage_key: str) -> Path:
    return Path(current_app.config["SUPPORT_CHAT_MEDIA_DIR"]) / storage_key


def _video_type(head: bytes) -> tuple[str, str] | None:
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm", "video/webm"
    if head[4:8] == b"ftyp" and head[8:12] not in NOT_VIDEO_BRANDS:
        return (".mov", "video/quicktime") if head[8:12] == b"qt  " else (".mp4", "video/mp4")
    return None


def _write_image(stream, target: Path) -> None:
    """Endereza, reduce y vuelve a guardar: también quita la ubicación del celular."""
    try:
        with Image.open(stream, formats=("JPEG", "PNG", "WEBP")) as image:
            # MPO: el JPEG con datos extra que guardan muchos celulares.
            is_jpeg = image.format in ("JPEG", "MPO")
            limit = MAX_JPEG_PIXELS if is_jpeg else MAX_PIXELS
            if image.width * image.height > limit:
                raise SupportChatError("La foto es demasiado grande.")
            image.draft("RGB", (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            image = ImageOps.exif_transpose(image)
            image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            image = image.convert("RGBA")
            canvas = Image.new("RGB", image.size, "white")
            canvas.paste(image, mask=image.getchannel("A"))
            canvas.save(target, "JPEG", quality=82, optimize=True)
    except SupportChatError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise SupportChatError(UNSUPPORTED) from exc


def _store(stream) -> SupportAttachmentORM:
    size = stream.seek(0, 2)
    stream.seek(0)
    head = stream.read(12)
    stream.seek(0)
    if not size:
        raise SupportChatError("El archivo está vacío.")

    video = _video_type(head)
    limit = MAX_VIDEO_BYTES if video else MAX_IMAGE_BYTES
    if size > limit:
        what = "El video" if video else "La foto"
        raise SupportChatError(f"{what} pesa más de {limit // 1024 ** 2} MB.")

    extension, mime_type = video or (".jpg", "image/jpeg")
    storage_key = f"{uuid4().hex}{extension}"
    target = _path(storage_key)
    target.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(target.parent).free < MIN_FREE_BYTES + size:
        LOGGER.error("Sin espacio para archivos del chat en %s", target.parent)
        raise service.SupportChatUnavailableError(
            "El servidor no tiene espacio para archivos. Avisa a Sistemas por mensaje."
        )
    try:
        if video:
            with target.open("wb") as output:
                shutil.copyfileobj(stream, output)
        else:
            _write_image(stream, target)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return SupportAttachmentORM(
        kind=SupportAttachmentKind.VIDEO if video else SupportAttachmentKind.IMAGE,
        storage_key=storage_key, mime_type=mime_type, size_bytes=target.stat().st_size,
    )


def post_file(user, access: SupportChatAccess, conversation_id: int, payload: dict, stream):
    # Antes de guardar nada: que la conversación sea suya y siga abierta.
    service.require_open_conversation(access, conversation_id)
    attachment = _store(stream)
    storage_key = attachment.storage_key
    saved = False
    try:
        conversation = service.post_message(
            user, access, conversation_id, payload, attachment=attachment,
        )
        # En un reintento el mensaje ya existía y este archivo sobra.
        saved = SupportAttachmentORM.query.filter_by(storage_key=storage_key).count() == 1
        return conversation
    finally:
        if not saved:
            _path(storage_key).unlink(missing_ok=True)


def get_file(access: SupportChatAccess, message_id: int) -> tuple[Path, str]:
    row = (
        SupportAttachmentORM.query
        .join(SupportMessageORM, SupportMessageORM.id == SupportAttachmentORM.message_id)
        .join(SupportConversationORM)
        .filter(
            SupportAttachmentORM.message_id == message_id,
            SupportAttachmentORM.deleted_at.is_(None),
            SupportConversationORM.sucursal_id.in_(access.branch_ids),
        )
        .first()
    )
    if row is None or not _path(row.storage_key).is_file():
        raise service.SupportChatNotFoundError("El archivo ya no está disponible.")
    return _path(row.storage_key), row.mime_type


def delete_old_files(*, now: datetime | None = None, limit: int = 200) -> int:
    now = now or datetime.now(timezone.utc)
    rows = (
        SupportAttachmentORM.query
        .join(SupportMessageORM, SupportMessageORM.id == SupportAttachmentORM.message_id)
        .join(SupportConversationORM)
        .filter(
            SupportAttachmentORM.deleted_at.is_(None),
            SupportConversationORM.state == SupportState.CLOSED,
            SupportConversationORM.closed_at <= now - KEEP_AFTER_CLOSE,
        )
        .order_by(SupportAttachmentORM.message_id)
        .limit(limit)
        .all()
    )
    for row in rows:
        _path(row.storage_key).unlink(missing_ok=True)
        row.deleted_at = now
    db.session.commit()
    return len(rows)
