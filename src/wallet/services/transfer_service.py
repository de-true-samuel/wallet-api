"""Transfers, admin deposits/withdrawals and reversals.

Every public function is one use-case = one DB transaction, and every money-moving one is
idempotent via a required Idempotency-Key."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from wallet.core.actor import Actor
from wallet.core.errors import (
    CurrencyMismatch,
    NotReversible,
    SameWalletTransfer,
    TransferNotFound,
    WalletNotFound,
)
from wallet.db.models import Transfer, Wallet
from wallet.schemas import AmountIn, TransferIn, TransferOut
from wallet.services import authz, idempotency, ledger
from wallet.services.hashing import request_hash
from wallet.services.idempotency import IdempotentResult
from wallet.services.uow import run_use_case

log = structlog.get_logger(__name__)


def _body(transfer: Transfer) -> dict[str, Any]:
    return TransferOut.model_validate(transfer).model_dump(mode="json")


def _run_idempotent(
    factory: sessionmaker[Session],
    *,
    actor: Actor,
    key: str,
    endpoint: str,
    payload: dict[str, Any],
    work: Callable[[Session], tuple[int, dict[str, Any]]],
) -> IdempotentResult:
    digest = request_hash(endpoint, payload)

    def use_case(session: Session) -> IdempotentResult:
        return idempotency.execute(
            session,
            user_id=actor.id,
            key=key,
            endpoint=endpoint,
            request_hash=digest,
            work=lambda: work(session),
        )

    result = run_use_case(factory, use_case)
    if result.replayed:
        log.info("idempotency.replayed", endpoint=endpoint, idempotency_key=key,
                 status=result.status_code)
    elif result.status_code < 400:
        log.info("transfer.completed", endpoint=endpoint, idempotency_key=key,
                 transfer_id=result.body.get("id"), kind=result.body.get("kind"),
                 amount=result.body.get("amount"), currency=result.body.get("currency"))
    else:
        log.info("transfer.rejected", endpoint=endpoint, idempotency_key=key,
                 status=result.status_code, code=result.body.get("code"))
    return result


# --- user transfer ------------------------------------------------------------------------
def create_transfer(
    factory: sessionmaker[Session], actor: Actor, key: str, payload: TransferIn
) -> IdempotentResult:
    def work(session: Session) -> tuple[int, dict[str, Any]]:
        if payload.from_wallet_id == payload.to_wallet_id:
            raise SameWalletTransfer()
        # Ownership is checked on immutable columns BEFORE taking any lock, so a caller can't
        # make us lock (and contend on) a wallet they don't own.
        src = authz.owned_wallet_meta(session, payload.from_wallet_id, actor)
        dst = authz.wallet_meta(session, payload.to_wallet_id)
        if dst is None or dst.is_system:
            raise WalletNotFound("Destination wallet not found.")
        if src.currency != dst.currency:
            raise CurrencyMismatch()
        transfer = ledger.post_transfer(
            session,
            kind="transfer",
            from_id=payload.from_wallet_id,
            to_id=payload.to_wallet_id,
            amount=payload.amount,
            created_by=actor.id,
        )
        return 201, _body(transfer)

    return _run_idempotent(
        factory, actor=actor, key=key, endpoint="POST /v1/transfers",
        payload=payload.model_dump(mode="json"), work=work,
    )


def get_transfer(factory: sessionmaker[Session], actor: Actor, transfer_id: UUID) -> Transfer:
    def use_case(session: Session) -> Transfer:
        transfer = session.get(Transfer, transfer_id)
        if transfer is None:
            raise TransferNotFound()
        if not actor.is_admin:
            mine = session.scalar(
                select(func.count())
                .select_from(Wallet)
                .where(
                    Wallet.id.in_([transfer.from_wallet_id, transfer.to_wallet_id]),
                    Wallet.owner_id == actor.id,
                )
            )
            if not mine:
                raise TransferNotFound()
        return transfer

    return run_use_case(factory, use_case)


# --- admin: deposit / withdraw against the system treasury --------------------------------
def _admin_move(
    factory: sessionmaker[Session],
    actor: Actor,
    key: str,
    wallet_id: UUID,
    payload: AmountIn,
    *,
    kind: str,
) -> IdempotentResult:
    authz.require_admin(actor)
    verb = "deposit" if kind == "deposit" else "withdraw"

    def work(session: Session) -> tuple[int, dict[str, Any]]:
        meta = authz.wallet_meta(session, wallet_id)
        if meta is None or meta.is_system:
            raise WalletNotFound()
        treasury_id = ledger.get_or_create_treasury(session, meta.currency)
        src, dst = (treasury_id, wallet_id) if kind == "deposit" else (wallet_id, treasury_id)
        transfer = ledger.post_transfer(
            session, kind=kind, from_id=src, to_id=dst, amount=payload.amount, created_by=actor.id
        )
        return 201, _body(transfer)

    return _run_idempotent(
        factory, actor=actor, key=key,
        endpoint=f"POST /v1/admin/wallets/{wallet_id}/{verb}",
        payload=payload.model_dump(mode="json"), work=work,
    )


def deposit(
    factory: sessionmaker[Session], actor: Actor, key: str, wallet_id: UUID, payload: AmountIn
) -> IdempotentResult:
    return _admin_move(factory, actor, key, wallet_id, payload, kind="deposit")


def withdraw(
    factory: sessionmaker[Session], actor: Actor, key: str, wallet_id: UUID, payload: AmountIn
) -> IdempotentResult:
    return _admin_move(factory, actor, key, wallet_id, payload, kind="withdrawal")


# --- admin: reversal = compensating transfer (new rows, never edits) ----------------------
def reverse_transfer(
    factory: sessionmaker[Session], actor: Actor, key: str, transfer_id: UUID
) -> IdempotentResult:
    authz.require_admin(actor)

    def work(session: Session) -> tuple[int, dict[str, Any]]:
        original = session.get(Transfer, transfer_id)
        if original is None:
            raise TransferNotFound()
        if original.kind == "reversal":
            raise NotReversible()
        transfer = ledger.post_transfer(
            session,
            kind="reversal",
            from_id=original.to_wallet_id,
            to_id=original.from_wallet_id,
            amount=original.amount,
            created_by=actor.id,
            reverses_transfer_id=original.id,
        )
        return 201, _body(transfer)

    return _run_idempotent(
        factory, actor=actor, key=key, endpoint=f"POST /v1/admin/transfers/{transfer_id}/reverse",
        payload={}, work=work,
    )
