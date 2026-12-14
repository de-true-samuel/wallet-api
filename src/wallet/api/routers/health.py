from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from wallet.api.deps import FactoryDep
from wallet.core.errors import ServiceUnavailable

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/db")
def health_db(factory: FactoryDep) -> dict[str, str]:
    try:
        with factory() as session:
            session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise ServiceUnavailable("Database is unreachable.") from None
    return {"status": "ok", "database": "up"}
