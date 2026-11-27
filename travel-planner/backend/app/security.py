"""Password hashing (PBKDF2, standard library) and login tokens (JWT)."""
import hashlib
import hmac
import os
import time

import jwt

from .config import Settings

ITERATIONS = 200_000


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), ITERATIONS)
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_token(user_id: int, settings: Settings) -> str:
    payload = {"sub": str(user_id), "exp": int(time.time()) + settings.jwt_minutes * 60}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def read_token(token: str, settings: Settings) -> int | None:
    try:
        return int(jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
