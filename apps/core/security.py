"""Secrets helpers: AES-GCM encryption, token generation and hashing.

- Passwords: Django Argon2 hasher (settings.PASSWORD_HASHERS).
- OTPs, reset links, invite tokens, session tokens: stored only as SHA-256 hashes.
- AI keys, Judge0 token, reference solutions, invitation link tokens: AES-GCM with PRAMANIX_MASTER_KEY.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_DEV_KEY = hashlib.sha256(b"pramanix-dev-only-master-key").digest()


def _master_key() -> bytes:
    raw = settings.PRAMANIX_MASTER_KEY
    if not raw:
        if settings.DEBUG:
            return _DEV_KEY
        raise ImproperlyConfigured("PRAMANIX_MASTER_KEY must be set (base64 of 32 bytes)")
    key = base64.b64decode(raw)
    if len(key) != 32:
        raise ImproperlyConfigured("PRAMANIX_MASTER_KEY must decode to 32 bytes")
    return key


def encrypt(plaintext: str | None) -> str:
    """Return 'v1:' + base64(nonce|ciphertext). Empty input stays empty."""
    if not plaintext:
        return ""
    nonce = os.urandom(12)
    ct = AESGCM(_master_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return "v1:" + base64.b64encode(nonce + ct).decode("ascii")


def decrypt(token: str | None) -> str:
    if not token:
        return ""
    if not token.startswith("v1:"):
        raise ValueError("Unknown ciphertext version")
    blob = base64.b64decode(token[3:])
    return AESGCM(_master_key()).decrypt(blob[:12], blob[12:], None).decode("utf-8")


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_otp() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def temp_password() -> str:
    """Readable temporary password that satisfies the ACC-04 policy (10+ chars with a digit)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    body = "".join(secrets.choice(alphabet) for _ in range(10))
    digits = f"{secrets.randbelow(100):02d}"
    return f"{body[:5]}-{body[5:]}{digits}"


def hmac_sign(key: str, message: bytes) -> str:
    return hmac.new(key.encode("utf-8"), message, hashlib.sha256).hexdigest()
