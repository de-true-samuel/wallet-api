"""Idempotency keys stored in Postgres, written in the SAME transaction as the business effect.

Flow (see ADR 0003):
  1. INSERT ... ON CONFLICT DO NOTHING on UNIQUE(user_id, key).
     A concurrent duplicate blocks here until the first transaction commits or rolls back.
  2. Inserted  -> we own the key: run the work inside a SAVEPOINT, store the response.
     Conflict  -> the first request committed: compare hashes, replay the stored response.
  3. Business errors (DomainError) roll back only the savepoint and are stored + replayed.
     Unexpected exceptions roll back everything including the key, so 5xx are never cached."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy import CursorResult, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from wallet.core.config import get_settings
from wallet.core.errors import DomainError, IdempotencyKeyReused, problem_from_error
from wallet.core.ids import uuid7
from wallet.db.models import IdempotencyKey


@dataclass(frozen=True, slots=True)
class IdempotentResult:
    status_code: int
    body: dict[str, Any]
    replayed: bool


def execute(
    session: Session,
    *,
    user_id: UUID,
    key: str,
    endpoint: str,
    request_hash: str,
    work: Callable[[], tuple[int, dict[str, Any]]],
) -> IdempotentResult:
    ttl = timedelta(hours=get_settings().idempotency_ttl_hours)

    # An expired record is treated as if it never existed.
    session.execute(
        delete(IdempotencyKey)
        .where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.key == key,
            IdempotencyKey.expires_at < func.now(),
        )
        .execution_options(synchronize_session=False)
    )

    row_id = session.execute(
        pg_insert(IdempotencyKey)
        .values(
            id=uuid7(),
            user_id=user_id,
            key=key,
            endpoint=endpoint,
            request_hash=request_hash,
            expires_at=datetime.now(UTC) + ttl,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "key"])
        .returning(IdempotencyKey.id)
    ).scalar_one_or_none()

    if row_id is None:  # someone else owns this key and has committed
        existing = session.execute(
            select(IdempotencyKey.request_hash, IdempotencyKey.response_status,
                   IdempotencyKey.response_body).where(
                IdempotencyKey.user_id == user_id, IdempotencyKey.key == key
            )
        ).one()
        if existing.request_hash != request_hash:
            raise IdempotencyKeyReused()
        return IdempotentResult(existing.response_status, existing.response_body, replayed=True)

    try:
        with session.begin_nested():  # SAVEPOINT: a business error undoes the work, not the key
            status, body = work()
    except DomainError as err:
        status, body = err.status_code, problem_from_error(err)

    session.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.id == row_id)
        .values(response_status=status, response_body=body)
        .execution_options(synchronize_session=False)
    )
    return IdempotentResult(status, body, replayed=False)


def purge_expired(session: Session) -> int:
    result = cast(
        CursorResult[Any],
        session.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at < func.now())),
    )
    return result.rowcount or 0
