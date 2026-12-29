"""Proceso aparte del chat: manda los avisos y cierra lo que nadie confirmó."""
from __future__ import annotations

import logging
import time

from app import create_app, db
from app.services.support_chat_files import delete_old_files
from app.services.support_chat_push import (
    get_push_key,
    send_new_message_alerts,
    send_unattended_alerts,
)
from app.services.support_chat_service import (
    adopt_tickets_closed_outside,
    close_expired_conversations,
)
from app.utils.support_chat_access import enabled_branch_ids


LOGGER = logging.getLogger(__name__)
POLL_SECONDS = 5
CLOSE_EVERY_SECONDS = 60


def _attempt(step, *args) -> int:
    """Una tarea que falla no detiene a las demás."""
    try:
        return step(*args)
    except Exception:
        LOGGER.exception("Falló una tarea del chat: %s", step.__name__)
        return 0
    finally:
        db.session.remove()


def run_loop() -> None:
    app = create_app()
    with app.app_context():
        push_key = get_push_key()
        LOGGER.info(
            "Proceso del chat iniciado. sucursales=%s avisos=%s",
            sorted(enabled_branch_ids()), "sí" if push_key else "no",
        )
        if enabled_branch_ids():
            adopted = _attempt(adopt_tickets_closed_outside)
            if adopted:
                LOGGER.info("Soportes que se cerraron en Tickets: %s", adopted)
        next_close = 0.0
        while True:
            # Apagado: las tablas pueden no existir todavía, no se consultan.
            if enabled_branch_ids():
                if push_key:
                    sent = _attempt(send_new_message_alerts, push_key)
                    waiting = _attempt(send_unattended_alerts, push_key)
                    if sent or waiting:
                        LOGGER.info(
                            "Avisos enviados. mensajes=%s sin_atender=%s", sent, waiting,
                        )
                if time.monotonic() >= next_close:
                    closed = _attempt(close_expired_conversations)
                    if closed:
                        LOGGER.info("Soportes cerrados sin confirmación: %s", closed)
                    deleted = _attempt(delete_old_files)
                    if deleted:
                        LOGGER.info("Fotos y videos vencidos borrados: %s", deleted)
                    next_close = time.monotonic() + CLOSE_EVERY_SECONDS
            time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_loop()
