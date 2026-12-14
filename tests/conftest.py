"""Test harness. Runs against a REAL Postgres (the concurrency tests need real row locks).

* Schema comes from `alembic upgrade head`, so migrations/constraints/triggers are tested too.
* State is reset with TRUNCATE (not rollback) because concurrency tests need committed data.
* Env is forced BEFORE any wallet import and must point at a database named *_test.
"""

import os
from pathlib import Path

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://wallet:wallet@localhost:5432/wallet_test"
)
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["ARGON2_TIME_COST"] = "1"
os.environ["ARGON2_MEMORY_KIB"] = "1024"
os.environ["ARGON2_PARALLELISM"] = "1"
os.environ["LOG_LEVEL"] = "WARNING"

_dbname = os.environ["DATABASE_URL"].rsplit("/", 1)[-1].split("?")[0]
if not _dbname.endswith("_test"):
    raise RuntimeError(f"Refusing to run tests against {_dbname!r}: name must end in _test")

import httpx  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from tests.helpers import Seeded, seed_user  # noqa: E402
from wallet.api.ratelimit import limiter  # noqa: E402
from wallet.db.session import get_engine, get_session_factory  # noqa: E402
from wallet.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
_state = {"migrated": False}


def _migrate() -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.downgrade(cfg, "base")  # also exercises every downgrade()
    command.upgrade(cfg, "head")
    _state["migrated"] = True


@pytest.fixture(autouse=True)
def _clean_state(request):
    if "unit" in request.node.path.parts:  # pure unit tests need no database
        yield
        return
    if not _state["migrated"]:
        _migrate()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "TRUNCATE users, wallets, transfers, ledger_entries, "
                "idempotency_keys, refresh_tokens CASCADE"
            )
        )
    limiter.reset()
    yield


@pytest.fixture
def factory():
    return get_session_factory()


@pytest.fixture
def client():
    # raise_server_exceptions=False: we want to see the 500 problem+json, not a raised error
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
async def aclient():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=60) as c:
        yield c


@pytest.fixture
def admin() -> Seeded:
    return seed_user("admin", admin=True)


@pytest.fixture
def alice() -> Seeded:
    return seed_user("alice")


@pytest.fixture
def bob() -> Seeded:
    return seed_user("bob")


@pytest.fixture
def carol() -> Seeded:
    return seed_user("carol")
