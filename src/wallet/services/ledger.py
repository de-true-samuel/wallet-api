"""Double-entry posting: the ONLY module that changes balances or writes ledger rows.

A transfer produces one `transfers` row and two `ledger_entries` rows (-amount, +amount) that
sum to zero; both wallet balances change in the same transaction. Concurrency control is
SELECT ... FOR UPDATE on both wallets, always in ascending id order (see ADR 0002)."""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from wallet.core.errors import (
    AlreadyReversed,
    CurrencyMismatch,
    InsufficientFunds,
    SameWalletTransfer,
    WalletNotFound,
)
from wallet.core.ids import uuid7
from wallet.db.models import LedgerEntry, Transfer, Wallet


@dataclass(frozen=True, slots=True)
class LockedWallet:
    id: UUID
    owner_id: UUID | None
    currency: str
    balance: int
    is_system: bool


def lock_wallets(session: Session, wallet_ids: Iterable[UUID]) -> dict[UUID, LockedWallet]:
    """Lock rows in ascending id order (one statement) so A->B and B->A can never deadlock.
    Returns plain rows, not ORM objects, so nothing stale can sit in the identity map."""
    ids = sorted(set(wallet_ids))
    rows = session.execute(
        select(
            Wallet.id, Wallet.owner_id, Wallet.currency, Wallet.balance, Wallet.is_system
        )
        .where(Wallet.id.in_(ids))
        .order_by(Wallet.id)
        .with_for_update()
    ).all()
    return {
        r.id: LockedWallet(r.id, r.owner_id, r.currency, r.balance, r.is_system) for r in rows
    }


def get_or_create_treasury(session: Session, currency: str) -> UUID:
    """One system wallet per currency. ON CONFLICT DO NOTHING + the partial unique index make
    concurrent first-time creation race-safe."""
    session.execute(
        pg_insert(Wallet)
        .values(id=uuid7(), owner_id=None, currency=currency, balance=0, is_system=True)
        .on_conflict_do_nothing()
    )
    return session.execute(
        select(Wallet.id).where(Wallet.is_system.is_(True), Wallet.currency == currency)
    ).scalar_one()


def _apply_delta(session: Session, wallet_id: UUID, delta: int) -> int:
    return session.execute(
        update(Wallet)
        .where(Wallet.id == wallet_id)
        .values(balance=Wallet.balance + delta)
        .returning(Wallet.balance)
        .execution_options(synchronize_session=False)
    ).scalar_one()


def _write_entries(
    session: Session,
    transfer: Transfer,
    src_id: UUID,
    dst_id: UUID,
    src_balance_after: int,
    dst_balance_after: int,
) -> None:
    session.add_all(
        [
            LedgerEntry(
                id=uuid7(),
                transfer_id=transfer.id,
                wallet_id=src_id,
                amount=-transfer.amount,
                balance_after=src_balance_after,
                currency=transfer.currency,
            ),
            LedgerEntry(
                id=uuid7(),
                transfer_id=transfer.id,
                wallet_id=dst_id,
                amount=transfer.amount,
                balance_after=dst_balance_after,
                currency=transfer.currency,
            ),
        ]
    )
    session.flush()


def post_transfer(
    session: Session,
    *,
    kind: str,
    from_id: UUID,
    to_id: UUID,
    amount: int,
    created_by: UUID,
    reverses_transfer_id: UUID | None = None,
) -> Transfer:
    """Move `amount` from one wallet to another. Raises DomainError with nothing written.
    Must be called inside a transaction owned by the caller (never commits)."""
    if from_id == to_id:
        raise SameWalletTransfer()

    # 1. Lock FIRST, read balances only AFTER the lock is held.
    wallets = lock_wallets(session, [from_id, to_id])
    src, dst = wallets.get(from_id), wallets.get(to_id)
    if src is None or dst is None:
        raise WalletNotFound()

    # 2. Business rules, evaluated against locked (therefore current) state.
    if src.currency != dst.currency:
        raise CurrencyMismatch()
    if reverses_transfer_id is not None:
        already = session.scalar(
            select(func.count())
            .select_from(Transfer)
            .where(Transfer.reverses_transfer_id == reverses_transfer_id)
        )
        if already:
            raise AlreadyReversed()
    if not src.is_system and src.balance < amount:
        raise InsufficientFunds()

    # 3. Write: the business event, both balance changes, both ledger entries.
    transfer = Transfer(
        id=uuid7(),
        kind=kind,
        from_wallet_id=from_id,
        to_wallet_id=to_id,
        amount=amount,
        currency=src.currency,
        status="completed",
        reverses_transfer_id=reverses_transfer_id,
        created_by=created_by,
    )
    session.add(transfer)
    session.flush()

    src_after = _apply_delta(session, from_id, -amount)
    dst_after = _apply_delta(session, to_id, amount)
    assert src_after == src.balance - amount and dst_after == dst.balance + amount, (
        "balance changed under a held lock; locking is broken"
    )
    _write_entries(session, transfer, from_id, to_id, src_after, dst_after)
    return transfer
