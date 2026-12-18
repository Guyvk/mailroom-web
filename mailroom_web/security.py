"""Key derivation, password encryption, token hashing, CSRF."""

import base64
import hashlib
import hmac
import os
import secrets
import threading
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class DecryptError(Exception):
    pass


def derive_key(secret_key: str, purpose: str) -> bytes:
    """A separate 32-byte key per purpose, from the one configured secret."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=b"mailroom-web-v1",
                info=purpose.encode()).derive(secret_key.encode())


class SecretBox:
    """AES-256-GCM for mailbox passwords, bound to the owning user."""

    PREFIX = "v1:"

    def __init__(self, secret_key: str):
        self._aead = AESGCM(derive_key(secret_key, "mailbox-password"))

    def encrypt(self, plaintext: str, user_id: int) -> str:
        nonce = os.urandom(12)
        ct = self._aead.encrypt(nonce, plaintext.encode(), f"user:{user_id}".encode())
        return self.PREFIX + base64.urlsafe_b64encode(nonce + ct).decode()

    def decrypt(self, token: str, user_id: int) -> str:
        if not token.startswith(self.PREFIX):
            raise DecryptError("unknown format")
        try:
            raw = base64.urlsafe_b64decode(token[len(self.PREFIX):])
            return self._aead.decrypt(raw[:12], raw[12:],
                                      f"user:{user_id}".encode()).decode()
        except (InvalidTag, ValueError):
            raise DecryptError("cannot decrypt (wrong key or wrong owner)")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_token_for(secret_key: str, csrf_cookie: str) -> str:
    key = derive_key(secret_key, "csrf")
    return hmac.new(key, csrf_cookie.encode(), hashlib.sha256).hexdigest()


def csrf_ok(secret_key: str, csrf_cookie: str | None, submitted: str | None) -> bool:
    if not csrf_cookie or not submitted:
        return False
    return hmac.compare_digest(csrf_token_for(secret_key, csrf_cookie), submitted)


# Account passwords (invariant 7). scrypt needs 32 MB per check, so only two run at once: a burst of
# log-in tries waits instead of filling the server's memory.
_SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}
_scrypt_slots = threading.BoundedSemaphore(2)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    raw = unicodedata.normalize("NFKC", password).encode("utf-8", "surrogatepass")
    with _scrypt_slots:
        return hashlib.scrypt(raw, salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    n, r, p = _SCRYPT["n"], _SCRYPT["r"], _SCRYPT["p"]
    return f"scrypt${n}${r}${p}${salt.hex()}${_scrypt(password, salt, n, r, p).hex()}"


# Checked when there is no account or no password, so both answers take the same time.
_NO_PASSWORD = f"scrypt${_SCRYPT['n']}${_SCRYPT['r']}${_SCRYPT['p']}${'00' * 16}${'00' * 32}"


def password_ok(password: str, stored: str | None) -> bool:
    try:
        kind, n, r, p, salt, want = (stored or _NO_PASSWORD).split("$")
        if kind != "scrypt":
            return False
        good = hmac.compare_digest(_scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p)), bytes.fromhex(want))
    except ValueError:
        return False
    return good and bool(stored)
