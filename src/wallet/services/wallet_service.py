from uuid import UUID

from sqlalchemy import DateTime, Uuid, literal, select, tuple_
from sqlalchemy.orm import Session, sessionmaker

from wallet.core.actor import Actor
from wallet.core.ids import uuid7
from wallet.core.pagination import decode_cursor, page_from_rows
from wallet.db.models import LedgerEntry, Wallet
from wallet.services import authz
from wallet.services.uow import run_use_case


def create_wallet(factory: sessionmaker[Session], actor: Actor, currency: str) -> Wallet:
    def use_case(session: Session) -> Wallet:
        wallet = Wallet(id=uuid7(), owner_id=actor.id, currency=currency, is_system=False)
        session.add(wallet)
        session.flush()
        return wallet

    return run_use_case(factory, use_case)


def list_wallets(factory: sessionmaker[Session], actor: Actor) -> list[Wallet]:
    def use_case(session: Session) -> list[Wallet]:
        stmt = (
            select(Wallet)
            .where(Wallet.owner_id == actor.id)
            .order_by(Wallet.created_at, Wallet.id)
        )
        return list(session.scalars(stmt))

    return run_use_case(factory, use_case)


def get_wallet(factory: sessionmaker[Session], actor: Actor, wallet_id: UUID) -> Wallet:
    return run_use_case(factory, lambda s: authz.get_visible_wallet(s, wallet_id, actor))


def list_entries(
    factory: sessionmaker[Session],
    actor: Actor,
    wallet_id: UUID,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[LedgerEntry], str | None]:
    after = decode_cursor(cursor) if cursor else None  # fail fast on a bad cursor

    def use_case(session: Session) -> list[LedgerEntry]:
        wallet = authz.get_visible_wallet(session, wallet_id, actor)
        stmt = select(LedgerEntry).where(LedgerEntry.wallet_id == wallet.id)
        if after is not None:
            created_at, entry_id = after
            stmt = stmt.where(
                tuple_(LedgerEntry.created_at, LedgerEntry.id)
                < tuple_(
                    literal(created_at, DateTime(timezone=True)), literal(entry_id, Uuid)
                )
            )
        # (created_at, id): id is the unique tiebreaker so pages never skip or repeat rows.
        stmt = stmt.order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc()).limit(limit + 1)
        return list(session.scalars(stmt))

    rows = run_use_case(factory, use_case)
    return page_from_rows(rows, limit)
