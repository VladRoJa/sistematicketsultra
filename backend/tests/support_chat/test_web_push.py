from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.utils import web_push


# Ejemplo publicado en el RFC 8291, apéndice A. No son llaves de la suite.
SERVER_KEY = "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"
DEVICE = SimpleNamespace(
    endpoint="https://fcm.googleapis.com/fcm/send/abc",
    p256dh="BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    auth="BTBZMqHH6r4Tts7J_aSIgg",
)
EXPECTED = (
    "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLoc"
    "InmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLV"
    "WGNWQexSgSxsj_Qulcy4a-fN"
)


def test_encryption_matches_the_standard():
    body = web_push.encrypt(
        b"When I grow up, I want to be a watermelon", DEVICE.p256dh, DEVICE.auth,
        _sender=web_push.load_push_key(SERVER_KEY).private,
        _salt=web_push.b64decode("DGv6ra1nlYgDCS1FRnbzlw"),
    )
    assert web_push.b64encode(body) == EXPECTED


@pytest.mark.parametrize("status, error", [
    (201, None), (410, web_push.DeviceGoneError), (404, web_push.DeviceGoneError),
    (302, web_push.PushDeliveryError), (403, web_push.PushDeliveryError),
    (503, web_push.PushDeliveryError),
])
def test_request_is_signed_and_result_is_understood(monkeypatch, status, error):
    key = web_push.load_push_key(SERVER_KEY)
    seen = {}

    def post(url, **options):
        seen.update(options, url=url)
        return SimpleNamespace(status_code=status)

    monkeypatch.setattr(web_push.requests, "post", post)
    arguments = {"key": key, "contact": "https://example.com", "ttl": 60, "topic": "chat-1"}
    if error:
        with pytest.raises(error):
            web_push.send(DEVICE, {"a": 1}, **arguments)
    else:
        web_push.send(DEVICE, {"a": 1}, **arguments)
    token = seen["headers"]["Authorization"].split("t=")[1].split(",")[0]
    claims = jwt.decode(
        token, key.private.public_key(), algorithms=["ES256"],
        audience="https://fcm.googleapis.com",
    )
    assert claims["sub"] == "https://example.com"
    assert seen["allow_redirects"] is False


@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/x", "https://localhost/x", "https://fcm.googleapis.com.evil.com/x",
    "https://evilpush.apple.com.mx/x", "https://fcm.googleapis.com:8443/x",
    "https://a@fcm.googleapis.com/x", "https://[mal", "",
])
def test_only_known_push_services(endpoint):
    assert not web_push.is_valid_device(endpoint, DEVICE.p256dh, DEVICE.auth)


def test_device_keys_are_checked():
    apple = "https://web.push.apple.com/abc"
    assert web_push.is_valid_device(apple, DEVICE.p256dh, DEVICE.auth)
    assert not web_push.is_valid_device(apple, "AAAA", DEVICE.auth)
    assert not web_push.is_valid_device(apple, DEVICE.p256dh, "AAAA")
    assert not web_push.is_valid_device(apple, None, DEVICE.auth)


def test_generated_key_loads():
    private = ec.generate_private_key(web_push.CURVE).private_numbers().private_value
    key = web_push.load_push_key(web_push.b64encode(private.to_bytes(32, "big")))
    assert len(web_push.b64decode(key.public)) == 65
