import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text

from wallet.core.actor import Actor
from wallet.core.security import create_access_token
from wallet.db.session import get_engine, get_session_factory
from wallet.schemas import AmountIn
from wallet.services import auth_service, transfer_service, wallet_service

PASSWORD = "correct horse battery"


@dataclass
class Seeded:
    actor: Actor
    headers: dict[str, str]
    email: str
    password: str = PASSWORD


def new_key() -> str:
    return uuid.uuid4().hex


def seed_user(name: str = "user", *, admin: bool = False) -> Seeded:
    email = f"{name}-{uuid.uuid4().hex[:8]}@wallets.dev"
    user = auth_service.create_user(
        get_session_factory(), email, PASSWORD, role="admin" if admin else "user"
    )
    return Seeded(
        actor=Actor(id=user.id, email=user.email, role=user.role),
        headers={"Authorization": f"Bearer {create_access_token(user.id)}"},
        email=email,
    )


def seed_wallet(owner: Seeded, currency: str = "USD", balance: int = 0,
                admin: Seeded | None = None) -> UUID:
    wallet = wallet_service.create_wallet(get_session_factory(), owner.actor, currency)
    if balance:
        assert admin is not None, "pass `admin` to fund a wallet"
        fund(admin, wallet.id, balance)
    return wallet.id


def fund(admin: Seeded, wallet_id: UUID, amount: int) -> None:
    result = transfer_service.deposit(
        get_session_factory(), admin.actor, new_key(), wallet_id, AmountIn(amount=amount)
    )
    assert result.status_code == 201, result.body


def with_key(user: Seeded, key: str | None = None) -> dict[str, str]:
    return {**user.headers, "Idempotency-Key": key or new_key()}


def rows(query: str, **params: Any) -> list[Any]:
    with get_engine().connect() as conn:
        return list(conn.execute(text(query), params).all())


def scalar(query: str, **params: Any) -> Any:
    with get_engine().connect() as conn:
        return conn.execute(text(query), params).scalar()


def balance(wallet_id: UUID) -> int:
    return int(scalar("SELECT balance FROM wallets WHERE id = :id", id=wallet_id))


def treasury_balance(currency: str = "USD") -> int:
    return int(scalar("SELECT balance FROM wallets WHERE is_system AND currency = :c", c=currency))


def count(table: str, where: str = "TRUE", **params: Any) -> int:
    return int(scalar(f"SELECT COUNT(*) FROM {table} WHERE {where}", **params))
