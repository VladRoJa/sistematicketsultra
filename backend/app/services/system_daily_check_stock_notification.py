"""One stock alert per committed Monday checklist."""
from html import escape

from flask import current_app

from app.extensions import db
from app.utils.email_sender import EmailDeliveryUncertain, send_email_html
from app.services.system_daily_check_service import MIN_SYSTEM_STOCK

RECIPIENT = "coordinadorsoporte@ultragimnasios.com"


def deliver_stock_alert(check):
    if check.stock_alert_status != "PENDING":
        return
    check_id = check.id
    branch = str(check.sucursal.sucursal).replace("\r", " ").replace("\n", " ")
    rows = []
    for label, quantity in (
        ("Lectores de huella", check.fingerprint_reader_stock),
        ("Gomas de teclado", check.keyboard_rubber_stock),
    ):
        rows.append(f"<tr><td>{label}</td><td>{quantity}</td>"
                    f"<td>{max(0, MIN_SYSTEM_STOCK - quantity)}</td></tr>")
    html = (
        f"<p>Sucursal: {escape(branch)}. Fecha: {check.business_date.isoformat()}.</p>"
        "<p>Se detect\u00f3 desabasto de insumos de Sistemas. M\u00ednimo: 2 por insumo.</p>"
        "<table><tr><th>Insumo</th><th>Stock</th><th>Faltantes</th></tr>"
        + "".join(rows) + "</table><p>Favor de gestionar el abastecimiento.</p>"
    )
    try:
        send_email_html(
            [RECIPIENT], f"Alerta de desabasto de Sistemas | {branch}", html,
            message_id=f"<system-stock-{check_id}@ultragimnasios.com>",
        )
        check.stock_alert_status = "SENT"
    except EmailDeliveryUncertain:
        check.stock_alert_status = "UNCERTAIN"
        current_app.logger.exception("Entrega incierta de alerta stock checklist %s", check_id)
    except Exception:
        check.stock_alert_status = "FAILED"
        current_app.logger.exception("Error enviando alerta stock checklist %s", check_id)
    db.session.commit()
