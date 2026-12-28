"""Envío de notificaciones web (Web Push) con lo que la suite ya tiene instalado.

Cifrado RFC 8291 (aes128gcm) e identificación VAPID RFC 8292. Google o Apple
entregan el aviso, pero solo el equipo que se registró puede leerlo.

Generar la llave privada del servidor:  python -m app.utils.web_push
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import time
from urllib.parse import urlsplit

import jwt
import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


# El endpoint lo manda el navegador: solo se envía a servicios conocidos, nunca
# a una dirección arbitraria o interna.
PUSH_HOSTS = {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
PUSH_HOST_SUFFIXES = (".push.apple.com", ".notify.windows.com")
MAX_PAYLOAD_BYTES = 3000
RECORD_SIZE = 4096
TOKEN_SECONDS = 12 * 60 * 60
TIMEOUT_SECONDS = 10
CURVE = ec.SECP256R1()


class DeviceGoneError(Exception):
    """El equipo ya no recibe avisos: se desinstaló o quitó el permiso."""


class PushDeliveryError(Exception):
    """No se pudo entregar ahora; se puede reintentar."""


@dataclass(frozen=True)
class PushKey:
    private: ec.EllipticCurvePrivateKey
    public: str


def b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def b64decode(value: str) -> bytes:
    return base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)


def _public_bytes(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
    )


def load_push_key(value: str) -> PushKey:
    raw = b64decode(value)
    if len(raw) != 32:
        raise ValueError("La llave de avisos debe tener 32 bytes.")
    private = ec.derive_private_key(int.from_bytes(raw, "big"), CURVE)
    return PushKey(private, b64encode(_public_bytes(private.public_key())))


def is_valid_device(endpoint, p256dh, auth) -> bool:
    if not all(isinstance(value, str) for value in (endpoint, p256dh, auth)):
        return False
    try:
        parts = urlsplit(endpoint)
        host = parts.hostname or ""
        allowed = host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES)
        if (
            len(endpoint) > 2000 or parts.scheme != "https" or not allowed
            or parts.port not in (None, 443) or parts.username is not None
        ):
            return False
        ec.EllipticCurvePublicKey.from_encoded_point(CURVE, b64decode(p256dh))
        return len(b64decode(auth)) == 16
    except ValueError:
        return False


def _derive(salt: bytes, secret: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def encrypt(payload: bytes, p256dh: str, auth: str, *, _sender=None, _salt=None) -> bytes:
    """``_sender`` y ``_salt`` solo se fijan para comprobar el ejemplo del RFC."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError("El aviso es demasiado largo.")
    sender = _sender or ec.generate_private_key(CURVE)
    salt = _salt or os.urandom(16)
    device_public = b64decode(p256dh)
    sender_public = _public_bytes(sender.public_key())
    shared = sender.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, device_public),
    )
    secret = _derive(
        b64decode(auth), shared, b"WebPush: info\0" + device_public + sender_public, 32,
    )
    key = _derive(salt, secret, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _derive(salt, secret, b"Content-Encoding: nonce\0", 12)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(sender_public)]) + sender_public
    return header + AESGCM(key).encrypt(nonce, payload + b"\x02", None)


def send(device, payload: dict, *, key: PushKey, contact: str, ttl: int, topic: str) -> None:
    """``device`` tiene endpoint, p256dh y auth. ``topic`` reemplaza un aviso no entregado."""
    parts = urlsplit(device.endpoint)
    token = jwt.encode(
        {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int(time.time()) + TOKEN_SECONDS, "sub": contact,
        },
        key.private, algorithm="ES256",
    )
    try:
        response = requests.post(
            device.endpoint,
            data=encrypt(json.dumps(payload).encode(), device.p256dh, device.auth),
            headers={
                "Authorization": f"vapid t={token}, k={key.public}",
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(ttl), "Urgency": "high", "Topic": topic,
            },
            timeout=TIMEOUT_SECONDS, allow_redirects=False,
        )
    except requests.RequestException as exc:
        # Sin la dirección: identifica al equipo y no debe quedar en los registros.
        raise PushDeliveryError(type(exc).__name__) from None
    if response.status_code in (404, 410):
        raise DeviceGoneError
    if not 200 <= response.status_code < 300:
        raise PushDeliveryError(f"HTTP {response.status_code} de {parts.hostname}")


if __name__ == "__main__":
    generated = ec.generate_private_key(CURVE)
    print(b64encode(generated.private_numbers().private_value.to_bytes(32, "big")))
