from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from wallet.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.database_url,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_pre_ping=True,
        isolation_level="READ COMMITTED",  # explicit: row locks do the work, see ADR 0002
        connect_args={"connect_timeout": s.db_connect_timeout_seconds},
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    # expire_on_commit=False: services return detached ORM objects after the transaction ends.
    return sessionmaker(get_engine(), expire_on_commit=False)
