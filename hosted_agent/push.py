"""Web push: messages that reach a browser or an installed app while it is closed.

The browser's maker passes them on, such as Google for Chrome, but can't read them: each one is encrypted for
the browser that it goes to (RFC 8291), and signed with this service's key (RFC 8292).
"""

import base64
import os
import time
from typing import Annotated
from urllib.parse import urlsplit

import httpx2
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from joserfc import jwt
from joserfc.jwk import ECKey
from pydantic import AfterValidator, BaseModel, Field

from .config import Settings
from .network import PublicOnlyTransport

CURVE = ec.SECP256R1()
ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551
KEEP_SECONDS = 24 * 3600
"""How long the push service keeps a message for a phone that is off."""
GONE = (404, 410)


class PushError(Exception):
    """The message could not be handed over."""


class Gone(PushError):
    """The browser no longer takes messages at this address."""


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(text: str) -> str:
    ec.EllipticCurvePublicKey.from_encoded_point(CURVE, decode(text))
    return text


def _secret(text: str) -> str:
    if len(decode(text)) != 16:
        raise ValueError("It must have 16 bytes")
    return text


class Keys(BaseModel):
    p256dh: Annotated[str, Field(max_length=200), AfterValidator(_point)]
    auth: Annotated[str, Field(max_length=50), AfterValidator(_secret)]


class Address(BaseModel):
    """Where a browser takes messages, as its PushSubscription.toJSON() says."""

    endpoint: str = Field(max_length=1000, pattern=r"^https?://")
    keys: Keys


def _raw(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _derive(secret: bytes, salt: bytes, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def encrypt(
    message: bytes, keys: Keys, salt: bytes | None = None, private: ec.EllipticCurvePrivateKey | None = None
) -> bytes:
    """The body of a push message. `salt` and `private` are random, except in a test."""
    salt = salt or os.urandom(16)
    private = private or ec.generate_private_key(CURVE)
    receiver, sender = decode(keys.p256dh), _raw(private.public_key())
    shared = private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(CURVE, receiver))
    secret = _derive(shared, decode(keys.auth), b"WebPush: info\0" + receiver + sender, 32)
    key = _derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = _derive(secret, salt, b"Content-Encoding: nonce\0", 12)
    header = salt + (4096).to_bytes(4) + bytes([len(sender)]) + sender
    return header + AESGCM(key).encrypt(nonce, message + b"\x02", None)


class PushSender:
    def __init__(self, settings: Settings) -> None:
        # Made from SECRET_KEY, so that there is no other key to set up and keep.
        number = int.from_bytes(_derive(settings.secret_key.encode(), b"", b"web-push", 48))
        private = ec.derive_private_key(number % (ORDER - 1) + 1, CURVE)
        self.key = encode(_raw(private.public_key()))
        """What browsers need to know to take messages from this service."""
        self._signer = ECKey.import_key(
            private.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        # Push services want a contact. They know the address of the site already.
        self._contact = settings.base_url if settings.secure_cookies else "mailto:admin@localhost"
        # A signed-in person chooses the address, so it must not lead into the private network.
        transport = None if settings.allow_private_user_connectors else PublicOnlyTransport()
        self._http = httpx2.AsyncClient(timeout=20, transport=transport)

    async def close(self) -> None:
        await self._http.aclose()

    async def send(self, address: Address, message: bytes, topic: str) -> None:
        """`topic` lets a newer message replace one that still waits for the phone."""
        parts = urlsplit(address.endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int(time.time()) + 12 * 3600,
            "sub": self._contact,
        }
        token = jwt.encode({"alg": "ES256", "typ": "JWT"}, claims, self._signer)
        headers = {
            "Authorization": f"vapid t={token}, k={self.key}",
            "Content-Encoding": "aes128gcm",
            "Content-Type": "application/octet-stream",
            "TTL": str(KEEP_SECONDS),
            "Urgency": "high",  # Android holds back anything else until the phone is used again.
            "Topic": topic,
        }
        try:
            body = encrypt(message, address.keys)
            response = await self._http.post(address.endpoint, content=body, headers=headers)
        except httpx2.HTTPError as exc:
            raise PushError(f"{parts.hostname} can't be reached: {exc or type(exc).__name__}") from None
        if response.status_code in GONE:
            raise Gone(f"{parts.hostname} no longer knows this browser")
        if not response.is_success:
            raise PushError(f"{parts.hostname} answered {response.status_code}: {response.text[:200]}")
