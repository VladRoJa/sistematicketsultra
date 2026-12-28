"""Proceso aparte que cierra los soportes que nadie confirmó a tiempo."""
from __future__ import annotations

import logging
import os
import time

from app import create_app, db
from app.services.support_chat_service import close_expired_conversations
from app.utils.support_chat_access import enabled_branch_ids


LOGGER = logging.getLogger(__name__)
DEFAULT_POLL_SECONDS = 60


def run_loop() -> None:
    poll_seconds = int(os.getenv("SUPPORT_CHAT_AUTO_CLOSE_POLL_SECONDS", DEFAULT_POLL_SECONDS))
    if poll_seconds <= 0:
        raise ValueError("SUPPORT_CHAT_AUTO_CLOSE_POLL_SECONDS debe ser positivo.")

    app = create_app()
    with app.app_context():
        LOGGER.info(
            "Cierre automático del chat iniciado. sucursales=%s poll=%ss",
            sorted(enabled_branch_ids()), poll_seconds,
        )
        while True:
            try:
                # Apagado: la tabla puede no existir todavía, no se consulta.
                if enabled_branch_ids():
                    closed = close_expired_conversations()
                    if closed:
                        LOGGER.info("Soportes cerrados sin confirmación: %s", closed)
            except Exception:
                LOGGER.exception("Falló el ciclo de cierre automático del chat.")
            finally:
                db.session.remove()
            time.sleep(poll_seconds)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_loop()
