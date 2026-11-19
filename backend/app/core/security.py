from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


def create_access_token(user_id: UUID) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "type": "access",
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


WIDGET_SESSION_DAYS = 30


def create_widget_session_token(conversation_id: UUID, channel_id: UUID) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(conversation_id),
        "chn": str(channel_id),
        "iat": now,
        "exp": now + timedelta(days=WIDGET_SESSION_DAYS),
        "type": "widget_session",
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_widget_session_token(token: str) -> tuple[UUID, UUID] | None:
    """Return (conversation_id, channel_id) for a valid widget session token."""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        if payload.get("type") != "widget_session":
            return None
        return UUID(payload["sub"]), UUID(payload["chn"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def decode_access_token(token: str) -> UUID | None:
    """Return the user id from a valid token, or None if invalid/expired."""
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        if payload.get("type") != "access":
            return None
        return UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
