"""Email + password accounts: scrypt password hashes and HS256 JWTs signed with JWT_SECRET."""

import hashlib
import hmac
import os
import secrets
import time

import jwt

TOKEN_TTL_S = 7 * 24 * 3600
_N, _R, _P = 2**14, 8, 1


def _secret() -> str:
    s = os.getenv("JWT_SECRET", "")
    if len(s) < 32:
        raise RuntimeError("JWT_SECRET must be set to at least 32 characters")
    return s


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except ValueError:
        return False
    return hmac.compare_digest(got.hex(), digest)


def issue(user_id: str, email: str) -> str:
    now = int(time.time())
    return jwt.encode({"sub": user_id, "email": email, "iat": now, "exp": now + TOKEN_TTL_S}, _secret(), "HS256")


def decode(token: str) -> dict | None:
    """The token's claims, or None when it is missing, forged or expired."""
    try:
        return jwt.decode(token, _secret(), algorithms=["HS256"], options={"require": ["sub", "exp"]})
    except jwt.PyJWTError:
        return None
