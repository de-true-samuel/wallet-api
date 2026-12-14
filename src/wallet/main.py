from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import APIRouter, FastAPI

from wallet.api.errors import register_exception_handlers
from wallet.api.middleware import RequestContextMiddleware
from wallet.api.routers import admin, auth, health, transfers, wallets
from wallet.core.logging import configure_logging
from wallet.db.session import get_engine

log = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    log.info("app.startup")
    yield
    get_engine().dispose()
    log.info("app.shutdown")


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(
        title="Wallet & Transactions API",
        version="0.1.0",
        description="Double-entry ledger, row-level locking, idempotent transfers.",
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)

    v1 = APIRouter(prefix="/v1")
    for module in (auth, wallets, transfers, admin):
        v1.include_router(module.router)
    app.include_router(health.router)
    app.include_router(v1)
    return app


app = create_app()
