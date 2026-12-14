"""Unit of work: ONE database transaction per use-case, owned by the service layer.

Bounded retry (defense in depth) on deadlock (40P01) and serialization failure (40001).
Lock ordering already prevents deadlocks; this covers what we didn't think of."""

import random
import time
from collections.abc import Callable

import structlog
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from wallet.core.config import get_settings

log = structlog.get_logger(__name__)

RETRYABLE_SQLSTATES = {"40001", "40P01"}


def is_retryable(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) in RETRYABLE_SQLSTATES


def run_use_case[T](
    factory: sessionmaker[Session],
    fn: Callable[[Session], T],
    *,
    attempts: int | None = None,
) -> T:
    attempts = attempts or get_settings().transaction_max_attempts
    for attempt in range(1, attempts + 1):
        try:
            with factory() as session, session.begin():  # commit on success, rollback on error
                return fn(session)
        except DBAPIError as exc:
            if attempt < attempts and is_retryable(exc):
                sqlstate = getattr(exc.orig, "sqlstate", None)
                log.warning("transaction.retry", attempt=attempt, sqlstate=sqlstate)
                time.sleep(0.02 * 2**attempt * (0.5 + random.random()))
                continue
            raise
    raise AssertionError("unreachable")
