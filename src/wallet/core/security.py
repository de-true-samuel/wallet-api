"""Password hashing (argon2id), access JWTs (HS256, algorithm pinned), opaque refresh tokens."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from wallet.core.config import get_settings
from wallet.core.errors import InvalidToken, TokenExpired

ALGORITHM = "HS256"  # pinned: decode() only ever accepts this


@lru_cache
def _hasher() -> PasswordHasher:
    s = get_settings()
    return PasswordHasher(
        time_cost=s.argon2_time_cost,
        memory_cost=s.argon2_memory_kib,
        parallelism=s.argon2_parallelism,
    )


def hash_password(password: str) -> str:
    return _hasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@lru_cache
def _dummy_hash() -> str:
    return _hasher().hash("not-a-real-password")


def burn_password_check(password: str) -> None:
    """Spend the same CPU as a real check so unknown emails aren't distinguishable by timing."""
    verify_password(_dummy_hash(), password)


def create_access_token(
    user_id: UUID, *, ttl: timedelta | None = None, now: datetime | None = None
) -> str:
    settings = get_settings()
    issued = now or datetime.now(UTC)
    ttl = ttl if ttl is not None else timedelta(minutes=settings.access_token_ttl_minutes)
    payload = {
        "sub": str(user_id),  # nothing sensitive in the payload: an id and timestamps only
        "typ": "access",
        "iat": issued,
        "exp": issued + ttl,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str) -> UUID:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub", "typ"]},
        )
    except jwt.ExpiredSignatureError:
        raise TokenExpired() from None
    except jwt.InvalidTokenError:
        raise InvalidToken() from None
    if claims.get("typ") != "access":
        raise InvalidToken()
    try:
        return UUID(str(claims["sub"]))
    except ValueError:
        raise InvalidToken() from None


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_refresh_token() -> tuple[str, str]:
    """Returns (raw token for the client, sha256 hash for the database)."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)
