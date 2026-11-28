"""
app/auth.py – password hashing, session cookie helpers.
"""
from __future__ import annotations

import bcrypt
from itsdangerous import URLSafeTimedSerializer

from app.config import SECRET_KEY

_serializer = URLSafeTimedSerializer(SECRET_KEY)

COOKIE_NAME = "cmp_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 days


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def make_session_token(user_id: int) -> str:
    return _serializer.dumps({"uid": user_id})


def decode_session_token(token: str, max_age: int = SESSION_MAX_AGE) -> int | None:
    try:
        data = _serializer.loads(token, max_age=max_age)
        return data["uid"]
    except Exception:
        return None
