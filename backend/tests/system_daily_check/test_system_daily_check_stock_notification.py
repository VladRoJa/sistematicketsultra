from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from app.services import system_daily_check_stock_notification as notifications
from app.utils.email_sender import EmailDeliveryUncertain


def _check(status):
    return SimpleNamespace(
        id=42, sucursal=SimpleNamespace(sucursal="Club <Norte>"),
        business_date=date(2026, 12, 14),
        fingerprint_reader_stock=0, keyboard_rubber_stock=1,
        stock_alert_status=status,
    )


@pytest.mark.parametrize("error,expected", [
    (None, "SENT"), (RuntimeError("SMTP"), "FAILED"),
    (EmailDeliveryUncertain("SMTP"), "UNCERTAIN"),
])
def test_delivery_once_and_status(monkeypatch, error, expected):
    send = Mock(side_effect=error)
    session = Mock()
    monkeypatch.setattr(notifications, "send_email_html", send)
    monkeypatch.setattr(notifications, "db", SimpleNamespace(session=session))
    check = _check("PENDING")
    with Flask(__name__).app_context():
        notifications.deliver_stock_alert(check)
        notifications.deliver_stock_alert(check)
    assert check.stock_alert_status == expected
    send.assert_called_once()
    assert send.call_args.args[0] == ["coordinadorsoporte@ultragimnasios.com"]
    assert "Club &lt;Norte&gt;" in send.call_args.args[2]
    assert "<td>0</td><td>2</td>" in send.call_args.args[2]
    assert "<td>1</td><td>1</td>" in send.call_args.args[2]
    session.commit.assert_called_once()


def test_no_delivery_for_adequate_stock(monkeypatch):
    send = Mock()
    monkeypatch.setattr(notifications, "send_email_html", send)
    notifications.deliver_stock_alert(_check(None))
    send.assert_not_called()
