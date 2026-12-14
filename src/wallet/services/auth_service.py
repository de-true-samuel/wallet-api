from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import DateTime, Uuid, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from wallet.core import security
from wallet.core.actor import Actor
from wallet.core.config import get_settings
from wallet.core.errors import (
    EmailAlreadyRegistered,
    InvalidCredentials,
    InvalidRefreshToken,
    InvalidToken,
    RefreshTokenReused,
)
from wallet.core.ids import uuid7
from wallet.core.pagination import decode_cursor, page_from_rows
from wallet.db.models import RefreshToken, User
from wallet.schemas import TokenPairOut
from wallet.services.uow import run_use_case


def _normalize(email: str) -> str:
    return email.strip().lower()


def create_user(
    factory: sessionmaker[Session], email: str, password: str, *, role: str = "user"
) -> User:
    password_hash = security.hash_password(password)  # slow: keep outside the transaction
    user_id = uuid7()

    def use_case(session: Session) -> User | None:
        inserted = session.execute(
            pg_insert(User)
            .values(id=user_id, email=_normalize(email), password_hash=password_hash, role=role)
            .on_conflict_do_nothing(index_elements=["email"])
            .returning(User.id)
        ).scalar_one_or_none()
        return session.get(User, inserted) if inserted else None

    user = run_use_case(factory, use_case)
    if user is None:
        raise EmailAlreadyRegistered()
    return user


def _issue_pair(session: Session, user_id: UUID, family_id: UUID) -> TokenPairOut:
    settings = get_settings()
    raw, token_hash = security.new_refresh_token()
    session.add(
        RefreshToken(
            id=uuid7(),
            user_id=user_id,
            family_id=family_id,
            token_hash=token_hash,  # only the hash is stored
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return TokenPairOut(
        access_token=security.create_access_token(user_id),
        refresh_token=raw,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


def login(factory: sessionmaker[Session], email: str, password: str) -> TokenPairOut:
    def find(session: Session) -> User | None:
        return session.scalar(select(User).where(User.email == _normalize(email)))

    user = run_use_case(factory, find)
    if user is None:
        security.burn_password_check(password)
        raise InvalidCredentials()
    if not security.verify_password(user.password_hash, password):
        raise InvalidCredentials()
    return run_use_case(factory, lambda s: _issue_pair(s, user.id, uuid7()))


@dataclass(frozen=True, slots=True)
class _Rotation:
    outcome: str  # "ok" | "invalid" | "reused"
    pair: TokenPairOut | None = None


def refresh(factory: sessionmaker[Session], raw_token: str) -> TokenPairOut:
    token_hash = security.hash_token(raw_token)

    def rotate(session: Session) -> _Rotation:
        row = session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        ).scalar_one_or_none()  # row lock: two simultaneous refreshes serialize here
        if row is None:
            return _Rotation("invalid")
        now = datetime.now(UTC)
        if row.used_at is not None or row.revoked_at is not None:
            # A rotated-out token came back: assume theft and burn the whole family.
            session.execute(
                update(RefreshToken)
                .where(RefreshToken.family_id == row.family_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
                .execution_options(synchronize_session=False)
            )
            return _Rotation("reused")
        if row.expires_at <= now:
            return _Rotation("invalid")
        if session.get(User, row.user_id) is None:
            return _Rotation("invalid")
        row.used_at = now
        return _Rotation("ok", _issue_pair(session, row.user_id, row.family_id))

    rotation = run_use_case(factory, rotate)  # committed before we raise: revocation must stick
    if rotation.outcome == "reused":
        raise RefreshTokenReused()
    if rotation.outcome != "ok" or rotation.pair is None:
        raise InvalidRefreshToken()
    return rotation.pair


def get_actor(factory: sessionmaker[Session], user_id: UUID) -> Actor:
    def use_case(session: Session) -> Actor:
        user = session.get(User, user_id)
        if user is None:
            raise InvalidToken()
        return Actor(id=user.id, email=user.email, role=user.role)

    return run_use_case(factory, use_case)


def list_users(
    factory: sessionmaker[Session], *, limit: int, cursor: str | None
) -> tuple[list[User], str | None]:
    after = decode_cursor(cursor) if cursor else None

    def use_case(session: Session) -> list[User]:
        stmt = select(User)
        if after is not None:
            created_at, user_id = after
            stmt = stmt.where(
                tuple_(User.created_at, User.id)
                < tuple_(literal(created_at, DateTime(timezone=True)), literal(user_id, Uuid))
            )
        stmt = stmt.order_by(User.created_at.desc(), User.id.desc()).limit(limit + 1)
        return list(session.scalars(stmt))

    return page_from_rows(run_use_case(factory, use_case), limit)
